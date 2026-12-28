"""Single-owner, privacy, outage and restore checks. All destinations are local test doubles."""
import hashlib
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import httpx
import pytest
from fastapi.testclient import TestClient
from filelock import Timeout

from fish import archive, db, notify
from fish.main import create_app


def test_incompatible_revision_cannot_modify_store_and_previous_copy_starts(tmp_path):
    cred = {'password':'synthetic-rollback'}
    opts = {'headers':{'X-Requested-With':'fish'}}
    with TestClient(create_app(tmp_path, workers=False), **opts) as c:
        assert c.post('/api/setup',json=cred).is_success
        assert c.post('/api/shops',json={'name':'升级前店铺'}).is_success
    path = tmp_path/'fish.sqlite3'
    previous = path.read_bytes()
    con = sqlite3.connect(path)
    try:
        con.execute("UPDATE alembic_version SET version_num='future_incompatible'")
        con.commit()
    finally:
        con.close()
    incompatible = path.read_bytes()
    with pytest.raises(RuntimeError,match='数据版本不兼容'):
        with TestClient(create_app(tmp_path, workers=False)):
            pytest.fail('should not open incompatible data')
    assert path.read_bytes() == incompatible
    rollback = tmp_path/'rollback'
    rollback.mkdir()
    (rollback/'fish.sqlite3').write_bytes(previous)
    with TestClient(create_app(rollback,workers=False),**opts) as c:
        assert c.post('/api/login',json=cred).is_success
        assert any(s['name']=='升级前店铺' for s in c.get('/api/state').json()['shops'])


def test_session_origin_expiry_and_instance_guard(tmp_path):
    cred = {'password': 'synthetic-local-admin'}
    headers = {'X-Requested-With': 'fish'}
    with TestClient(create_app(tmp_path, workers=False)) as c:
        assert c.get('/api/auth').json() == {'setup': True, 'authenticated': False}
        assert c.get('/api/state').status_code == 401
        assert c.get('/api/backup').status_code == 401
        assert c.post('/api/setup', json=cred).status_code == 403
        c.headers.update(headers)
        assert c.post('/api/setup', json=cred, headers={'Sec-Fetch-Site':'cross-site'}).status_code == 403
        assert c.post('/api/setup', json={'password':'short'}).status_code == 422
        result = c.post('/api/setup', json=cred)
        assert 'httponly' in result.headers['set-cookie'].lower()
        assert c.post('/api/setup', json=cred).status_code == 409
        assert c.get('/api/state',headers={'host':'different.test'}).status_code == 400
        with pytest.raises(Timeout):
            with TestClient(create_app(tmp_path, workers=False)):
                pytest.fail('second worker acquired the same directory')
        assert c.get('/api/state').headers['Cache-Control'] == 'no-store'
        old = c.cookies.get('fish_session')
    with TestClient(create_app(tmp_path, workers=False),headers=headers) as c:
        c.cookies.set('fish_session', old)
        assert c.get('/api/state').status_code == 401
        assert c.post('/api/login',json=cred).is_success
        assert c.get('/api/state').is_success
        c.post('/api/logout',json={})
        assert c.get('/api/state').status_code == 401
        for _ in range(8):
            assert c.post('/api/login',json={'password':'synthetic-wrong'}).status_code == 401
        assert c.post('/api/login',json=cred).status_code == 429


CHANNEL = dict(kind='webhook', target_env='FISH_NOTIFY_SAMPLE', shop_id='shop-a',
               events='warn,critical', enabled=True)
DEST = 'https://example.invalid/notify?token=masked-test-credential'


