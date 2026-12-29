"""Drive the actual same-origin application in Chrome. Always use an empty test directory."""
import argparse
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from contextlib import contextmanager
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright
from extra_flows import run as check_management

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build'
SILENT = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def check_package(archive):
    """Stop the release before extracting or publishing an unexpected file."""
    from runpy import run_path
    run_path(str(ROOT/'scripts/build-check.py'))['check_package'](archive)


@contextmanager
def serve(program, directory, port, *, bridge_env=None):
    env = {k:v for k,v in os.environ.items() if not k.startswith('FISH_')}
    env.update(bridge_env or {})
    env.update(FISH_DATA=str(directory),PYTHONUTF8='1')
    command = program + ['--port',str(port),'--no-browser']
    options = dict(cwd=directory.parent,env=env,creationflags=SILENT,stdin=subprocess.DEVNULL)
    proc = subprocess.Popen(command, **options)
    url = f'http://127.0.0.1:{port}'
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        for _ in range(180):
            if proc.poll() is not None:
                raise RuntimeError(f'Application stopped on startup ({proc.returncode})')
            try:
                with opener.open(url+'/api/health',timeout=2) as r:
                    assert b'"simulation":true' in r.read()
                    break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError('Startup timed out')
        duplicate = subprocess.run(command,capture_output=True,timeout=30,**options)
        assert duplicate.returncode and b'Traceback' not in duplicate.stderr
        yield url
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=15)


def check_duty_http(program, tmp):
    """Loopback only. Provision a disposable seller, restart and exercise both roles."""
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    folder = tmp / "adapter"
    headers = {"X-Requested-With": "fish"}
    password = {"password": secrets.token_urlsafe(20)}

    def post(client, path, data):
        result = client.post("/api/" + path, json=data)
        result.raise_for_status()
        return result.json()

    with serve(program, folder, port) as url, httpx.Client(base_url=url, headers=headers, trust_env=False) as owner:
        post(owner, "setup", password)
        account = post(owner, "assist/accounts", dict(name="联调档案", channel="local"))
        key = account["id"]
        product = post(owner, "assist/products", dict(account_id=key, name="练习册", variant="月卡",
                       delivery="card", price=2900, floor=2600, shipping=0, stock=1))
        config = owner.get("/api/duty/" + key).json()
        assert not config["ready"] and not config["delivery_ready"]
    roles = {config[k]:secrets.token_urlsafe(32) for k in ("env", "delivery_env")}
    base = f"bridge/{key}/"

    def adapter(role):
        auth = headers | {"Authorization":"Bearer " + roles[config[role]]}
        return httpx.Client(base_url=url, headers=auth, trust_env=False)

    with serve(program, folder, port, bridge_env=roles) as url:
        with httpx.Client(base_url=url, headers=headers, trust_env=False) as owner:
            post(owner, "login", password)
            post(owner, "duty/rules", dict(account_id=key, account_version=1, version=1,
                 product_id=product["id"], revision=0, enabled=True, auto_delivery=True,
                 sku="month", policy={"steps":[100,100]}, codes=["LOCAL-DEMO-ONLY"]))
        with adapter("env") as chat, adapter("delivery_env") as pay:
            row, = post(chat, base+"catalog", {})
            assert post(pay, base+"catalog", {}) == [row]
            event = dict(**row, thread="sample", qty=1)
            for index, price in enumerate((2800,2700)):
                answer = post(chat, base+"messages", dict(**event, event_id=f"m{index}",
                              sent_at=int(time.time()), text="再便宜点"))
                assert answer["action"] == "reply" and answer["total"] == price
                post(chat, base+"reply-ack", dict(id=answer["id"], ok=True))
            now = int(time.time())
            order = dict(**event, order_ref="order-1", checked_at=now, paid_at=now,
                         status="awaiting_dispatch", paid=2700, shipping=0, refund="none",
                         refunded=0, single_sku=True)
            assert chat.post("/api/"+base+"orders", json=order).status_code == 401
            delivery = post(pay, base+"orders", order)
            assert delivery["contents"] == ["LOCAL-DEMO-ONLY"]
    with serve(program, folder, port, bridge_env=roles) as url, adapter("delivery_env") as pay:
        again = post(pay, base+"orders", order | {"checked_at":int(time.time())})
        assert again["action"] == "duplicate" and "contents" not in again and again["id"] == delivery["id"]
        result = post(pay, base+"delivery-ack", dict(id=again["id"], ok=True))
        assert result["status"] == "sent"
    print("local HTTP adapters, negotiation, payment, restart, deduplication and receipts passed")


