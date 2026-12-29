"""Same-origin API and UI host for the Windows and Compose distributions."""
import asyncio
import csv
import io
import logging
import os
import sqlite3
import sys
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from filelock import FileLock
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__, archive, assist, chat, db, duty, identity, live, notify, personal, readonly, safety, trade, vault
from .db import tx, rows

PUBLIC = {'/api/auth', '/api/login', '/api/setup', '/api/health'}
EXCLUSIVE = {'/api/reset','/api/restore','/api/unfreeze'}


def data_path():
    if 'FISH_DATA' in os.environ:
        return Path(os.environ['FISH_DATA']).resolve()
    if getattr(sys, 'frozen', False):
        return Path(os.getenv('LOCALAPPDATA', Path.home())) / 'Yuban'
    return Path(__file__).resolve().parents[1] / 'data'


def web_root():
    return Path(getattr(sys,'_MEIPASS', Path(__file__).resolve().parents[1])) / 'web' / 'dist'


def run_tick(func):
    with tx(False) as conn:
        if db.frozen(conn) or assist.is_paused():
            return
    func()


async def worker(app, func, seconds):
    while not app.state.stopping.is_set():
        try:
            await asyncio.wait_for(app.state.stopping.wait(), seconds)
            return
        except TimeoutError:
            pass
        if app.state.maintenance:
            continue
        app.state.active += 1
        try:
            await asyncio.to_thread(run_tick, func)
        except Exception as exc:
            logging.error("后台任务 %s 未完成 (%s)",func.__name__,type(exc).__name__)
        finally:
            app.state.active -= 1