def test_loopback_model_over_http(client):
    received = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_POST(self):
            received.append((self.path, json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
            answer = json.dumps({'answer':'您好，请问想了解哪款商品？'})
            body = json.dumps({'choices':[{'message':{'content':answer}}],
                               'usage':{'prompt_tokens':31, 'completion_tokens':7}}).encode()
            self.send_response(200)
            self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    with ThreadingHTTPServer(('127.0.0.1',0),Handler) as local:
        thread = Thread(target=local.serve_forever,daemon=True)
        thread.start()
        try:
            endpoint = f'http://127.0.0.1:{local.server_port}/v1'
            client.post('/api/models',json=dict(name='回环模型',base_url=endpoint,model='test',
                        shop_id='shop-a',expert='all',key_env='',enabled=True)).raise_for_status()
            response = client.post('/api/sim/messages',json={
                'shop_id':'shop-a','sku_id':'sku-month','buyer':'虚拟买家乙','text':'你好 13900000000',
                'message_id':'local-model-1'}).json()
        finally:
            local.shutdown()
            thread.join()
    assert response['source']=='本地模型' and '了解哪款商品' in response['reply']
    assert len(received)==1 and received[0][0]=='/v1/chat/completions'
    sent = str(received[0][1])
    assert '13900000000' not in sent and '虚拟买家乙' not in sent and '2400' not in sent
    usage = client.get('/api/state').json()['usage'][0]
    assert usage['input_tokens']==31 and usage['output_tokens']==7


def test_redacted_audit_search_export_ten_to_one_and_preview(client,monkeypatch):
    monkeypatch.delenv(CHANNEL['target_env'], raising=False)
    assert client.post('/api/channels',json=CHANNEL).status_code == 400
    monkeypatch.setenv(CHANNEL['target_env'],DEST)
    channel = client.post('/api/channels',json=CHANNEL).json()
    calls = []
    monkeypatch.setattr(notify, 'send', lambda c,text: calls.append(text))
    preview = client.post('/api/channels/'+channel['id']+'/test',json={'send':False}).json()
    assert not preview['sent'] and not calls
    with db.tx() as conn:
        for _ in range(10):
            db.audit(conn,'shop-a','回执异常',
                '=SUM(A1) 13900000000 卡密:DEMO-SENSITIVE Bearer sample-secret user@example.org '+DEST,
                'order-abc123','critical')
        db.audit(conn,'shop-b','回执异常','不匹配通知规则','order-abc123','critical')
        db.audit(conn,'shop-a','查看','不匹配严重级别','order-abc123','info')
        assert db.one(conn,'SELECT count(*) AS n FROM outbox')['n'] == 1
    notify.dispatch()
    assert len(calls) == 1 and 'c123' in calls[0] and 'order-abc123' not in calls[0]
    query = {'q':'abc123','kind':'回执异常','shop_id':'shop-a','level':'critical'}
    assert client.get('/api/audit',params=query).json()['total'] == 10
    assert not client.get('/api/audit',params={**query,'page':2}).json()['items']
    assert client.get('/api/audit',params={**query,'end':'2000-01-01'}).json()['total']==0
    export = client.get('/api/audit/exports',params=query).content.decode('utf-8-sig')
    assert "'=SUM" in export and 'shop-b' not in export
    state = client.get('/api/state')
    alerts = [n for n in state.json()['notices'] if n['shop_id']=='shop-a' and n['kind']=='回执异常']
    assert len(alerts)==1 and alerts[0]['count']==10
    for private in ('13900000000','DEMO-SENSITIVE','sample-secret','user@example.org','masked-test-credential'):
        assert private not in state.text + export + calls[0] + client.get('/api/backup').text
    assert client.post('/api/notices/'+alerts[0]['id']+'/resolve',json={}).json()['resolved']


@pytest.mark.parametrize('kind,destination',[
    ('wecom','qyapi.weixin.qq.com'),('feishu','open.feishu.cn'),
    ('dingtalk','oapi.dingtalk.com'),('webhook','example.invalid')])
def test_https_channels_no_redirect_or_unexpected_target(kind,destination,monkeypatch):
    env = CHANNEL['target_env']
    attempted = []
    def handle(req):
        attempted.append(req)
        return httpx.Response(200,json={'errcode':0,'code':0})
    real = httpx.Client
    monkeypatch.setattr(notify.httpx,'Client',lambda **kw:real(transport=httpx.MockTransport(handle),**kw))
    channel = dict(CHANNEL,kind=kind)
    for url in ['http://'+destination,'https://bad:pass@'+destination]:
        monkeypatch.setenv(env,url)
        with pytest.raises(ValueError):
            notify.send(channel,'测试文本')
    monkeypatch.setenv(env,'https://'+destination+'/mock')
    notify.send(channel,'测试文本')
    assert len(attempted)==1 and attempted[0].url.host==destination
    assert '测试文本' in json.dumps(json.loads(attempted[0].content),ensure_ascii=False)


def test_email_adapter(monkeypatch):
    mail = []
    class Smtp:
        def __init__(self,host,port,**options):
            assert host=='mail.invalid' and port==465 and options['context'].check_hostname
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def login(self,user,password): assert user=='sender@example.org'
        def send_message(self,msg): mail.append(msg)
    monkeypatch.setattr(notify.smtplib,'SMTP_SSL',Smtp)
    monkeypatch.setenv(CHANNEL['target_env'],json.dumps({
        'host':'mail.invalid','from':'sender@example.org','to':'reader@example.org','password':'dummy'}))
    notify.send(dict(CHANNEL,kind='email'),'本地测试')
    assert len(mail)==1 and '本地测试' in mail[0].get_content()


@pytest.mark.parametrize('failure',[httpx.ConnectTimeout,httpx.ReadTimeout,httpx.HTTPStatusError])
def test_outage_isolation_and_bounded_retries(client, monkeypatch, failure):
    monkeypatch.setenv(CHANNEL['target_env'],DEST)
    client.post('/api/channels',json=CHANNEL).raise_for_status()
    def fail(*args):
        if failure is httpx.HTTPStatusError:
            raise failure(DEST,request=httpx.Request('POST',DEST),response=httpx.Response(429))
        raise failure(DEST)
    monkeypatch.setattr(notify,'send',fail)
    with db.tx() as conn:
        db.audit(conn,'shop-a','接管','通知测试','order-1','warn')
    orders = client.get('/api/state').json()['orders']
    for _ in range(5):
        notify.dispatch()
        with db.tx() as conn:
            conn.execute('UPDATE outbox SET next_at=0')
    with db.tx(False) as conn:
        job = db.one(conn,'SELECT * FROM outbox')
        assert job['status']=='failed'
        assert job['attempts']==(3 if failure is httpx.ConnectTimeout else 1)
    assert client.get('/api/state').json()['orders']==orders
    assert DEST not in client.get('/api/audit').text


@pytest.mark.parametrize('changed', [False, True])
def test_restore_waits_for_short_poll_but_never_overwrites_new_data(client, changed):
    import asyncio

    payload = client.get('/api/backup').content
    state = client.app.state

    async def start_tick():
        state.active += 1
        def finish():
            try:
                if changed:
                    with db.tx() as conn:
                        db.audit(conn, '', '系统设置', '后台资料已更新')
            finally:
                state.active -= 1
        asyncio.get_running_loop().call_later(.1, finish)

    client.portal.call(start_tick)
    result = client.post('/api/restore', content=payload)
    if changed:
        assert result.status_code == 409 and '数据已变化' in result.json()['detail']
        assert not client.get('/api/state').json()['frozen']
    else:
        assert result.status_code == 200 and result.json()['frozen']


def test_restore_transaction_and_freeze(client,tmp_path,monkeypatch):
    monkeypatch.setenv(CHANNEL['target_env'],DEST)
    client.post('/api/channels',json=CHANNEL).raise_for_status()
    with db.tx() as conn:
        db.audit(conn,'shop-a','暂停','需要核对','order-1','warn')
    payload = client.get('/api/backup').content
    document = json.loads(payload)
    assert 'meta' not in document['tables'] and 'outbox' not in document['tables']
    assert DEST.encode() not in payload and b'only-for-unit-tests' not in payload
    damaged = document.copy()
    damaged.pop('sha256')
    damaged['tables']['notices'].append(['broken'])
    damaged['sha256'] = hashlib.sha256(archive.encode(damaged)).hexdigest()
    baseline = client.get('/api/state').json()
    for bad in (payload[:-4],b'{}',payload.replace(b'shop-a',b'shop-x'),archive.encode(damaged)):
        assert client.post('/api/restore',content=bad).status_code==400
        assert client.get('/api/state').json()==baseline
    assert client.post('/api/restore',content=payload).json()['frozen']
    assert (tmp_path/'before-restore.json').exists()
    assert client.post('/api/shops',json={'name':'异常变更'}).status_code==409
    assert not client.get('/api/state').json()['channels'][0]['enabled']
    assert client.post('/api/unfreeze',json={}).is_success
    with db.tx(False) as conn:
        assert not db.one(conn,'SELECT 1 FROM outbox')
    assert client.post('/api/reset',json={'confirm':'NO'}).status_code == 400
    assert client.post('/api/reset',json={'confirm':'RESET'}).is_success
    assert not client.get('/api/auth').json()['setup']