def check_readonly_form(page, press, fit, confirm):
    """Test the confirmation UI with synthetic data, without configuring a service."""
    ui = page.get_by_test_id
    actions = []
    connected = False
    identifiers = dict(order_no='42'*10, provider_product='201', provider_item='301',
                       provider_sku='401')

    def local(route):
        nonlocal connected
        request = route.request
        if request.method=='POST':
            action = request.url.rsplit('/', 1)[-1]
            actions.append(action)
            if action=='lookup':
                assert connected
                assert all(request.post_data_json[k]==v for k,v in identifiers.items())
                route.fulfill(json=dict(source='xgj',matched=False,qty=1,baseline=10500,
                    expected=10500,paid=10500,refunded=0,payment='待发货',refund='待商家处理',
                    issues=['存在售后记录'],checked_at=int(time.time())))
                return
            assert action in ('connect','disconnect')
            connected = action=='connect'
        route.fulfill(json=dict(configured=True,ready=True,connected=connected,reasons=[],
            expires=int(time.time())+600 if connected else 0,checked_at=int(time.time()) if connected else 0))

    path = '**/api/readonly/*'
    page.route(path,local)
    try:
        press(ui('readonly-refresh'))
        expect(ui('readonly-status')).to_contain_text('待核验')
        press(ui('readonly-connect'))
        confirm('联网核验')
        expect(ui('readonly-status')).to_contain_text('已核验')
        for key, value in identifiers.items():
            ui('readonly-'+key).fill(value)
        press(ui('readonly-lookup'))
        confirm('取消')
        expect(page.locator('.el-message-box')).to_have_count(0)
        expect(ui('readonly-order_no')).to_have_value(identifiers['order_no'])
        assert actions==['connect']
        press(ui('readonly-lookup'))
        confirm('查询这一单')
        expect(ui('readonly-result')).to_contain_text('存在售后记录')
        expect(ui('readonly-order_no')).to_have_value('')
        fit()
        press(ui('readonly-disconnect'))
        expect(ui('readonly-status')).to_contain_text('待核验')
        expect(ui('readonly-result')).to_have_count(0)
        assert actions==['connect','lookup','disconnect']
    finally:
        page.unroute(path,local)


def check_shop_wizard(page, press, fit, confirm):
    """Mock the local API. Never call the provider or ask for real credentials."""
    ui = page.get_by_test_id
    actions = []
    path = '**/api/readonly/*'
    def local(route):
        req = route.request
        if req.method=='POST':
            action = req.url.rsplit('/',1)[-1]
            actions.append(action)
            if action=='identify':
                assert req.post_data_json['confirm'] is True
                route.fulfill(json=dict(ticket='a'*32,nickname='店•••铺',suffix='1234',
                    confirm_before=int(time.time())+120,expires=int(time.time())+3600))
                return
            if action=='bind':
                assert req.post_data_json['ticket']=='a'*32
            else:
                assert action=='disconnect'
        linked = bool(actions and actions[-1]=='bind')
        route.fulfill(json=dict(personal=True,configured=True,ready=linked,connected=linked,
            can_identify=not linked,expires=int(time.time())+600 if linked else 0,reasons=[]))
    page.route(path,local)
    try:
        press(ui('assist-switch'))
        press(ui('wizard-identify'))
        confirm('取消')
        expect(page.locator('.el-message-box')).to_have_count(0)
        assert not actions
        press(ui('wizard-identify'))
        confirm('查询店铺')
        expect(ui('wizard-candidate')).to_contain_text('1234')
        fit()
        press(ui('wizard-bind'))
        confirm('确认连接')
        expect(ui('wizard-state')).to_contain_text('店铺已核验')
        press(ui('wizard-cancel'))
        expect(ui('wizard-identify')).to_be_enabled()
        assert actions==['identify','bind','disconnect']
    finally:
        page.unroute(path,local)


def check_vault(page, tag, press, fit, tmp, confirm):
    ui = page.get_by_test_id
    def jump(key):
        page.evaluate('key => location.hash=key',key)
    jump('system')
    key = secrets.token_urlsafe(18)
    ui('vault-key').fill(key)
    ui('vault-repeat').fill(key)
    with page.expect_download() as event:
        press(ui('vault-save'))
    backup = tmp/(tag+'.yuban')
    event.value.save_as(backup)
    assert all(s.encode() not in backup.read_bytes() for s in (key,'书房小铺','收纳袋'))
    press(ui('vault-load-mode'))
    ui('vault-file').set_input_files(backup)
    ui('vault-key').fill(key+'x')
    press(ui('vault-load'))
    expect(ui('vault-error')).to_be_visible()
    expect(ui('vault-key')).to_have_value('')
    ui('vault-prefix').fill('迁移')
    ui('vault-key').fill(key)
    press(ui('vault-load'))
    confirm('恢复为暂停档案')
    expect(ui('vault-result')).to_contain_text('已恢复 1')
    fit()
    jump('access')
    ui('profile-select').select_option(label='迁移书房小铺')
    expect(ui('profile-risk')).to_contain_text('恢复店铺')
    expect(ui('access-channel')).to_have_value('local')
    press(ui('profile-remove'))
    confirm('删除档案')
    expect(ui('profile-select').locator('option')).to_have_count(1)
    print(tag,'encrypted backup, wrong passphrase and paused copy passed')