def create_app(directory=None, *, workers=True, personal_app=None, desktop_login=False):
    root = Path(directory or data_path())

    @asynccontextmanager
    async def lifespan(app):
        root.mkdir(parents=True,exist_ok=True)
        with FileLock(str(root / 'instance.lock'), timeout=0):
            app.state.sessions = {}
            app.state.reader = readonly.Reader(personal_app)
            app.state.personal = personal.Manager(enabled=desktop_login)
            app.state.failures = deque()
            app.state.active = 0
            app.state.maintenance = False
            app.state.readable = asyncio.Event()
            app.state.readable.set()
            app.state.stopping = asyncio.Event()
            jobs = []
            try:
                db.start(root,trade.SCHEMA + '\n' + chat.SCHEMA,trade.seed)
                assist.start(root)
                personal.init(root)
                readonly.init(root)
                duty.init(root)
                with tx() as conn:
                    conn.execute("UPDATE outbox SET status='unknown' WHERE status='running'")
                    if assist.is_paused():
                        safety.cancel_pending(conn)
                    elif not db.frozen(conn):
                        trade.recover(conn)
                        chat.recover(conn)
                if workers:
                    jobs = [asyncio.create_task(worker(app,func,delay))
                            for func,delay in ((notify.dispatch,4),(chat.retry_pending,5))]
                yield
            finally:
                app.state.maintenance = True
                # Threads doing a provider call must finish before releasing the data lock.
                app.state.stopping.set()
                await app.state.personal.shutdown()
                await asyncio.gather(*jobs,return_exceptions=True)
                db.stop()

    app = FastAPI(title='鱼伴',version=__version__,lifespan=lifespan,
                  docs_url=None,redoc_url=None,openapi_url=None)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=[
        'localhost','127.0.0.1',*(['testserver'] if not workers else []),*[h.strip() for h in
        os.getenv('FISH_HOSTS','').split(',') if h.strip() and '*' not in h]])

    def err(message,status):
        return JSONResponse({"detail":message},status_code=status)

    @app.exception_handler(RequestValidationError)
    async def validation(request,exc):
        if request.url.path.startswith('/api/live/'):
            return err('请刷新监听状态并重新确认操作',422)
        if request.url.path.startswith('/api/personal/'):
            return err('请刷新档案后重新核对登录窗口',422)
        if request.url.path.startswith('/api/readonly/'):
            return err('请检查单号、规格、金额和数量。只填核对所需字段。',422)
        if request.url.path.startswith(('/api/duty/', '/api/bridge/')):
            return err('请检查值守规则、规格、金额、时间和事件字段。',422)
        if request.url.path.startswith('/api/assist/'):
            return err('请检查填写的内容、金额和数量，不要输入账号凭据或个人信息',422)
        e = exc.errors()[0]
        key = db.scrub('.'.join(map(str,e['loc'][1:])))
        return err(f"请检查参数 {key}（{e['type']}）",422)

    @app.exception_handler(sqlite3.IntegrityError)
    async def conflict(request,exc):
        return err('数据已存在或与其他记录冲突，请刷新核对',409)

    @app.middleware('http')
    async def guard(request:Request,call_next):
        path = request.url.path
        state = request.app.state
        # Use canonical paths even if the caller appends a trailing slash.
        if path.startswith('/api/'):
            if path.startswith('/api/bridge/'):
                if not duty.authenticate(request):
                    return err('接入程序未通过验证',401)
            elif path not in PUBLIC and not identity.authenticated(request):
                return err('请登录后操作',401)
            if request.method not in ('GET','HEAD'):
                if request.headers.get("x-requested-with") != 'fish':
                    return err('请求来源无效',403)
                if request.headers.get('sec-fetch-site') == 'cross-site':
                    return err('禁止跨站操作',403)
                max_len = archive.LIMIT if path=='/api/restore' else 2*1024*1024
                length = request.headers.get('content-length','0')
                if len(length)>10 or not length.isdigit() or int(length)>max_len:
                    return err('文件或请求过大',413)
                if 'transfer-encoding' in request.headers and path!='/api/restore':
                    return err('请使用已知长度的请求',411)
                safe = PUBLIC | {'/api/logout','/api/assist/pause','/api/readonly/disconnect'}
                if path.startswith('/api/live/') and path.endswith(('/takeover','/takeover_all','/stop','/undiscover','/unreception')):
                    safe = safe | {path}
                if path.startswith('/api/personal/') and path.endswith(('/disconnect','/forget')):
                    safe = safe | {path}
                if path not in safe:
                    # The payment adapter can reconcile already-issued unit IDs while paused.
                    # Keep frozen/maintenance gates and normal adapter authentication in force.
                    receipt = path.startswith('/api/bridge/') and path.endswith(('/trade-status','/trade-ack'))
                    if not receipt and not path.startswith('/api/assist/') and assist.is_paused():
                        return err('已紧急暂停，请核对后再恢复本地处理',409)
                if path not in safe | EXCLUSIVE:
                    with tx(False) as conn:
                        if db.frozen(conn):
                            return err('恢复后已冻结，请先核对数据并解除冻结',409)
        exclusive = path in EXCLUSIVE
        counted = path.startswith('/api/') and path not in {'/api/stream','/api/health','/api/auth'}
        # A refresh triggered by SSE can land while restore still holds the
        # database. Wait for the swap to finish, never read an intermediate state.
        if state.maintenance and path == '/api/state' and request.method == 'GET':
            try:
                await asyncio.wait_for(state.readable.wait(), timeout=5)
            except TimeoutError:
                return err('数据维护尚未完成，请稍后刷新',409)
            if not identity.authenticated(request):
                return err('请重新登录',401)
        # A short poll (including the login panel's GET) or an idle worker tick
        # can overlap the restore click. Wait before reading the upload, never
        # replay it. A concurrent write still requires a new confirmation.
        if path == '/api/restore' and request.method == 'POST' and state.active and not state.maintenance:
            revision = db.serial
            for _ in range(20):
                await asyncio.sleep(.02)
                if not state.active or state.maintenance or revision != db.serial:
                    break
            if not identity.authenticated(request):
                return err('请重新登录',401)
            if revision != db.serial or assist.is_paused():
                return err('工作台数据已变化，请重新核对后再恢复',409)
        if state.maintenance or (exclusive and state.active):
            return err('后台正在处理任务，请稍后重试',409)
        if exclusive:
            state.maintenance=True
            state.readable.clear()
        if counted:
            state.active+=1
        try:
            response=await call_next(request)
            if (request.method == 'POST' and response.status_code < 300
                    and (path in {'/api/logout','/api/assist/pause','/api/restore'}
                         or path.startswith('/api/assist/accounts'))):
                await state.personal.revalidate()
        finally:
            if counted:
                state.active-=1
            if exclusive:
                state.maintenance=False
                state.readable.set()
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='no-referrer'
        response.headers['X-Frame-Options']='DENY'
        response.headers['Content-Security-Policy']="default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
        if path.startswith('/api/'):
            response.headers['Cache-Control']='no-store'
        return response

    for module in (identity,trade,chat,notify,archive,assist,readonly,vault,duty,personal,live):
        app.include_router(module.router,prefix='/api')

    @app.get('/api/health')
    def health():
        return {'status':'ok','simulation':True,'version':__version__,'live_enabled':False}

    @app.get('/api/state')
    def snapshot():
        with tx(False) as conn:
            return {**trade.snapshot(conn),**chat.snapshot(conn),
                    "notices":rows(conn,"SELECT * FROM notices ORDER BY resolved,updated_at DESC LIMIT 500"),
                    "channels":rows(conn,"SELECT * FROM channels ORDER BY rowid DESC"),
                    "audit":rows(conn,"SELECT * FROM audit_events ORDER BY rowid DESC LIMIT 200"),
                    "frozen":db.frozen(conn),"paused":assist.is_paused(),
                    "simulation":True,"live_enabled":False,"serial":db.serial}

    @app.get('/api/stream')
    async def stream(request:Request):
        async def events():
            last=-1
            ticks=0
            while identity.authenticated(request) and not await request.is_disconnected():
                if last != db.serial:
                    last=db.serial
                    yield f"id: {last}\ndata: {last}\n\n"
                elif ticks%30 == 0:
                    yield ": ping\n\n"
                ticks+=1
                await asyncio.sleep(.5)
        return StreamingResponse(events(),media_type='text/event-stream',headers={'X-Accel-Buffering':'no'})

    @app.get('/api/audit')
    @app.get('/api/audit/exports')
    def query_audit(request:Request,shop_id:str='',q:str='',level:str='',kind:str='',
                    start:str='',end:str='',page:int=Query(1,ge=1,le=1000000)):
        predicates,params=[],[]
        for k,v in (('shop_id',shop_id),('level',level),('kind',kind)):
            if v:
                predicates.append(k+'=?')
                params.append(v)
        if q:
            predicates.append("instr(lower(detail||' '||kind||' '||order_id||' '||shop_id),lower(?))>0")
            params.append(q)
        if start:
            predicates.append('created_at>=?')
            params.append(start)
        if end:
            predicates.append('created_at<=?')
            params.append(end+'T23:59:59.999999+00:00' if len(end)==10 else end)
        source=' FROM audit_events'+(' WHERE '+' AND '.join(predicates) if predicates else '')
        sql='SELECT *'+source+' ORDER BY rowid DESC'
        with tx(False) as conn:
            if request.url.path.endswith('/exports'):
                buf=io.StringIO(newline='')
                writer=csv.writer(buf)
                writer.writerow(['时间 UTC','店铺','类别','订单','级别','详情'])
                def safe(key,value):
                    # Internal order and shop UUIDs are needed to cross-reference exported rows.
                    v=value if key in ('order_id','shop_id') and len(value)==32 and all(
                        c in '0123456789abcdef' for c in value) else db.scrub(value)
                    return "'"+v if v.lstrip().startswith(('=','+','-','@')) else v
                for r in conn.execute(sql,params):
                    writer.writerow([safe(k,r[k]) for k in ('created_at','shop_id','kind','order_id','level','detail')])
                return Response(buf.getvalue().encode('utf-8-sig'),media_type='text/csv',
                                headers={'Content-Disposition':'attachment; filename="fish-audit.csv"'})
            return {'items':rows(conn,sql+' LIMIT 50 OFFSET ?',params+[(page-1)*50]),
                    'total':conn.execute('SELECT count(*)'+source,params).fetchone()[0]}

    if (web_root()/'index.html').exists():
        app.mount('/',StaticFiles(directory=web_root(),html=True),name='web')
    return app
