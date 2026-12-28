"""网页和文件之间的“接线员”：收到网页的请求，交给 storage.py 处理。"""

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .glb_info import GlbError
from .language import Reply, use_english
from .storage import Storage, UserError

ROOT = Path(__file__).resolve().parent.parent
LOCAL_NAMES = {"127.0.0.1", "localhost"}


def parse(text):
    try:
        data = json.loads(text)
    except ValueError as error:
        raise UserError("网页发来的内容读不懂，请刷新后再试。") from error
    if not isinstance(data, dict):
        raise UserError("网页发来的内容读不懂，请刷新后再试。")
    return data


def flag(data, name):
    if not isinstance(data.get(name), bool):
        raise UserError("网页发来的内容读不懂，请刷新后再试。")
    return data[name]


def pack(files):
    return [(Path(f.filename or "文件").name, f.file) for f in files]


def open_folder(path):
    """在文件管理器里打开：Windows 用 startfile，Mac 用 open，Linux 用 xdg-open。"""
    if sys.platform == "win32":
        os.startfile(path)
        return
    command = "open" if sys.platform == "darwin" else "xdg-open"
    try:
        # 换一个会话打开，关掉程序时不会把文件管理器也带走
        subprocess.Popen([command, str(path)], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError as error:
        raise UserError(f"这台电脑上没有能打开文件夹的程序。文件夹在：{path}") from error


def create_app(data_dir, web_dir=ROOT / "frontend" / "dist"):
    app = FastAPI(title="追洄 · Walk Back In", docs_url=None, redoc_url=None, openapi_url=None, default_response_class=Reply)
    storage = app.state.storage = Storage(data_dir)

    @app.middleware("http")
    async def only_this_computer(request: Request, call_next):
        """只接受本机网页的请求，别的网站不能偷偷读写你的记忆。"""
        use_english.set(request.headers.get("x-language") == "en")
        host = request.headers.get("host", "")
        origin = request.headers.get("origin")
        ok = urlsplit("//" + host).hostname in LOCAL_NAMES
        if origin is not None and origin != f"http://{host}":
            ok = False
        if request.headers.get("sec-fetch-site") == "cross-site" and request.url.path.startswith("/api"):
            ok = False
        if not ok:
            return Reply({"error": "只能从本机打开。"}, 403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        if not request.url.path.startswith("/assets/"):
            # 每次都问一下有没有新的，免得程序更新后浏览器还显示旧网页
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    @app.exception_handler(UserError)
    async def user_error(_, error):
        return Reply({"error": str(error)}, error.status)

    @app.exception_handler(GlbError)
    async def glb_error(_, error):
        return Reply({"error": str(error)}, 400)

    @app.exception_handler(OSError)
    async def disk_error(_, error):
        return Reply({"error": f"读写硬盘时出错，这次没有保存成功：{error}"}, 500)

    # 下面都用普通 def（不是 async def），FastAPI 会放到后台线程里跑

    @app.get("/api/hello")
    def hello():
        return {"app": "walk-back-in", "version": 9}  # 网页用 version 判断后台是不是旧的

    @app.get("/api/dwellings")
    def dwellings():
        return storage.list_dwellings()

    @app.post("/api/dwellings")
    def create(name: str = Form(""), model: UploadFile = File(...)):
        return storage.create_dwelling(name, Path(model.filename or "").name, model.file)

    @app.get("/api/dwellings/{dwelling_id}")
    def open_dwelling(dwelling_id: str):
        return storage.open_dwelling(dwelling_id)

    @app.get("/api/dwellings/{dwelling_id}/models/{version}")
    def model(dwelling_id: str, version: str):
        folder = storage.folder(dwelling_id)
        path = storage.model_path(folder, storage.read(folder, "dwelling.json"), version)
        return FileResponse(path, media_type="model/gltf-binary")

    @app.post("/api/dwellings/{dwelling_id}/model")
    def update_model(dwelling_id: str, model: UploadFile = File(...)):
        return storage.update_model(dwelling_id, Path(model.filename or "").name, model.file)

    @app.post("/api/dwellings/{dwelling_id}/model/back")
    def switch_back(dwelling_id: str, data: str = Form(...)):
        return storage.switch_back(dwelling_id, parse(data).get("version"))

    @app.put("/api/dwellings/{dwelling_id}/places/{place_id}/where")
    def resolve_place(dwelling_id: str, place_id: str, data: str = Form(...)):
        return storage.resolve_place(dwelling_id, place_id, parse(data))

    @app.put("/api/dwellings/{dwelling_id}/name")
    def rename(dwelling_id: str, data: str = Form(...)):
        return storage.rename(dwelling_id, parse(data).get("name"))

    @app.post("/api/dwellings/{dwelling_id}/deleted")
    def delete_dwelling(dwelling_id: str, data: str = Form(...)):
        wanted = parse(data)
        memories = wanted.get("memories", [])
        if not isinstance(memories, list) or not all(isinstance(m, str) for m in memories):
            raise UserError("网页发来的内容读不懂，请刷新后再试。")
        return storage.set_dwelling_deleted(dwelling_id, flag(wanted, "deleted"), memories)

    @app.post("/api/dwellings/{dwelling_id}/folder")
    def show_folder(dwelling_id: str):
        """在文件管理器里打开。只能打开 dwellings 里真实存在的文件夹。"""
        open_folder(storage.folder(dwelling_id).resolve())
        return {}

    @app.put("/api/dwellings/{dwelling_id}/start")
    def start(dwelling_id: str, data: str = Form(...)):
        return storage.set_start(dwelling_id, parse(data))

    @app.put("/api/dwellings/{dwelling_id}/recall")
    def recall(dwelling_id: str, data: str = Form(...)):
        return storage.set_recall(dwelling_id, parse(data))

    @app.post("/api/dwellings/{dwelling_id}/memories")
    def add(dwelling_id: str, data: str = Form(...), files: list[UploadFile] = File([])):
        return storage.add_memory(dwelling_id, parse(data), pack(files))

    @app.put("/api/dwellings/{dwelling_id}/placed/{placed_id}")
    def edit_placed(dwelling_id: str, placed_id: str, data: str = Form(...), files: list[UploadFile] = File([])):
        return storage.edit_placed(dwelling_id, placed_id, parse(data), pack(files))

    @app.put("/api/dwellings/{dwelling_id}/places/{place_id}")
    def edit_place(dwelling_id: str, place_id: str, data: str = Form(...)):
        return storage.edit_place(dwelling_id, place_id, parse(data))

    @app.post("/api/dwellings/{dwelling_id}/placed/{placed_id}/removed")
    def removed(dwelling_id: str, placed_id: str, data: str = Form(...)):
        return storage.set_removed(dwelling_id, placed_id, flag(parse(data), "removed"))

    # ---------- 记忆海 ----------

    @app.get("/api/memories")
    def memories():
        return storage.list_memories()

    @app.post("/api/memories")
    def new_memory(data: str = Form(...), files: list[UploadFile] = File([])):
        return storage.new_memory(parse(data), pack(files))

    @app.put("/api/memories/keep")
    def keep(data: str = Form(...)):
        wanted = parse(data)
        agreed, dwellings = wanted.get("agreed", []), wanted.get("agreed_dwellings", [])
        for names in (agreed, dwellings):
            if not isinstance(names, list) or not all(isinstance(m, str) for m in names):
                raise UserError("网页发来的内容读不懂，请刷新后再试。")
        return storage.set_keep(wanted.get("days"), wanted.get("dwelling_days"), agreed, dwellings)

    @app.post("/api/memories/folder")
    def show_library():
        open_folder(storage.library().resolve())
        return {}

    @app.put("/api/memories/{memory_id}")
    def edit(memory_id: str, data: str = Form(...), files: list[UploadFile] = File([])):
        return storage.edit_memory(memory_id, parse(data), pack(files))

    @app.get("/api/memories/{memory_id}/history")
    def history(memory_id: str):
        return storage.history(memory_id)

    @app.post("/api/memories/{memory_id}/history/{version_id}")
    def restore_version(memory_id: str, version_id: str, data: str = Form(...)):
        return storage.restore_version(memory_id, version_id, parse(data).get("updated_at"))

    @app.post("/api/memories/{memory_id}/deleted")
    def deleted(memory_id: str, data: str = Form(...)):
        wanted = parse(data)
        return storage.set_deleted(memory_id, wanted.get("updated_at"), flag(wanted, "deleted"))

    @app.get("/api/media/{file_id}")
    def media(file_id: str, download: bool = False):
        path, item = storage.media_path(file_id)
        kind = "text/plain; charset=utf-8" if item["kind"] == "text" else None
        return FileResponse(
            path, media_type=kind, filename=item["original_name"],
            content_disposition_type="attachment" if download else "inline",
        )

    if Path(web_dir).is_dir():
        app.mount("/", StaticFiles(directory=web_dir, html=True))
    return app


def default_data_dir():
    return Path(os.environ.get("WALK_BACK_IN_DATA") or ROOT / "dwellings")
