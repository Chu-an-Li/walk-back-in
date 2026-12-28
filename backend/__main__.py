"""启动程序：python -m backend   （加 --no-browser 就不自动打开网页）"""

import argparse
import json
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from .main import ROOT, create_app, default_data_dir

HOST = "127.0.0.1"  # 只有这台电脑能访问，不要改成 0.0.0.0


def keep_clearing(storage):
    """启动时和之后每小时，清空一次保留期满的记忆。"""
    while True:
        try:
            storage.clear_expired()
        except Exception as error:  # 清不了就先留着，不能影响正常使用
            print("这次没能清理到期的记忆，下次再试 / Couldn't erase expired memories, will try again:", error)
        time.sleep(3600)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8777)
    parser.add_argument("--no-browser", action="store_true")
    options = parser.parse_args()
    url = f"http://{HOST}:{options.port}/"

    if not (ROOT / "frontend" / "dist" / "index.html").exists():
        sys.exit("网页还没有准备好，请先运行“安装.bat”（Mac 和 Linux 是 install.sh）。\nThe web page isn't ready yet. Please run “install.bat” first (“install.sh” on Mac and Linux).")

    with socket.socket() as probe:
        busy = probe.connect_ex((HOST, options.port)) == 0
    if busy:
        # 两个程序同时写同一批文件会乱，所以只允许开一个
        try:
            with urllib.request.urlopen(url + "api/hello", timeout=3) as reply:
                ours = json.load(reply).get("app") == "walk-back-in"
        except (OSError, ValueError):
            ours = False
        if ours:
            print("追洄已经在运行了 / Walk Back In is already running:", url)
            if not options.no_browser:
                webbrowser.open(url)
            return
        sys.exit(f"端口 {options.port} 被别的程序占用了。请关掉那个程序再试。\nPort {options.port} is used by another program. Please close it and try again.")

    data_dir = default_data_dir()
    print("追洄 · Walk Back In:", url)
    print("源流文件夹 / Dwellings folder:", data_dir)
    print("用完后关掉这个窗口就可以。/ Close this window when you are done.")
    if not options.no_browser:
        threading.Timer(1.5, webbrowser.open, [url]).start()
    app = create_app(data_dir)
    threading.Thread(target=keep_clearing, args=[app.state.storage], daemon=True).start()
    uvicorn.run(app, host=HOST, port=options.port, log_level="warning")


if __name__ == "__main__":
    main()