def check_login_panel(page, press, confirm, fit):
    """Exercise the actual UI with a disposable stand-in, never a live login in CI."""
    ui = page.get_by_test_id
    expect(ui("personal-login")).to_be_visible()
    expect(ui("personal-status")).to_have_text(re.compile("未登录|暂不可用"))
    path = "**/api/personal/**"
    calls = []
    sample = dict(status="idle", bound=False, session="", hint="演练窗口", identity="")
    def respond(route):
        if route.request.method == "POST":
            action = route.request.url.rsplit("/", 1)[-1]
            calls.append(action)
            assert route.request.post_data_json["session"] == sample["session"]
            if action == "start":
                sample.update(status="confirm",session="a"*32,identity="演***甲 · 本机核对码 abcdef")
            elif action == "confirm":
                sample.update(status="connected",bound=True)
            elif action == "disconnect":
                sample.update(status="closed",session="",identity="")
            elif action == "forget":
                sample.update(status="idle",bound=False)
        route.fulfill(json=sample)
    page.route(path, respond)
    try:
        press(ui("personal-refresh"))
        expect(ui("personal-login")).to_contain_text("演练窗口")
        press(ui("personal-start"))
        confirm("打开官网")
        expect(ui("personal-login")).to_contain_text("本机核对码")
        expect(ui("personal-messages")).to_have_count(0)
        fit()
        press(ui("personal-confirm"))
        expect(ui("personal-status")).to_have_text("网页已连接")
        press(ui("personal-messages"))
        press(ui("personal-disconnect"))
        expect(ui("personal-login")).not_to_contain_text("本机核对码")
        press(ui("personal-forget"))
        confirm("解除关联")
        expect(ui("personal-status")).to_have_text("未登录")
        assert calls == ["start","confirm","messages","disconnect","forget"]
    finally:
        page.unroute(path, respond)
    press(ui("personal-refresh"))
    expect(ui("personal-login")).not_to_contain_text("演练窗口")
    fit()


