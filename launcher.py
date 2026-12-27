"""Windows entry point and headless Docker process."""
import argparse
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn
from filelock import FileLock, Timeout

from fish import __version__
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


def main():
    parser = argparse.ArgumentParser(description="鱼伴 · 本地辅助客服与模拟交易工作台")
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--host",default="127.0.0.1")
    parser.add_argument("--no-browser",action="store_true")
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
        if not args.no_browser:
            open_ui(url)
            return
        sys.exit("此数据目录已有实例运行，请先停止原程序。")
    try:
        print(f"鱼伴 v{__version__} · 辅助客服、只读核对与模拟交易  {url}\n不会自动发信、改价或发货。关闭浏览器不影响服务。按 Ctrl+C 停止。",flush=True)
        if not args.no_browser:
            threading.Thread(target=open_ui,args=(url,),daemon=True).start()
        uvicorn.run(create_app(folder),host=args.host,port=args.port,access_log=False,
                    proxy_headers=False,log_level="warning",timeout_graceful_shutdown=5)
    finally:
        lock.release()


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    main()
