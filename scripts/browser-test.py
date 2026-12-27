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

from playwright.sync_api import expect, sync_playwright
from extra_flows import run as check_management

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build'
SILENT = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def check_package(archive):
    """Stop the release before extracting or publishing an unexpected file."""
    docs = {'Yuban/README.md': ROOT/'README.md',
            'Yuban/QuickStart.txt': ROOT/'docs/assist-guide.md',
            **{'Yuban/docs/'+f: ROOT/'docs'/f for f in (
                'assist-guide.md','personal-seller.md','reconcile.md','vault.md')}}
    required = set(docs) | {'Yuban/Yuban.exe', 'Yuban/_internal/web/dist/index.html'}
    seen = set()
    for item in archive.infolist():
        name = item.filename.replace(chr(92), '/')
        parts = name.lower().rstrip('/').split('/')
        if (parts[0] != 'yuban' or any(p in ('', '..', '.') or ':' in p for p in parts)
                or name.lower() in seen):
            raise ValueError('Unexpected ZIP path or duplicate entry')
        seen.add(name.lower())
        if item.is_dir():
            continue
        required.discard(name)
        if name in docs:
            if archive.read(item).replace(b'\r\n', b'\n') != docs[name].read_bytes().replace(b'\r\n', b'\n'):
                raise ValueError('Packaged documentation differs from the reviewed source')
        elif name not in ('Yuban/Yuban.exe', 'Yuban/_internal/certifi/cacert.pem',
                           'Yuban/_internal/base_library.zip'):
            if (not name.startswith('Yuban/_internal/')
                    or any(p.startswith(('.env', '.git')) or p in
                            ('data', 'logs', 'backups', 'private', 'cookies', 'sessions', 'screenshots',
                             'browser_profiles', 'user_data', 'secrets', 'tokens', 'exports', 'accounts')
                           for p in parts)
                        or re.search(r'\.(?:db|sqlite3?)(?:-.*)?$|\.(?:log|bak|pem|key|pfx|p12|zip|har|csv|yuban|json|session)$',
                                 parts[-1])):
                raise ValueError('Unexpected local data or configuration in Windows ZIP')
    if required or archive.testzip() is not None:
        raise ValueError('Incomplete or corrupt Windows ZIP')
    print('Windows ZIP file list and bundled guides checked')


@contextmanager
def serve(program, directory, port):
    env = {k:v for k,v in os.environ.items() if not k.startswith('FISH_')}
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
    fit()
    press(ui('assist-template-parcel'))
    expect(ui('assist-price')).to_have_value('99')
    fit()
    press(ui('assist-save'))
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