def check_live_panel(page, press, confirm, fit, capture):
    """Drive the real controls with an isolated owner and simulated message echoes."""
    ui = page.get_by_test_id
    personal = "**/api/personal/**"
    live = "**/api/live/**"
    mappings = "**/api/readonly/*/mappings"
    owner = dict(status="connected", bound=True, session="b"*32, identity="演***乙", hint="测试窗口")
    idle = dict(status="idle", token="", rev=0, hint="请在官网选择会话", product_id="", qty=1, managed=False,
                thread="", messages=[], draft="", busy=False, unread=0, can_auto=False)
    idle.update(records=[], delay_seconds=0, wait_seconds=0, received=0, sent=0, remaining_seconds=0)
    idle.update(continuous=False, uptime_seconds=0, heartbeat_seconds=0, retry_seconds=0, cooldown_seconds=0)
    off = dict(enabled=False, status="off", hint="", age_seconds=None, items=[], picked_seconds=[0, 0, 0])
    discovery = dict(off)
    manual = dict(enabled=False, revision=0, delay_seconds=8, entries=[], waiting=0,
                  oldest_seconds=0, opened=0, review=0, hint="仅本次登录窗口有效。")
    reception = dict(manual)
    links = []
    candidate = dict(id="c"*32, slot=1, position=3, unread=2, age_seconds=4, fresh=True)
    tabs = {i: dict(idle, slot=i, opened=i == 1) for i in (1, 2, 3)}
    calls = []

    def respond(route):
        req = route.request
        data = req.post_data_json if req.method == "POST" else {}
        number = data["slot"] if data else int(httpx.URL(req.url).params.get("slot", "1"))
        state = tabs[number]
        if req.method == "POST":
            action = req.url.rsplit("/", 1)[-1]
            assert data["session"] == owner["session"] and data["token"] == state["token"]
            assert data["rev"] == state["rev"]
            calls.append(action)
            if action not in ("open", "takeover_all", "discover", "undiscover", "pick", "reception", "unreception"):
                state["rev"] += 1
            if action == "open":
                state.update(opened=True, hint="已打开官网消息标签。")
            elif action == "discover":
                discovery.update(enabled=True, status="ready", hint="仅列出已加载的普通未读会话。",
                                 items=[candidate], age_seconds=0)
            elif action == "undiscover":
                discovery.update(off)
            elif action == "reception":
                config = data["reception"]
                assert config["revision"] == reception["revision"] and config["delay_seconds"] == 5
                mode = "draft" if reception["enabled"] else "auto"
                assert config["entries"] == [dict(product_id=links[0]["product_id"], version=1,
                                                  mode=mode, clarify=mode == "auto")]
                discovery.update(enabled=True, status="ready", items=[candidate], age_seconds=1)
                reception.update(enabled=True, revision=config["revision"]+1, delay_seconds=5, entries=config["entries"],
                                 waiting=1, oldest_seconds=67, opened=2, review=1, hint="已打开新咨询，请核对。")
                if mode == "draft":
                    state.update(status="watching", managed=True, continuous=True, token="d"*32, rev=1,
                                 thread="abc01233", product_id=links[0]["product_id"], can_auto=False, can_send=True,
                                 draft="面料是棉布。", hint="已生成建议。", delay_seconds=5,
                                 messages=[dict(role="buyer", text="这款是什么材质？")])
            elif action == "unreception":
                assert data["reception"] == dict(revision=reception["revision"], delay_seconds=0, entries=[])
                reception.update(dict(manual, revision=reception["revision"]+1))
                state.update(status="human", rev=state["rev"]+1, hint="已转人工。", draft="", can_send=False)
            elif action == "pick":
                assert data["candidate"] == candidate["id"] and number == 3 and not state["opened"]
                state.update(opened=True)
                discovery.update(items=[], picked_seconds=[0, 0, 120])
            elif action == "watch":
                assert state["opened"] and data["qty"] == 1 and data["version"] == 1
                assert data["delay_seconds"] == (8 if number == 1 else 0)
                assert data.get("continuous", False) is (number == 3)
                state.update(status="watching", token=str(number)*32, product_id=data["product_id"],
                             thread=f"abc0123{number}", hint="已为最新咨询拟稿，请核对后发送。", unread=2,
                             delay_seconds=data["delay_seconds"], received=1, remaining_seconds=1780,
                             records=[dict(at=int(time.time()),event="生成建议",detail="关键词")],
                             messages=[dict(role="buyer", text="这款是什么材质？")],
                             draft="面料是棉布。", can_auto=True)
                if number == 3:
                    assert discovery["picked_seconds"][2] == 120
                    discovery.update(picked_seconds=[0, 0, 0])
                    state.update(continuous=True, remaining_seconds=0, uptime_seconds=93617, heartbeat_seconds=1)
            elif action == "send":
                state["messages"].append(dict(role="seller", text=state["draft"]))
                state.update(hint="官网已显示本次回复。", draft="", sent=1)
            elif action == "stop":
                state.update(idle)
            elif action == "takeover":
                state.update(status="human", hint="已由人工接管。", draft="", wait_seconds=0)
            elif action == "takeover_all":
                if reception["enabled"]:
                    reception.update(dict(manual, revision=reception["revision"]+1))
                for tab in tabs.values():
                    if tab["status"] in ("watching","auto"):
                        tab.update(status="human", hint="已由人工接管。", draft="", wait_seconds=0,
                                   rev=tab["rev"]+1)
            elif action == "resume":
                state.update(status="watching", hint="只为后续消息拟稿。")
            else:
                assert action == "auto"
                state.update(status="auto", hint="仅自动回复此后收到的新咨询。", wait_seconds=state["delay_seconds"])
        fields = ("slot","status","opened","thread","product_id","qty","busy","received","sent",
                  "retry_seconds","cooldown_seconds")
        route.fulfill(json=dict(state, discovery=discovery, reception=reception,
                                slots=[{k: s[k] for k in fields} for s in tabs.values()]))

    page.route(personal, lambda r: r.fulfill(json=owner))
    page.route(mappings, lambda r: r.fulfill(json=links))
    page.route(live, respond)
    try:
        press(ui("personal-refresh"))
        expect(ui("live-status")).to_have_text("未监听")
        ui("live-qty").fill("0")
        expect(ui("live-watch")).to_be_disabled()
        ui("live-qty").fill("1")
        ui("live-delay").fill("31")
        expect(ui("live-watch")).to_be_disabled()
        ui("live-delay").fill("8")
        press(ui("live-watch"))
        confirm("开始监听")
        expect(ui("live-draft")).to_have_text("面料是棉布。")
        press(ui("live-records-toggle"))
        expect(ui("live-records")).to_contain_text("关键词")
        expect(ui("live-stats")).to_contain_text("8 秒")
        fit()
        capture("live")
        press(ui("live-send"))
        confirm("取消")
        expect(page.locator('.el-message-box')).to_have_count(0)
        assert calls == ["watch"]
        press(ui("live-send"))
        confirm("确认发送")
        expect(ui("live-messages")).to_contain_text("面料是棉布。")
        press(ui("live-auto"))
        confirm("开启自动回复")
        expect(ui("live-status")).to_have_text("自动回复中")
        expect(ui("live-countdown")).to_be_visible()
        press(ui("live-slot-2"))
        expect(ui("live-status")).to_have_text("未监听")
        expect(ui("live-reminder")).to_be_visible()
        expect(ui("live-watch")).to_be_disabled()
        press(ui("live-open"))
        press(ui("live-watch"))
        confirm("开始监听")
        expect(ui("live-draft")).to_be_visible()
        fit()
        capture("multi-live")
        press(ui("live-takeover-all"))
        expect(ui("live-status")).to_have_text("已转人工")
        expect(ui("live-reminder")).to_have_count(0)
        press(ui("live-stop"))
        expect(ui("live-status")).to_have_text("未监听")
        press(ui("live-slot-1"))
        expect(ui("live-status")).to_have_text("已转人工")
        press(ui("live-resume"))
        expect(ui("live-status")).to_have_text("监听拟稿中")
        fit()
        press(ui("live-takeover"))
        expect(ui("live-status")).to_have_text("已转人工")
        press(ui("live-stop"))
        expect(ui("live-status")).to_have_text("未监听")
        assert calls == ["watch", "send", "auto", "open", "watch", "takeover_all", "stop",
                         "resume", "takeover", "stop"]
        press(ui("live-slot-3"))
        expect(ui("live-open")).to_contain_text("打开官网标签 3")
        press(ui("live-discover"))
        expect(page.locator(".el-message-box")).to_contain_text("登录过期")
        confirm("开启发现")
        expect(ui("live-discovery")).to_contain_text("新增 1 个")
        expect(ui("live-discovery")).to_contain_text("左侧第 3 行")
        fit()
        capture("discovery")
        press(ui("live-pick-0"))
        expect(page.locator(".el-message-box")).to_contain_text("变成已读")
        confirm("取消")
        expect(page.locator(".el-message-box")).to_have_count(0)
        assert calls[-1] == "discover"
        press(ui("live-pick-0"))
        confirm("确认打开")
        expect(ui("live-picked")).to_contain_text("最后一条文字咨询")
        expect(ui("live-status")).to_have_text("未监听")
        expect(ui("live-continuous")).not_to_be_checked()
        ui("live-continuous").check()
        press(ui("live-watch"))
        expect(page.locator(".el-message-box")).to_contain_text("登录过期")
        confirm("开始监听")
        expect(ui("live-status")).to_have_text("监听拟稿中")
        expect(ui("live-stats")).to_contain_text("26 小时")
        expect(ui("live-health")).to_contain_text("上次成功读取")
        expect(ui("live-draft")).to_be_visible()
        fit()
        capture("continuous")
        tabs[3].update(retry_seconds=4, can_auto=False, draft="", rev=2)
        expect(ui("live-status")).to_have_text("读取重试中")
        expect(ui("live-auto")).to_be_disabled()
        expect(ui("live-takeover")).to_be_enabled()
        tabs[3].update(retry_seconds=0, cooldown_seconds=127, status="human", rev=3)
        expect(ui("live-status")).to_have_text("发送限频")
        expect(ui("live-auto")).to_be_disabled()
        fit()
        press(ui("live-undiscover"))
        expect(ui("live-discovery")).to_contain_text("未开启")
        expect(ui("live-status")).to_have_text("发送限频")
        press(ui("live-stop"))
        expect(ui("live-status")).to_have_text("未监听")
        assert calls[10:] == ["discover", "pick", "watch", "undiscover", "stop"]
        expect(ui("reception-status")).to_have_text("未开启")
        press(ui("reception-toggle"))
        expect(ui("reception-mode-0")).to_be_disabled()
        expect(ui("reception-start")).to_be_disabled()
        press(ui("reception-toggle"))
        links.append(dict(product_id=ui("live-product").input_value(), version=1, provider_item="12345",
                          provider_product=None, provider_sku=None, mapping_version=1))
        press(ui("reception-toggle"))
        expect(ui("reception-mode-0")).to_have_value("manual")
        expect(ui("reception-start")).to_be_disabled()
        ui("reception-mode-0").select_option("auto")
        ui("reception-clarify-0").check()
        ui("reception-delay").fill("31")
        expect(ui("reception-start")).to_be_disabled()
        ui("reception-delay").fill("5")
        press(ui("reception-start"))
        expect(page.locator(".el-message-box")).to_contain_text("变为已读")
        expect(page.locator(".el-message-box")).to_contain_text("真实买家")
        confirm("取消")
        expect(page.locator(".el-message-box")).to_have_count(0)
        assert "reception" not in calls
        fit()
        capture("reception")
        press(ui("reception-start"))
        confirm("确认开启接待")
        expect(ui("reception-status")).to_have_text("自动回复中")
        expect(ui("live-reminder")).to_be_visible()
        expect(ui("live-takeover-all")).to_be_enabled()
        expect(ui("reception-counts")).to_contain_text("1 分 7 秒")
        expect(ui("live-pick-0")).to_have_count(0)
        expect(ui("live-undiscover")).to_have_count(0)
        press(ui("reception-toggle"))
        expect(ui("reception-mode-0")).to_have_value("auto")
        ui("reception-mode-0").select_option("draft")
        press(ui("reception-start"))
        confirm("确认更新")
        expect(ui("reception-status")).to_have_text("仅拟稿")
        expect(ui("live-managed")).to_be_visible()
        expect(ui("live-auto")).to_have_count(0)
        expect(ui("live-send")).to_be_enabled()
        fit()
        capture("managed")
        press(ui("reception-stop"))
        expect(ui("reception-status")).to_have_text("未开启")
        expect(ui("live-status")).to_have_text("已转人工")
        expect(ui("live-resume")).to_have_count(0)
        expect(ui("live-undiscover")).to_be_enabled()
        press(ui("live-stop"))
        press(ui("live-undiscover"))
        expect(ui("live-discovery")).to_contain_text("未开启")
        assert calls[-5:] == ["reception", "reception", "unreception", "stop", "undiscover"]
    finally:
        page.unroute(personal)
        page.unroute(mappings)
        page.unroute(live, respond)
    press(ui("personal-refresh"))
    expect(ui("live-inbox")).to_have_count(0)


