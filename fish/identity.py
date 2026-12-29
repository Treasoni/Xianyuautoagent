"""Single owner. Password verifier stays local and sessions expire on restart."""
import hashlib
import secrets
import time
from collections import deque
from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from .db import audit, one, problem, tx

router = APIRouter()
LIFETIME = 12 * 3600


class Login(BaseModel):
    password: str = Field(min_length=10, max_length=160)


def authenticated(request: Request):
    token = request.cookies.get("fish_session", "")
    return request.app.state.sessions.get(token, 0) > time.monotonic()


def owner(db):
    return one(db,"SELECT value FROM meta WHERE key='owner'")


def issue(request, response):
    t = time.monotonic()
    sessions = request.app.state.sessions
    for key in list(sessions):
        if sessions.get(key,0) <= t:
            sessions.pop(key, None)
    token = secrets.token_urlsafe(32)
    sessions[token] = t + LIFETIME
    response.set_cookie("fish_session", token, httponly=True, samesite='strict',
                        max_age=LIFETIME, secure=request.url.scheme == 'https')
    return {"authenticated": True, "setup": False}


def derive(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 600000).hex()


@router.get('/auth')
def info(request: Request):
    with tx(False) as db:
        return {"setup":not owner(db),"authenticated":authenticated(request)}


@router.post('/setup')
def setup(credentials: Login, request: Request, response: Response):
    with tx() as db:
        if owner(db):
            problem('管理员已设置，请登录',409)
        salt = secrets.token_hex(16)
        digest = derive(credentials.password,salt)
        db.execute("INSERT INTO meta VALUES('owner',?)", (salt + "." + digest,))
        audit(db,'','系统设置','管理员初始化完成')
    return issue(request,response)


@router.post('/login')
def login(credentials: Login, request: Request, response: Response):
    failures: deque = request.app.state.failures
    with tx() as db:
        current = time.monotonic()
        while failures and failures[0] < current - 60:
            failures.popleft()
        if len(failures) >= 8:
            problem('尝试过于频繁，请稍后登录',429)
        user = owner(db)
        if not user:
            problem('请先设置管理员',409)
        salt, digest = user['value'].split('.')
        if not secrets.compare_digest(derive(credentials.password,salt), digest):
            failures.append(current)
            problem('密码错误',401)
        failures.clear()
        audit(db,'','登录','管理员已登录')
    return issue(request,response)


@router.post('/logout')
async def logout(request: Request, response: Response):
    request.app.state.reader.revoke()
    state = request.app.state
    owner = request.cookies.get("fish_session", "")
    state.sessions.pop(owner, None)
    await state.personal.logout(owner)
    response.delete_cookie("fish_session")
    return {"authenticated":False}
