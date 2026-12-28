"""Windows entry point and headless Docker process."""
import argparse
import getpass
import os
import sys
import threading
import time
import urllib.request
import webbrowser
import warnings

import uvicorn
from filelock import FileLock, Timeout

from fish import __version__, xgj
from fish.main import create_app, data_path, web_root


def open_ui(url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(60):
        try:
            with opener.open(url+'/api/health',timeout=1) as resp:
                if b'"simulation":true' in resp.read(512):
                    webbrowser.open(url)
                    return
        except OSError:
            pass
        time.sleep(.25)


def personal_credentials(host):
    if host != "127.0.0.1" or not sys.stdin.isatty() or not sys.stderr.isatty():
        sys.exit("单店向导需要在本机交互式终端启动，且只能监听 127.0.0.1。")
    if any(key.startswith("FISH_XGJ_") and value and value != "0" for key,value in os.environ.items()):
        sys.exit("已检测到服务商环境配置。请使用原启动方式，或在未配置这些变量的终端使用向导。")
    print("个人店铺只读向导 · 仅用于已获授权的闲管家自研进销存应用。")
    print("不需要闲鱼登录信息。输入仅在本次运行中使用，登录工作台并确认后才会查询店铺。")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            appid = getpass.getpass("应用 AppKey（输入不可见）: ")
            secret = getpass.getpass("应用 AppSecret（输入不可见）: ")
            return xgj.Application(appid, secret)
    except (getpass.GetPassWarning, EOFError, KeyboardInterrupt, OSError, xgj.Unavailable):
        sys.exit("输入已取消或格式无效，未发起查询。")


def main():
    parser = argparse.ArgumentParser(description="鱼伴 · 本地辅助客服与模拟交易工作台")
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--host",default="127.0.0.1")
    parser.add_argument("--no-browser",action="store_true")
    parser.add_argument("--personal",action="store_true",help="从本机终端临时加载单店只读应用")
    args = parser.parse_args()
    if not (web_root()/'index.html').is_file():
        sys.exit("缺少管理网页，请先在 web 目录执行 npm ci 和 npm run build。")
    folder=data_path()
    folder.mkdir(parents=True,exist_ok=True)
    url=f"http://127.0.0.1:{args.port}"
    try:
        lock = FileLock(str(folder/'launcher.lock'),timeout=0)
        lock.acquire()
    except Timeout:
        if args.personal:
            sys.exit("请先关闭正在运行的鱼伴，再启动单店向导。")
        if not args.no_browser:
            open_ui(url)
            return
        sys.exit("此数据目录已有实例运行，请先停止原程序。")
    try:
        app = personal_credentials(args.host) if args.personal else None
        print(f"鱼伴 v{__version__} · 个人卖家助手与模拟交易  {url}\n个人会话监听需单独开启，确认发送或开启自动回复会向真实买家发消息。启用了值守规则的本机接入程序可取得回复与交付内容。按 Ctrl+C 停止。",flush=True)
        if not args.no_browser:
            threading.Thread(target=open_ui,args=(url,),daemon=True).start()
        uvicorn.run(create_app(folder,personal_app=app,desktop_login=args.host == '127.0.0.1'),
                    host=args.host,port=args.port,access_log=False,
                    proxy_headers=False,log_level="warning",timeout_graceful_shutdown=5)
    finally:
        lock.release()


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    main()