def check_assistant(page, tag, press, fit, tmp):
    ui = page.get_by_test_id
    def capture(name):
        page.locator('.success-toast').last.wait_for(state='hidden')
        page.evaluate('window.scrollTo(0,0)')
        page.screenshot(path=BUILD/(tag+'-'+name+'.png'),full_page=True)
    def confirm(name):
        press(page.locator('.el-message-box').get_by_role('button',name=name,exact=True))
    press(ui('start-assist'))
    expect(ui('profile-create')).to_be_visible()
    fit()
    ui('profile-name').fill('书房小铺')
    press(ui('profile-create'))
    expect(page.locator('[data-testid^="assist-template-"]')).to_have_count(5)
    check_login_panel(page, press, confirm, fit)
    capture('personal-login')
    fit()
    press(ui('assist-template-parcel'))
    expect(ui('assist-price')).to_have_value('99')
    fit()
    press(ui('assist-save'))
    expect(ui('assist-rehearse')).to_be_enabled()
    press(ui('duty-open'))
    expect(ui('duty-enabled')).to_be_disabled()
    expect(ui('duty-auto-delivery')).to_be_disabled()
    press(ui('duty-shared-toggle'))
    ui('duty-shared-word-0').fill('清洁')
    ui('duty-shared-reply-0').fill('建议用软布擦拭。')
    press(ui('duty-shared-save'))
    confirm('确认保存')
    expect(page.locator('.success-toast').last).to_contain_text('已保存通用关键词')
    fit()
    capture('shared')
    press(ui('duty-shared-toggle'))
    ui('duty-word-0').fill('材质')
    ui('duty-reply-0').fill('面料是棉布。')
    ui('duty-welcome').fill('您好，想了解哪一款？')
    ui('duty-steps').fill('3,5,2')
    press(ui('duty-save'))
    expect(page.locator('.success-toast').last).to_contain_text('已保存值守规则')
    expect(ui('duty-steps')).to_have_value('3, 5, 2')
    def trial(question, answer):
        ui('duty-input').fill(question)
        press(ui('duty-send'))
        expect(ui('duty-result')).to_contain_text(answer)
    trial('如何清洁？','建议用软布擦拭。')
    trial('什么材质？','面料是棉布。')
    trial('可以优惠吗？','102.00')
    trial('再便宜点','97.00')
    trial('再便宜点','96.00')
    expect(ui('duty-summary')).to_contain_text('3 轮')
    fit()
    capture('duty')
    trial('我已经付款了','转人工')
    expect(ui('duty-send')).to_be_disabled()
    press(ui('duty-reset'))
    trial('你好','想了解哪一款')
    trial('你好','静默')
    press(ui('duty-back'))
    check_live_panel(page, press, confirm, fit, capture)
    press(ui('assist-rehearse'))
    expect(ui('assist-rehearsal')).to_contain_text('105')
    expect(ui('personal-inbox')).to_have_attribute('href','https://www.goofish.com/im')
    press(ui('personal-open'))
    ui('personal-text').fill('测试 https://example.org')
    press(ui('personal-use'))
    expect(ui('personal-notice')).to_be_visible()
    expect(ui('assist-text')).to_have_value('')
    ui('personal-text').fill('92 包邮')
    press(ui('personal-use'))
    expect(ui('assist-text')).to_have_value('92 包邮')
    press(ui('assist-generate'))
    expect(ui('assist-draft')).to_contain_text('98')
    expect(ui('assist-copy')).to_be_visible()
    fit()
    capture('assistant')
    press(ui('assist-sent'))
    expect(ui('assist-context')).to_contain_text('98')
    ui('assist-text').fill('再便宜点')
    press(ui('assist-generate'))
    expect(ui('assist-draft')).to_contain_text('98')
    press(ui('assist-end'))
    expect(ui('assist-context')).to_have_count(0)
    press(ui('assist-takeover'))
    expect(ui('assist-text')).to_be_disabled()
    press(ui('assist-end'))
    expect(ui('assist-text')).to_be_enabled()
    first = ui('profile-select').input_value()
    press(ui('assist-review'))
    press(ui('readonly-example'))
    press(ui('readonly-compare'))
    expect(ui('readonly-result')).to_contain_text('未发现差异')
    expect(ui('readonly-result')).to_contain_text('105')
    fit()
    ui('readonly-paid').fill('104.99')
    expect(ui('readonly-result')).to_have_count(0)
    press(ui('readonly-compare'))
    expect(ui('readonly-result')).to_contain_text('实付与应付不一致')
    expect(ui('readonly-result')).to_contain_text('0.01')
    fit()
    capture('readonly')
    def paste(amounts):
        ui('readonly-paste').evaluate("""(el,value) => {
            const clip = new DataTransfer()
            clip.setData('text/plain',value)
            el.dispatchEvent(new ClipboardEvent('paste',{clipboardData:clip,cancelable:true}))
        }""", amounts)
    paste('应付 99\n实付 99\n多余行')
    expect(ui('readonly-paste-note')).to_contain_text('未填入')
    expect(ui('readonly-paid')).to_have_value('104.99')
    paste('应付 99\n实付 99\n已退金额 0')
    expect(ui('readonly-paid')).to_have_value('99')
    expect(ui('readonly-payment')).to_have_value('unknown')
    ui('readonly-payment').select_option('paid')
    ui('readonly-refund').select_option('none')
    ui('readonly-adjust').check()
    for key,val in [('agreed','95'),('discount','1'),('freight','5')]:
        ui('readonly-'+key).fill(val)
    ui('readonly-confirmed').check()
    press(ui('readonly-compare'))
    expect(ui('readonly-result')).to_contain_text('未发现差异')
    fit()
    link='https://www.goofish.com/item?id=123456'
    press(ui('readonly-map-toggle'))
    ui('readonly-map-item').fill(link+'&sample=ignored')
    press(ui('readonly-map-save'))
    confirm('保存关联')
    expect(ui('readonly-map-open')).to_have_attribute('href',link)
    page.evaluate("location.hash='assist'")
    press(ui('personal-open'))
    ui('personal-text').fill(link)
    press(ui('personal-use'))
    expect(ui('personal-pick')).to_have_count(1)
    press(ui('personal-pick'))
    press(ui('assist-review'))
    expect(ui('readonly-map-open')).to_have_attribute('href',link)
    press(ui('readonly-map-toggle'))
    press(ui('readonly-map-remove'))
    confirm('解除关联')
    expect(ui('readonly-map-open')).to_have_count(0)
    press(ui('readonly-example'))
    press(ui('readonly-clear'))
    expect(ui('readonly-paid')).to_have_value('')
    press(ui('readonly-authorized'))
    expect(ui('readonly-status')).to_contain_text('未配置')
    expect(ui('readonly-connect')).to_be_disabled()
    expect(ui('readonly-order_no')).to_have_count(0)
    fit()
    check_readonly_form(page,press,fit,confirm)
    press(ui('readonly-manual'))
    press(ui('assist-switch'))
    expect(ui('access-save')).to_be_visible()
    press(ui('assist-switch'))
    expect(ui('assist-product')).to_be_visible()
    print(tag,'manual comparison, discrepancy and disabled remote access passed')
    press(ui('profile-add'))
    ui('profile-name').fill('另一家店')
    ui('profile-channel').select_option('partner')
    press(ui('profile-create'))
    expect(ui('assist-template-card')).to_be_visible()
    expect(ui('assist-product')).to_have_count(0)
    check_shop_wizard(page,press,fit,confirm)
    press(ui('profile-remove'))
    confirm('删除档案')
    expect(ui('profile-select')).to_have_value(first)
    press(ui('assist-switch'))
    expect(ui('assist-text')).to_have_value('')
    expect(ui('assist-draft')).to_have_count(0)
    ui('assist-text').fill('我已付款，请发货')
    press(ui('assist-generate'))
    expect(ui('assist-draft')).to_contain_text('需要人工处理')
    expect(ui('assist-copy')).to_have_count(0)
    press(ui('safety-toggle'))
    expect(ui('assist-text')).to_be_disabled()
    expect(ui('assist-draft')).to_have_count(0)
    press(ui('safety-toggle'))
    confirm('恢复本地处理')
    expect(ui('assist-rehearse')).to_be_enabled()
    press(ui('profile-risk'))
    expect(ui('assist-rehearse')).to_be_disabled()
    press(ui('profile-risk'))
    confirm('确认恢复')
    expect(ui('assist-rehearse')).to_be_enabled()
    press(ui('assist-switch'))
    ui('access-channel').select_option('official')
    ui('check-reply').select_option('documented')
    with page.expect_response('**/api/assist/accounts') as response:
        press(ui('access-save'))
    assert response.value.json()['checks']['reply']=='documented'
    expect(ui('access-save')).to_be_enabled()
    fit()
    capture('access')
    page.reload()
    expect(ui('check-reply')).to_have_value('documented')
    expect(ui('access-channel')).to_have_value('official')
    check_vault(page,tag,press,fit,tmp,confirm)
    press(ui('profile-remove'))
    confirm('删除档案')
    expect(ui('profile-create')).to_be_visible()
    print(tag,'local onboarding, quote, rehearsal, emergency stop and access records passed')


def run(page, url, mobile, password, tmp):
    tag = 'mobile' if mobile else 'desktop'
    ui = page.get_by_test_id
    button = lambda name: page.get_by_role('button', name=name, exact=True)
    def press(locator):
        expect(locator).to_be_enabled()
        if mobile:
            locator.tap()
        else:
            locator.press('Enter')
    def nav(key):
        if mobile:
            press(button('打开导航'))
        press(ui('nav-'+key))
        expect(page).to_have_url(url+'/#'+key)
        if not mobile:
            # Wait for the Vue route change and its focus handoff before Enter.
            expect(ui('nav-'+key)).to_have_attribute('aria-current', 'page')
            expect(page.locator('main.content')).to_be_focused()
        expect(page.locator('.content h1').first).to_be_visible()
    def fit():
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+2'),page.url
    page.goto(url)
    ui('password').wait_for()
    fit()
    if not mobile:
        page.screenshot(path=BUILD/'setup.png')
        ui('password').fill('short')
        ui('confirm-password').fill('short')
        press(ui('submit-auth'))
        expect(page.get_by_role('alert')).to_contain_text('10')
        ui('confirm-password').fill(password)
    ui('password').fill(password)
    press(ui('submit-auth'))
    expect(page.locator('.content')).to_be_visible()
    page.screenshot(path=BUILD/(tag+'-dashboard.png'))
    fit()
    check_assistant(page,tag,press,fit,tmp)
    nav('sim')
    ui('sim-sku').select_option('sku-year' if mobile else 'sku-month')
    ui('sim-buyer').fill('演练乙' if mobile else '演练甲')
    ui('sim-input').fill('请问怎么发货，能便宜一点吗？')
    if mobile:
        press(ui('sim-send'))
    else:
        ui('sim-input').press('Enter')
    expect(page.get_by_role('log')).to_contain_text('智能客服')
    expect(page.get_by_text(re.compile('使用报价'))).to_be_visible()
    fit()
    press(ui('sim-buy'))
    if mobile:
        press(page.get_by_role('button',name=re.compile('同意改为')))
        press(button('确认改价'))
    expect(ui('sim-pay')).to_be_enabled()
    press(button('暂停订单'))
    press(button('恢复处理'))
    press(page.locator('.el-message-box').get_by_role('button',name='恢复处理',exact=True))
    press(ui('sim-pay'))
    expect(ui('sim-units').locator('code')).to_have_count(1)
    code = ui('sim-units').locator('code').inner_text()
    assert code.startswith('SIM-YEAR-' if mobile else 'SIM-MONTH-')
    order = ui('sim-order').locator('dd').first.inner_text()
    for _ in range(2):
        with page.expect_response('**/api/sim/events') as response:
            press(ui('sim-replay'))
        assert response.value.ok
    expect(ui('sim-units').locator('code')).to_have_text(code)
    fit()
    page.screenshot(path=BUILD/(tag+'-trade.png'),full_page=True)
    press(button('接管'))
    press(button('恢复自动'))
    expect(button('接管')).to_be_enabled()
    nav('audit')
    with page.expect_response(re.compile('/api/audit\\?.*q='+re.escape(order))) as response:
        page.get_by_label('搜索日志').fill(order)
    assert response.value.json()['total']>0 and code not in response.value.text()
    expect(page.locator('tbody tr').first).to_be_visible()
    with page.expect_download() as download:
        press(page.get_by_text('导出筛选结果'))
    assert code not in download.value.path().read_text(encoding='utf-8-sig')
    fit()
    for menu in ('orders','chat','shops','products','pools','models','notices','system'):
        nav(menu)
        fit()
    with page.expect_download() as download:
        press(ui('backup'))
    backup = tmp / 'trial.json'
    download.value.save_as(backup)
    assert password not in backup.read_text(encoding='utf-8')
    ui('restore-file').set_input_files(backup)
    press(ui('restore'))
    press(button('确认恢复'))
    press(ui('unfreeze'))
    press(button('恢复运行'))
    expect(ui('unfreeze')).to_have_count(0)
    snapshot = page.request.get(url+'/api/state').json()
    assert not snapshot['frozen'] and len(snapshot['orders'])==(2 if mobile else 1)
    assert not snapshot['usage'] and not snapshot['channels']
    print(tag, 'auth, quote, approval/pause, payment replay, audit, restore and navigation passed')


def main():
    args = argparse.ArgumentParser()
    args.add_argument('--zip',type=Path,help='locally built Windows zip to test in isolation')
    args.add_argument('--exe',type=Path)
    cli = args.parse_args()
    BUILD.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as scratch, sync_playwright() as pw:
        tmp = Path(scratch)
        program = [sys.executable, str(ROOT/'launcher.py')]
        if cli.zip:
            with zipfile.ZipFile(cli.zip) as archive:
                check_package(archive)
                archive.extractall(tmp)
            program = [str(tmp/'Yuban'/'Yuban.exe')]
        if cli.exe:
            program = [str(cli.exe.resolve())]
        check_duty_http(program, tmp)
        locations = [Path(os.environ.get('PROGRAMFILES',''))/'Google/Chrome/Application/chrome.exe',
                     Path(os.environ.get('PROGRAMFILES(X86)',''))/'Microsoft/Edge/Application/msedge.exe']
        executable = os.getenv('CHROME_BIN') or next((str(f) for f in locations if f.is_file()),None)
        browser = pw.chromium.launch(executable_path=executable,headless=True)
        password = secrets.token_urlsafe(20)
        failures = []
        for mode in ('desktop','mobile','management'):
            mobile = mode == 'mobile'
            with socket.socket() as s:
                s.bind(('127.0.0.1',0))
                port = s.getsockname()[1]
            with serve(program,tmp/'store',port) as url:
                page = browser.new_page(viewport=dict(width=390 if mobile else 1440,height=844 if mobile else 960),
                    has_touch=mobile,is_mobile=mobile,locale='zh-CN',reduced_motion='reduce')
                page.set_default_timeout(8000)
                page.on('pageerror',lambda e: failures.append(str(e)))
                def observe(response):
                    if response.status>=400 and response.url.startswith(url+'/api'):
                        failures.append(f'{response.status} {response.url}')
                page.on('response',observe)
                try:
                    if mode=='management':
                        page.goto(url)
                        page.get_by_test_id('password').fill(password)
                        page.get_by_test_id('submit-auth').click()
                        page.locator('.content').wait_for()
                        check_management(page)
                    else:
                        run(page,url,mobile,password,tmp)
                except Exception:
                    page.screenshot(path=BUILD/'browser-error.png',full_page=True)
                    print('Last page',page.url,'errors:',failures)
                    raise
                finally:
                    page.close()
                assert not failures,failures
        browser.close()


if __name__=='__main__':
    main()
