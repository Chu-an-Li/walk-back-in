"""把记忆和源流存成普通文件夹。

dwellings/
    记忆海/              所有记忆的内容都在这里，不管放在哪个源流
        memories.json    标题、文字、文件清单，和每条记忆最近 5 次改动前的样子
        media/           图片、声音、视频原文件
        settings.json    删除的记忆、源流各保留多少天
        backup/
    我的学校/            一个源流
        dwelling.json    名称、模型版本、起点
        places.json      位置，以及哪条记忆放在哪个位置、怎么出现；更新过模型的，还有更新前的位置
        models/          现在用的模型，和前一版
        backup/          每次改动之前的 json，自动留最近 5 份

同一条记忆可以放在好几个源流里，也可以先只在记忆海里。

保证不丢东西的办法：
1. 媒体文件先完整写到硬盘，再改 json。
2. json 先写到临时文件，写完才一下子换掉旧的，断电也不会只剩半个文件。
3. 删除记忆或整个源流都只是打个标记，可以恢复。只有删除满了保留期限的记忆
   和源流，才由 clear_expired 真正清空。整个程序只有那里会删掉用户存好的文件。
4. json 坏了就报错停下，绝不会用空内容盖掉它。
"""

import hashlib
import json
import math
import os
import re
import shutil
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from . import glb_info, matching

KEEP_BACKUPS = 5
KEEP_HISTORY = 5  # 每条记忆的“历史”留几版
KEEP_DAYS = (5, 7, 14, 30)  # 删除的记忆和源流可以保留多少天
DEFAULT_KEEP = 30
DAY = timedelta(days=1)
OLD_INFO = "palace.json"
LIBRARY = "记忆海"
OLD_LIBRARY = "记忆库"  # 以前叫这个名字，启动时会改成新的
BEFORE_MOVE = "搬进记忆库之前"  # 旧的 memories.json 和 media 收在源流的这个文件夹里
# 更新模型时会变的几项。顺序、出现方式和名称不在里面，所以一直跟着位置走
WHERE = ("kind", "position", "radius", "view", "object", "model_version", "match", "clue")
CONTENT = ("title", "text", "files", "removed_files", "deleted_at")

# 后缀 -> 类型。只收浏览器一般能打开的格式。
FILE_KINDS = {
    ".txt": "text", ".md": "text",
    ".jpg": "image", ".jpeg": "image", ".png": "image", ".gif": "image",
    ".webp": "image", ".bmp": "image", ".avif": "image",
    ".mp3": "audio", ".wav": "audio", ".m4a": "audio", ".ogg": "audio",
    ".oga": "audio", ".opus": "audio", ".flac": "audio", ".aac": "audio",
    ".mp4": "video", ".webm": "video", ".mov": "video", ".m4v": "video",
}


# 回忆模式：记忆怎么出现。没有设置过的源流用这一份默认值。
RECALL_MODES = ("near", "gaze", "click", "hidden")  # 走近 / 看一会儿 / 点光点 / 完全隐藏
DEFAULT_RECALL = {
    "mode": "click",
    "distance": 2.5,      # 走近时浮现：离多近（米）
    "gaze_seconds": 1.5,  # 看一会儿后浮现：看多久（秒）
    "glow": True,         # 浮现之前，要不要先显示一个淡淡的光点
    "autoplay": False,    # 出现时自动播放声音和视频
}


class UserError(Exception):
    """可以直接显示给用户看的错误。status 是网页状态码。"""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def now():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def moment(text):
    """把记录里的时间读成可以比较的时间。没有或读不懂就是 None。"""
    try:
        time = datetime.fromisoformat(text)
        return time if time.tzinfo else None
    except (TypeError, ValueError):
        return None


def new_id(prefix):
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def safe_name(text, fallback):
    """去掉 Windows 文件名不能用的字符，中文保留。"""
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text).strip(" .")[:60].strip(" .")
    if not text or re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", text):
        return fallback
    return text


def write_and_sync(path, chunks):
    """写文件，并等它真正落到硬盘上。返回 (字节数, sha256)。"""
    digest, size = hashlib.sha256(), 0
    with open(path, "xb") as f:
        for chunk in chunks:
            f.write(chunk)
            digest.update(chunk)
            size += len(chunk)
        f.flush()
        os.fsync(f.fileno())
    return size, digest.hexdigest()


def read_chunks(stream):
    while chunk := stream.read(1024 * 1024):
        yield chunk


def number(value, low, high, what):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise UserError(f"{what}不对。")
    return float(value)


def point(value, what="坐标"):
    if not isinstance(value, list) or len(value) != 3:
        raise UserError(f"{what}不对。")
    return [round(number(v, -1e6, 1e6, what), 4) for v in value]


def short_text(value, limit, what):
    if not isinstance(value, str):
        raise UserError(f"{what}不对。")
    if len(value) > limit:
        raise UserError(f"{what}太长了，最多 {limit} 个字。")
    return value.strip()


def check_recall(value):
    """检查网页发来的出现方式。"""
    if not isinstance(value, dict) or value.get("mode") not in RECALL_MODES:
        raise UserError("出现方式不对。")
    if not isinstance(value.get("glow"), bool) or not isinstance(value.get("autoplay"), bool):
        raise UserError("出现方式里的开关不对。")
    return {
        "mode": value["mode"],
        "distance": number(value.get("distance"), 0.5, 50, "距离"),
        "gaze_seconds": number(value.get("gaze_seconds"), 0.3, 10, "时间"),
        "glow": value["glow"],
        "autoplay": value["autoplay"],
    }


def own_recall(data):
    """一条记忆放在某处时自己的设置。None 表示跟随整个源流。"""
    return None if data.get("recall") is None else check_recall(data["recall"])


def file_sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def where(place):
    return {k: place[k] for k in WHERE if k in place}


def put_where(place, values):
    for k in WHERE:
        place.pop(k, None)
    place.update(values)


def find(items, item_id, what):
    for item in items:
        if item["id"] == item_id:
            return item
    raise UserError(f"找不到{what}，请刷新网页。", 404)


def use_new_names(folder):
    """改名之前的文件夹里叫 palace.json，换成现在的名字。只改文件名，内容不动。"""
    old, new = folder / OLD_INFO, folder / "dwelling.json"
    if old.exists() and not new.exists():
        try:
            old.rename(new)
        except OSError:
            pass  # 比如文件正被占用。下面读不到时会明确报错，不会当成空的
    return folder


class Storage:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        # 同一时间只让一个请求改文件，避免互相覆盖
        self.lock = threading.RLock()
        self.library_name = self.find_library()
        for folder in self.dwelling_folders():
            self.finish_switch(folder)

    # ---------- 读写 json ----------

    def folder(self, dwelling_id):
        # 只接受 dwellings 里真实存在的文件夹名，防止用 ..\ 跑到别处
        if dwelling_id not in {p.name for p in self.dwelling_folders()}:
            raise UserError("找不到这个源流。", 404)
        return self.prepare(self.root / dwelling_id)

    def dwelling_folders(self):
        hidden = {self.library_name} if self.library_name else {LIBRARY, OLD_LIBRARY}
        return [p for p in sorted(self.root.iterdir()) if p.is_dir() and not p.name.startswith(".") and p.name not in hidden]

    def prepare(self, folder):
        """旧版本留下的文件夹，第一次用到时换成现在的样子。"""
        use_new_names(folder)
        if not (folder / "places.json").exists() and (folder / "memories.json").exists():
            with self.lock:
                if not (folder / "places.json").exists():
                    self.move_into_library(folder)
        return folder

    def find_library(self):
        """记忆海的文件夹叫什么。旧名字的整个改名，里面一个字都不动；改不了就先用旧名字。"""
        old, new = self.root / OLD_LIBRARY, self.root / LIBRARY
        is_dwelling = lambda folder: (folder / "dwelling.json").exists() or (folder / OLD_INFO).exists()
        # 只看文件夹在不在：里面的 memories.json 不见了，也要照样报错，不能另建一个空的
        if not old.is_dir() or is_dwelling(old):
            return LIBRARY
        if new.exists() and not is_dwelling(new):
            return None  # 两个都有，不能猜
        try:
            if not new.exists():
                old.rename(new)
                return LIBRARY
        except OSError:  # 比如文件夹正开着，下次启动再改
            pass
        return OLD_LIBRARY

    def library(self):
        """记忆海的文件夹。第一次用到时才建，以后文件不见了就报错，不会当成空的。"""
        if self.library_name is None:
            raise UserError(f"“{OLD_LIBRARY}”和“{LIBRARY}”两个文件夹里都有记忆，分不清该用哪个，先停下了，什么都没有改。请关掉程序，把不用的那个移到别处。", 500)
        folder = self.root / self.library_name
        with self.lock:
            if not folder.exists():
                temp = self.root / f".new_{uuid.uuid4().hex}"
                (temp / "media").mkdir(parents=True)
                self.write(temp, "memories.json", {"format": 2, "memories": []})
                temp.rename(folder)
            elif (folder / "dwelling.json").exists() or (folder / OLD_INFO).exists():
                raise UserError(f"有一个源流的文件夹也叫“{self.library_name}”。请关掉程序，给那个文件夹改个名字。", 500)
        return folder

    def move_into_library(self, folder):
        """以前每个源流自己存记忆的内容，现在搬进总的记忆海。

        顺序很重要：先复制文件，再写记忆海，最后写 places.json。中途断电的话，
        旧的 memories.json 还在，下次重新来一遍；编号一样的记忆不会变成两条。
        """
        old = self.read(folder, "memories.json")
        library = self.library()
        store = self.read(library, "memories.json")
        known = {m["id"]: m for m in store["memories"]}
        placed, added = [], False
        for item in old["memories"]:
            for f in item["files"] + item["removed_files"]:
                self.copy_media(folder, library, Path(f["file"]).name)
            memory = {k: v for k, v in item.items() if k not in ("place_id", "recall")}
            same = known.get(memory["id"])
            if same and any(same[k] != memory[k] for k in CONTENT):
                # 比如放回一份旧备份：编号一样，内容不一样。两份都留着
                memory["old_id"] = memory["id"]
                memory["id"], same = new_id("m"), None
            if not same:
                store["memories"].append(memory)
                known[memory["id"]] = memory
                added = True
            placed.append({"id": new_id("r"), "memory_id": memory["id"], "place_id": item["place_id"],
                           "recall": item.get("recall"), "created_at": item["created_at"], "removed_at": None})
        if added:
            self.write(library, "memories.json", store)
        self.write(folder, "places.json", {"format": 2, "places": old["places"], "placed": placed})
        # 到这里已经搬好了。旧的收到一边留着；收不动（比如正被别的程序打开）也不要紧
        try:
            before = folder / BEFORE_MOVE
            before.mkdir(exist_ok=True)
            for name in ("memories.json", "media"):
                if (folder / name).exists() and not (before / name).exists():
                    (folder / name).rename(before / name)
        except OSError:
            pass

    def copy_media(self, folder, library, name):
        """复制一个媒体文件，并核对复制得一模一样。原来就缺的文件跳过，网页上会提示打不开。"""
        source, target = folder / "media" / name, library / "media" / name
        if not source.is_file():
            return
        digest = file_sha256(source)
        if not target.exists():
            temp = target.with_name(f".{uuid.uuid4().hex}.tmp")
            try:
                with open(source, "rb") as f:
                    write_and_sync(temp, read_chunks(f))
                os.replace(temp, target)
            finally:
                temp.unlink(missing_ok=True)
        if file_sha256(target) != digest:
            raise UserError(f"“{source}”和记忆海里的同名文件不一样，先停下了，什么都没有改。", 500)

    def read(self, folder, name):
        path = folder / name
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError
            return data
        except (OSError, ValueError) as error:
            raise UserError(
                f"{path} 读不出来，可能损坏了。程序没有改动它；可以从旁边的 backup 文件夹找回上一份。", 500
            ) from error

    def write(self, folder, name, data, backup=True):
        path = folder / name
        if backup and path.exists():
            backup = folder / "backup"
            backup.mkdir(exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            shutil.copy2(path, backup / f"{path.stem}_{stamp}.json")
            for old in sorted(backup.glob(f"{path.stem}_*.json"))[:-KEEP_BACKUPS]:
                old.unlink()
        temp = folder / f".{name}.{uuid.uuid4().hex}.tmp"
        try:
            write_and_sync(temp, [json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")])
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)

    # ---------- 源流 ----------

    def scan(self):
        """读一遍所有源流。返回 [(文件夹名, dwelling, places, 出错的话)]"""
        result = []
        for folder in self.dwelling_folders():
            try:
                self.prepare(folder)
                dwelling, data = self.read(folder, "dwelling.json"), self.read(folder, "places.json")
                if not isinstance(dwelling.get("name"), str) or not isinstance(data.get("places"), list) or not isinstance(data.get("placed"), list):
                    raise UserError("源流文件内容不完整。")
                result.append((folder.name, dwelling, data, None))
            except (UserError, OSError, KeyError, TypeError) as error:
                result.append((folder.name, None, None, str(error) if isinstance(error, UserError) else "源流文件内容不完整。"))
        return result

    @staticmethod
    def uses(scanned):
        """每条记忆放在哪些地方。{记忆编号: [{dwelling, name, deleted, label}]}"""
        result = {}
        for dwelling_id, dwelling, data, error in scanned:
            if error:
                continue
            labels = {p["id"]: p["label"] for p in data["places"]}
            for item in data["placed"]:
                if not item["removed_at"]:
                    result.setdefault(item["memory_id"], []).append({
                        "placed_id": item["id"], "dwelling": dwelling_id, "name": dwelling["name"],
                        "deleted": bool(dwelling.get("deleted_at")), "label": labels.get(item["place_id"], ""),
                    })
        return result

    def only_here(self, dwelling_id, scanned, alive):
        """只放在这一个源流里的记忆。别的源流（包括已删除、还能找回的）也在用的不算。"""
        return {m for m, places in self.uses(scanned).items() if m in alive and {p["dwelling"] for p in places} == {dwelling_id}}

    def list_dwellings(self):
        with self.lock:
            scanned = self.scan()
            store = self.read(self.library(), "memories.json") if scanned else {"memories": []}
            settings = self.keep_settings() if scanned else None
        alive = {m["id"] for m in store["memories"] if not m["deleted_at"]}
        result = []
        for dwelling_id, dwelling, data, error in scanned:
            if error:  # 坏掉的源流也要列出来，不能让它悄悄消失
                result.append({"id": dwelling_id, "name": dwelling_id, "memory_count": None, "cleared_count": 0, "only_here": 0,
                               "error": error, "deleted": False, "clears_at": None, "strange": [], "update": None, "unsure": 0})
                continue
            # 跟源流一起删的，找回源流时会回来，所以也算在里面；其中已经到期清空的另外数
            with_it = lambda items: {m["id"] for m in items if m.get("deleted_with") == dwelling_id}
            placed = {i["memory_id"] for i in data["placed"] if not i["removed_at"]}
            cleared = placed & with_it(store.get("cleared", []))
            deleted = bool(dwelling.get("deleted_at"))
            here = {i["place_id"] for i in data["placed"] if not i["removed_at"] and i["memory_id"] in alive}
            unsure = sum(p["id"] in here and p["model_version"] != dwelling["current_version"] for p in data["places"])
            try:
                strange = self.strange_files(self.root / dwelling_id) if deleted else []
            except (UserError, OSError, KeyError, TypeError):
                strange = ["读不出来的旧记录"]
            result.append({"id": dwelling_id, "name": dwelling["name"], "memory_count": len(placed & (alive | with_it(store["memories"])) | cleared),
                           "cleared_count": len(cleared), "only_here": len(self.only_here(dwelling_id, scanned, alive)), "error": None,
                           "deleted": deleted, "clears_at": None if strange else self.clears_at(dwelling, settings, "keep_dwelling_days"), "strange": strange,
                           "update": self.update_info(dwelling, data), "unsure": unsure})
        return result

    @staticmethod
    def check_model_name(model_name):
        if not model_name.lower().endswith(".glb"):
            hint = "这是 Blender 文件，请先在 Blender 里用追洄插件“导出给网页”。" if model_name.lower().endswith(".blend") else ""
            raise UserError("只能上传 .glb 文件。" + hint)

    def create_dwelling(self, name, model_name, stream):
        name = short_text(name, 60, "源流名称")
        if not name:
            raise UserError("请给源流起个名字。")
        self.check_model_name(model_name)
        # 先在隐藏的临时文件夹里做好，全部成功才改成正式名字
        temp = self.root / f".new_{uuid.uuid4().hex}"
        try:
            (temp / "models").mkdir(parents=True)
            model = temp / "models" / "v001.glb"
            size, sha256 = write_and_sync(model, read_chunks(stream))
            try:
                info = glb_info.inspect(model)
            except glb_info.GlbError as error:
                raise UserError(str(error)) from error
            self.write(temp, "dwelling.json", {
                "format": 1,
                "name": name,
                "created_at": now(),
                "current_version": "v001",
                "versions": [{
                    "id": "v001", "file": "models/v001.glb", "original_name": model_name,
                    "size": size, "sha256": sha256, "uploaded_at": now(),
                }],
                "start": None,
            })
            self.write(temp, "places.json", {"format": 2, "places": [], "placed": []})
            with self.lock:
                base = safe_name(name, "源流")
                existing = {p.name.lower() for p in self.root.iterdir()} | {LIBRARY, OLD_LIBRARY}
                final, n = base, 2
                while final.lower() in existing:
                    final, n = f"{base}_{n}", n + 1
                temp.rename(self.root / final)
            return {"id": final, "summary": info["summary"]}
        finally:
            if temp.exists():
                shutil.rmtree(temp)

    def model_path(self, folder, dwelling, version_id):
        for version in dwelling["versions"]:
            if version["id"] == version_id:
                path = folder / "models" / Path(version["file"]).name
                if path.is_file():
                    return path
        raise UserError("找不到这个模型文件。", 404)

    def open_dwelling(self, dwelling_id):
        folder = self.folder(dwelling_id)
        with self.lock:
            dwelling = self.read(folder, "dwelling.json")
            if dwelling.get("deleted_at"):
                raise UserError("这个源流已经删除。可以在首页最下面找回。", 410)
            data = self.read(folder, "places.json")
            store = self.read(self.library(), "memories.json")
            memories = {m["id"]: m for m in store["memories"]}
            cleared = {c["id"] for c in store.get("cleared", [])}  # 到期清空的，不算“丢了”
            uses = self.uses(self.scan())
        # 旧源流没有这一项，只在发给网页时补上，不改硬盘上的文件
        dwelling["recall"] = {**DEFAULT_RECALL, **(dwelling.get("recall") or {})}
        info = glb_info.inspect(self.model_path(folder, dwelling, dwelling["current_version"]))
        found = [self.joined(memories[i["memory_id"]], i, uses, dwelling_id) for i in data["placed"] if i["memory_id"] in memories]
        return {"id": dwelling_id, "dwelling": dwelling, "places": [self.shown(p, dwelling) for p in data["places"]], "memories": found,
                "update": self.update_info(dwelling, data),
                "missing": sum(i["memory_id"] not in memories and i["memory_id"] not in cleared for i in data["placed"]), **info}

    # ---------- 更新模型 ----------

    @staticmethod
    def shown(place, dwelling):
        """发给网页的位置。还没对上新模型的，不带旧物体：它的节点索引在新模型里是别的东西。"""
        result = {k: v for k, v in place.items() if k != "clue"}
        if place["model_version"] != dwelling["current_version"]:
            result.pop("object", None)
            result["unsure"] = "lost" if place.get("match", {}).get("status") == "lost" else "confirm"
        return result

    @staticmethod
    def update_info(dwelling, data):
        """最近一次更新的情况，没更新过就是 None。back 是可以换回的那一版。"""
        update = data.get("update")
        if not update:
            return None
        names = {v["id"]: v["original_name"] for v in dwelling["versions"]}
        return {"at": update["at"], "undone": update["undone"], "start_changed": update["start_changed"], "name": names.get(update["current"], ""),
                "back": update["from"] if update["from"] in names else None, "back_name": names.get(update["from"], "")}

    def update_model(self, dwelling_id, model_name, stream):
        """换上新版模型，给每个位置找到新的地方。记忆的内容在记忆海里，这里完全不碰。"""
        folder = self.folder(dwelling_id)
        self.check_model_name(model_name)
        rules = self.load_rules()
        temp = folder / "models" / f".new_{uuid.uuid4().hex}.tmp"
        try:
            size, sha256 = write_and_sync(temp, read_chunks(stream))
            new = self.objects(temp)
            with self.lock:
                dwelling, store = self.read(folder, "dwelling.json"), self.read(folder, "places.json")
                if dwelling.get("deleted_at"):
                    raise UserError("这个源流已经删除。可以在首页最下面找回。", 410)
                current = find(dwelling["versions"], dwelling["current_version"], "现在的模型")
                if current["sha256"] == sha256:
                    raise UserError("这和现在用的是同一个文件，不用更新。改了模型之后，要在 Blender 里重新“导出给网页”。")
                used = [int(n) for n in re.findall(r"v(\d+)\.glb", "\n".join(p.name for p in (folder / "models").iterdir()))]
                number_ = max([int(v["id"][1:]) for v in dwelling["versions"]] + used) + 1
                version = {"id": f"v{number_:03d}", "file": f"models/v{number_:03d}.glb", "original_name": model_name,
                           "size": size, "sha256": sha256, "uploaded_at": now()}
                old = self.objects(self.model_path(folder, dwelling, current["id"]))
                target = folder / version["file"]
                os.replace(temp, target)
                try:
                    self.switch(folder, dwelling, store, version, old, new, rules)
                except BaseException:
                    # 位置已经写成新模型的（退不回去），就把文件留着，下次启动时接着换完
                    if (self.read(folder, "places.json").get("update") or {}).get("current") != version["id"]:
                        target.unlink(missing_ok=True)
                    raise
                self.drop_old_models(folder, dwelling)
                return self.update_info(dwelling, store)
        finally:
            temp.unlink(missing_ok=True)

    def switch_back(self, dwelling_id, version_id):
        """撤销更新，换回另一版模型。再调用一次又会换回来，两边确认过的位置都还记着。"""
        folder = self.folder(dwelling_id)
        rules = self.load_rules()
        with self.lock:
            dwelling, store = self.read(folder, "dwelling.json"), self.read(folder, "places.json")
            update = store.get("update")
            if not update or update["from"] != version_id or update["current"] != dwelling["current_version"]:
                raise UserError("模型刚刚换过了，请刷新后再试。", 409)
            version = find(dwelling["versions"], version_id, "上一版模型")
            new = self.objects(self.model_path(folder, dwelling, version_id))
            old = self.objects(self.model_path(folder, dwelling, dwelling["current_version"]))
            self.switch(folder, dwelling, store, version, old, new, rules, update["before"])
            return self.update_info(dwelling, store)

    @staticmethod
    def load_rules():
        try:
            return matching.load_rules()
        except matching.RulesError as error:
            raise UserError(str(error), 500) from error

    @staticmethod
    def objects(path):
        try:
            return glb_info.inspect(path, full=True)["objects"]
        except glb_info.GlbError as error:
            raise UserError(str(error)) from error

    def switch(self, folder, dwelling, store, version, old, new, rules, saved=None):
        """把源流从现在的模型换到 version。saved 是那一版当时的位置，有的话直接用，不用再猜。

        places.json 先写，里面记着要换到哪一版；dwelling.json 后写。中途断电的话，
        下次启动时 finish_switch 会接着写完，不会出现位置和模型对不上。
        """
        current, saved = dwelling["current_version"], saved or {}
        before = json.loads(json.dumps(store))
        guess = [p for p in store["places"] if p["id"] not in saved]
        results = matching.match_places(old, new, guess, rules, current)
        start_changed = False
        if dwelling.get("start"):
            start = {"id": "start", "kind": "point", "position": dwelling["start"]["position"], "model_version": current}
            start_changed = matching.match_places(old, new, [start], rules, current)["start"]["status"] != "same"
        old_by, new_by = ({o["node_index"]: o for o in items} for items in (old, new))
        for place in store["places"]:
            if place["id"] in saved:
                put_where(place, saved[place["id"]])
            else:
                self.apply_match(place, results[place["id"]], version["id"], current, old_by, new_by)
        store["update"] = {
            "from": current, "current": version["id"], "version": version, "at": now(), "start_changed": start_changed,
            "undone": int(version["id"][1:]) < int(current[1:]), "before": {p["id"]: where(p) for p in before["places"]},
        }
        self.write(folder, "places.json", store)
        try:
            kept = [v for v in dwelling["versions"] if v["id"] == current]
            dwelling["old_models"] = dwelling.get("old_models", []) + [v["file"] for v in dwelling["versions"] if v["id"] not in (current, version["id"])]
            dwelling.update(versions=sorted([*kept, version], key=lambda v: v["id"]), current_version=version["id"])
            self.write(folder, "dwelling.json", dwelling)
        except BaseException:
            self.write(folder, "places.json", before, backup=False)  # 没换成，位置也退回去
            raise

    @staticmethod
    def clean_object(item):
        """物体的记录里不留只有匹配时才用的矩阵等数据。"""
        return {k: v for k, v in item.items() if k not in ("matrix", "own_min", "own_max", "size")}

    def apply_match(self, place, result, version_id, current, old_by, new_by):
        """把匹配的结果写进一个位置。没把握的只记下候选，坐标和原来的物体都不动。"""
        place["match"] = {k: result[k] for k in ("status", "score", "reasons", "candidates")}
        for c in place["match"]["candidates"]:
            c["position"] = [round(v, 4) for v in c["position"]]
            c["view"] = self.moved_view(place, c["position"])
        if result["status"] in ("id", "score"):
            best = place["match"]["candidates"][0]
            place.update(object=self.clean_object(new_by[best["node_index"]]), position=best["position"], model_version=version_id)
            if best["view"]:
                place["view"] = best["view"]
            place.pop("clue", None)
        elif result["status"] == "same":
            place["model_version"] = version_id
        elif place["kind"] == "object" and place["model_version"] == current:
            place["clue"] = old_by.get(place["object"]["node_index"])  # 旧模型以后会删掉，先记下它的样子

    @staticmethod
    def moved_view(place, position):
        """物体挪了多少，当初站的地方也跟着挪多少，这样“走过去”还能看到它。"""
        view = place.get("view")
        if not view:
            return None
        step = [b - a for a, b in zip(place["position"], position)]
        if math.hypot(*step) < matching.CLOSE:
            return view
        return {**view, "position": [round(v + s, 4) for v, s in zip(view["position"], step)]}

    def resolve_place(self, dwelling_id, place_id, wanted):
        """用户决定一个位置放在哪里。拿不准的、自动对上的，都可以这样改。

        to：object 放在某个物体上；point 放在一个点；stay 留在更新前的坐标。
        """
        folder = self.folder(dwelling_id)
        with self.lock:
            dwelling, store = self.read(folder, "dwelling.json"), self.read(folder, "places.json")
            place = find(store["places"], place_id, "这个位置")
            version = dwelling["current_version"]
            if wanted.get("model_version") != version:
                raise UserError("模型已经换了版本，请刷新网页后重新选位置。", 409)
            before = (store.get("update") or {}).get("before", {}).get(place_id)
            match = {"candidates": [], **place.get("match", {}), "status": "chosen", "score": None, "reasons": ["你选的"]}
            if wanted.get("to") == "stay":
                if before:
                    put_where(place, before)
                match["reasons"] = ["你选了留在原来的坐标"]
                kind = "point"
            elif wanted.get("to") in ("object", "point"):
                kind = wanted["to"]
                position = point(wanted.get("position"))
                view = self.check_view(wanted["view"]) if wanted.get("view") else None
                if kind == "object":
                    objects = glb_info.inspect(self.model_path(folder, dwelling, version))["objects"]
                    found = next((o for o in objects if o["node_index"] == wanted.get("node_index")), None)
                    if not found:
                        raise UserError("模型里找不到选中的物体，请重新选。")
                    place["object"] = found
                place["position"] = position
                if view:
                    place["view"] = view
            else:
                raise UserError("网页发来的内容读不懂，请刷新后再试。")
            if kind == "point":
                place.pop("object", None)
                place.setdefault("radius", 0.0)
            else:
                place.pop("radius", None)
            place.pop("clue", None)
            place.update(kind=kind, model_version=version, match=match)
            self.write(folder, "places.json", store)
            return self.shown(place, dwelling)

    def finish_switch(self, folder):
        """上次换模型时正好断电，只写完了一半：启动时接着写完。"""
        try:
            if not (folder / "places.json").exists():
                return
            update, dwelling = self.read(folder, "places.json").get("update"), self.read(folder, "dwelling.json")
            if not update or update["current"] == dwelling["current_version"] or update["from"] != dwelling["current_version"]:
                return
            if not (folder / update["version"]["file"]).is_file():
                return
            keep = [v for v in dwelling["versions"] if v["id"] == update["from"]]
            dwelling["old_models"] = dwelling.get("old_models", []) + [v["file"] for v in dwelling["versions"] if v["id"] not in (update["from"], update["current"])]
            dwelling.update(versions=sorted([*keep, update["version"]], key=lambda v: v["id"]), current_version=update["current"])
            self.write(folder, "dwelling.json", dwelling)
        except (UserError, OSError, KeyError, TypeError, ValueError, AttributeError):
            pass  # 读不出来的，打开那个源流时会明确报错

    def drop_old_models(self, folder, dwelling):
        """只留现在的模型和前一版，更早的删掉。正被占用的，下次更新时再删。"""
        used, left = {v["file"] for v in dwelling["versions"]}, []
        for name in dwelling.get("old_models", []):
            try:
                if name not in used:
                    (folder / "models" / Path(name).name).unlink(missing_ok=True)
            except OSError:
                left.append(name)
        if left != dwelling.get("old_models", []):
            dwelling["old_models"] = left
            try:
                self.write(folder, "dwelling.json", dwelling, backup=False)
            except OSError:
                pass  # 模型已经换好了；这份清单下次再写

    @staticmethod
    def public(memory):
        """发给网页的一条记忆。历史的内容不带，只说有几版，要看时再单独拿。"""
        if "versions" in memory:
            return memory
        return {**{k: v for k, v in memory.items() if k != "history"}, "versions": len(memory.get("history", []))}

    def joined(self, memory, item, uses, dwelling_id):
        """记忆的内容，加上它在这个源流里的位置，合成网页要的一条。"""
        others = [f"这里的“{u['label']}”" if u["dwelling"] == dwelling_id else f"“{u['name']}”" + ("（已删除）" if u["deleted"] else "")
                  for u in uses.get(memory["id"], []) if u["placed_id"] != item["id"]]
        return {**self.public(memory), "placed_id": item["id"], "place_id": item["place_id"], "recall": item["recall"],
                "removed_at": item["removed_at"], "elsewhere": list(dict.fromkeys(others))}

    def check_view(self, view):
        """人站的地方（脚底坐标）和看的方向（弧度）。"""
        if not isinstance(view, dict):
            raise UserError("站立的位置不对。")
        return {
            "position": point(view.get("position")),
            "yaw": number(view.get("yaw"), -1e4, 1e4, "方向"),
            "pitch": number(view.get("pitch"), -2, 2, "方向"),
        }

    def set_start(self, dwelling_id, start):
        folder = self.folder(dwelling_id)
        clean = self.check_view(start)
        with self.lock:
            dwelling = self.read(folder, "dwelling.json")
            dwelling["start"] = clean
            self.write(folder, "dwelling.json", dwelling)
        return clean

    def set_recall(self, dwelling_id, recall):
        """整个源流的默认出现方式。单条记忆自己的设置不受影响。"""
        folder = self.folder(dwelling_id)
        clean = check_recall(recall)
        with self.lock:
            dwelling = self.read(folder, "dwelling.json")
            dwelling["recall"] = clean
            self.write(folder, "dwelling.json", dwelling)
        return clean

    def rename(self, dwelling_id, name):
        """只改显示的名字。文件夹不改名，所以记忆和文件都不受影响。"""
        folder = self.folder(dwelling_id)
        name = short_text(name, 60, "名字")
        if not name:
            raise UserError("名字不能空着。")
        with self.lock:
            dwelling = self.read(folder, "dwelling.json")
            dwelling["name"] = name
            self.write(folder, "dwelling.json", dwelling)
        return {"name": name}

    def set_dwelling_deleted(self, dwelling_id, deleted, memory_ids=()):
        """删除只是打个标记，里面的文件都留在原处，随时可以找回。

        memory_ids：用户选了一起删除的记忆（同样能找回），只能是仅放在这里的。
        别的源流还在用的记忆不会动。找回源流时，跟它一起删的记忆也一起回来。
        """
        folder = self.folder(dwelling_id)
        with self.lock:
            dwelling = self.read(folder, "dwelling.json")
            library = self.library()
            store = self.read(library, "memories.json")
            changed = []
            if deleted and memory_ids:
                scanned = self.scan()
                if any(error for *_, error in scanned):
                    raise UserError("有源流的文件读不出来，没法确认它是不是也在用这些记忆。请先选“保留全部专属记忆”。", 409)
                alive = {m["id"] for m in store["memories"] if not m["deleted_at"]}
                if not set(memory_ids) <= self.only_here(dwelling_id, scanned, alive):
                    raise UserError("选中的记忆刚刚有变化，这次什么都没有删。请刷新后再选。", 409)
                changed = [m for m in store["memories"] if m["id"] in memory_ids]
            elif not deleted:
                changed = [m for m in store["memories"] if m["deleted_at"] and m.get("deleted_with") == dwelling_id]
            time = now()
            for memory in changed:
                self.mark_deleted(memory, deleted)
                memory.update(deleted_with=dwelling_id if deleted else None, updated_at=time)
            # 当初一起删、现在已经到期清空的，找回源流时要告诉用户
            cleared = [] if deleted else [c for c in store.get("cleared", []) if c.get("deleted_with") == dwelling_id]
            for item in cleared:
                item["deleted_with"] = None
            self.mark_deleted(dwelling, deleted)
            # 万一只写成一半，也要停在“记忆还在”的那一边
            steps = [lambda: self.write(folder, "dwelling.json", dwelling)]
            if changed or cleared:
                steps.insert(1 if deleted else 0, lambda: self.write(library, "memories.json", store))
            for step in steps:
                step()
        return {"deleted": deleted, "memories": len(changed), "cleared": len(cleared)}

    # ---------- 记忆 ----------

    def save_files(self, uploads):
        """保存上传的文件。uploads 是 [(原文件名, 文件流), ...]"""
        for name, _ in uploads:  # 先全部检查一遍，再开始写
            if Path(name).suffix.lower() not in FILE_KINDS:
                raise UserError(f"“{name}”的格式不支持。图片请用 JPG/PNG，声音用 MP3，视频用 MP4。")
        folder = self.library()
        saved = []
        try:
            for name, stream in uploads:
                file_id = new_id("f")
                suffix = Path(name).suffix.lower()
                stored = f"{file_id}_{safe_name(Path(name).stem, '文件')}{suffix}"
                path = folder / "media" / stored
                saved.append({"id": file_id, "file": f"media/{stored}", "original_name": name,
                              "kind": FILE_KINDS[suffix], "size": 0, "sha256": ""})
                saved[-1]["size"], saved[-1]["sha256"] = write_and_sync(path, read_chunks(stream))
                if saved[-1]["size"] == 0:
                    raise UserError(f"“{name}”是空文件。")
            return saved
        except BaseException:
            self.discard(saved)
            raise

    def discard(self, files):
        """清掉刚写进去、但整条记忆没存成的文件（用户手里还有原件）。"""
        for item in files:
            (self.root / self.library_name / item["file"]).unlink(missing_ok=True)

    def make_place(self, folder, wanted):
        """检查并整理一个新位置。wanted 来自网页。"""
        if not isinstance(wanted, dict):
            raise UserError("没有选好位置。")
        dwelling = self.read(folder, "dwelling.json")
        version = dwelling["current_version"]
        if wanted.get("model_version") != version:
            raise UserError("模型已经换了版本，请刷新网页后重新选位置。", 409)
        place = {
            "id": new_id("p"),
            "kind": wanted.get("kind"),
            "label": short_text(wanted.get("label", ""), 100, "位置名称"),
            "position": point(wanted.get("position")),
            "model_version": version,
            "created_at": now(),
        }
        if wanted.get("view"):
            place["view"] = self.check_view(wanted["view"])  # 添加时人站在哪、看哪边，方便走回来
        if place["kind"] == "object":
            objects = glb_info.inspect(self.model_path(folder, dwelling, version))["objects"]
            found = [o for o in objects if o["node_index"] == wanted.get("node_index")]
            if not found:
                raise UserError("模型里找不到选中的物体，请重新选。")
            # 把当时物体的样子也记下来，以后换模型时用来寻找它
            place["object"] = found[0]
            place["label"] = place["label"] or found[0]["name"] or "没有名字的物体"
        elif place["kind"] == "point":
            place["radius"] = number(wanted.get("radius", 0), 0, 1000, "区域大小")
            place["label"] = place["label"] or ("一片区域" if place["radius"] else "一个点")
        else:
            raise UserError("位置类型不对。")
        return place

    @staticmethod
    def check_content(data):
        return short_text(data.get("title", ""), 200, "标题"), short_text(data.get("text", ""), 200_000, "文字")

    def list_memories(self):
        """记忆海里的全部记忆，以及每条放在哪里。"""
        with self.lock:
            scanned = self.scan()
            memories = self.read(self.library(), "memories.json")["memories"]
            settings = self.keep_settings()
        uses = self.uses(scanned)
        held = "settings" if not settings else "clock" if self.clock_is_behind(settings) else None
        return {"memories": [{**self.public(m), "uses": uses.get(m["id"], []), "clears_at": self.clears_at(m, settings)} for m in memories],
                "keep": {"days": settings["keep_days"] if settings else None, "dwelling_days": settings["keep_dwelling_days"] if settings else None, "choices": KEEP_DAYS, "held": held},
                "broken": [name for name, *_, error in scanned if error]}

    def new_memory(self, data, uploads):
        """只存进记忆海，还没有位置。"""
        title, text = self.check_content(data)
        if not (title or text or uploads):
            raise UserError("还没有写内容，也没有选文件。")
        files = self.save_files(uploads)
        try:
            with self.lock:
                library = self.library()
                store = self.read(library, "memories.json")
                time = now()
                memory = {"id": new_id("m"), "title": title, "text": text, "files": files, "removed_files": [],
                          "created_at": time, "updated_at": time, "deleted_at": None}
                store["memories"].append(memory)
                self.write(library, "memories.json", store)
                return self.public(memory)
        except BaseException:
            self.discard(files)
            raise

    def forget_new(self, memory):
        """刚存进记忆海、但没能放到位置上：整条撤回，用户再按一次保存时不会变成两条。"""
        library = self.library()
        store = self.read(library, "memories.json")
        store["memories"] = [m for m in store["memories"] if m["id"] != memory["id"]]
        self.write(library, "memories.json", store)
        self.discard(memory["files"])

    def add_memory(self, dwelling_id, data, uploads):
        """把一条记忆放到源流里。

        data 里给 memory_id（记忆海里已有的），或给标题、文字、文件（新写一条）；
        位置给 place_id（已有位置），或 place（新位置）。
        """
        folder = self.folder(dwelling_id)
        recall = own_recall(data)
        with self.lock:
            store = self.read(folder, "places.json")
            if data.get("place_id"):
                place = find(store["places"], data["place_id"], "这个位置")
            else:
                place = self.make_place(folder, data.get("place"))
                store["places"].append(place)
            if data.get("memory_id"):
                memory, fresh = find(self.read(self.library(), "memories.json")["memories"], data["memory_id"], "这条记忆"), False
                if memory["deleted_at"]:
                    raise UserError("这条记忆已经删除。请先在记忆海里找回它。", 409)
            else:
                memory, fresh = self.new_memory(data, uploads), True
            item = next((i for i in store["placed"] if i["memory_id"] == memory["id"] and i["place_id"] == place["id"]), None)
            if item and not item["removed_at"]:
                raise UserError("这条记忆已经放在这里了。", 409)
            if item:  # 以前从这里拿掉过，放回来
                item.update(removed_at=None, recall=recall)
            else:
                item = {"id": new_id("r"), "memory_id": memory["id"], "place_id": place["id"], "recall": recall,
                        "created_at": now(), "removed_at": None}
                store["placed"].append(item)
            try:
                self.write(folder, "places.json", store)
            except BaseException:
                if fresh:
                    self.forget_new(memory)
                raise
            return {"place": self.shown(place, self.read(folder, "dwelling.json")), "memory": self.joined(memory, item, self.uses(self.scan()), dwelling_id)}

    def change_memory(self, memory_id, expected, change):
        """找到一条记忆，用 change 函数改它的内容，再保存。放了它的源流会一起变。

        expected 是网页打开这条记忆时的 updated_at。对不上说明在别的
        窗口里改过了，这时不保存，以免盖掉那边的改动。
        """
        with self.lock:
            library = self.library()
            store = self.read(library, "memories.json")
            memory = find(store["memories"], memory_id, "这条记忆")
            if memory["updated_at"] != expected:
                raise UserError("这条记忆在别的窗口里改过了，这次没有保存。请刷新后再改。", 409)
            before = json.dumps(memory)
            change(memory)
            if json.dumps(memory) != before:
                memory["updated_at"] = now()
                old = json.loads(before)
                if any(memory[k] != old[k] for k in ("title", "text", "files")):
                    store.setdefault("trash", []).extend(self.remember(memory, old))
                self.write(library, "memories.json", store)
                if store.get("trash"):
                    self.erase_files(library, store)
            return self.public(memory)

    def remember(self, memory, old):
        """把改动前的内容放进这条记忆的历史，只留最近几版。返回可以删掉的文件名。

        files 里没有、但历史里还用着的文件，记在 removed_files 里，所以不会被当成没用的。
        """
        history = memory.get("history", []) + [{"id": new_id("v"), "at": memory["updated_at"], **{k: old[k] for k in ("title", "text", "files")}}]
        memory["history"] = history[-KEEP_HISTORY:]
        current = {f["id"] for f in memory["files"]}
        kept = current | {f["id"] for v in memory["history"] for f in v["files"]}
        dropped = {f["id"]: f for v in history[:-KEEP_HISTORY] for f in v["files"] if f["id"] not in kept}
        every = {f["id"]: f for f in old["removed_files"] + old["files"]}
        memory["removed_files"] = [f for i, f in every.items() if i not in current and i not in dropped]
        return [Path(f["file"]).name for f in dropped.values()]

    def history(self, memory_id):
        """一条记忆最近几次改动前的样子，最近的在前。at 是改动的时间。"""
        with self.lock:
            memory = find(self.read(self.library(), "memories.json")["memories"], memory_id, "这条记忆")
        return memory.get("history", [])[::-1]

    def restore_version(self, memory_id, version_id, expected):
        """恢复到历史里的一版。现在的内容会进历史，所以也能再换回来。"""
        def change(memory):
            version = find(memory.get("history", []), version_id, "这一版")
            memory["history"] = [v for v in memory["history"] if v is not version]
            memory.update({k: version[k] for k in ("title", "text", "files")})

        return self.change_memory(memory_id, expected, change)

    def edit_memory(self, memory_id, data, uploads, first=lambda: None):
        """改内容。first 会在检查都通过之后、写记忆海之前执行。"""
        title, text = self.check_content(data)
        keep = data.get("keep_files")
        if not isinstance(keep, list):
            raise UserError("文件列表不对。")
        files = self.save_files(uploads)

        def change(memory):
            kept = [f for f in memory["files"] if f["id"] in keep]
            if not (title or text or kept or files):
                raise UserError("内容全空了。如果不要这条记忆，请用“删除”。")
            first()
            memory.update(title=title, text=text, files=kept + files)

        try:
            return self.change_memory(memory_id, data.get("updated_at"), change)
        except BaseException:
            self.discard(files)
            raise

    def edit_placed(self, dwelling_id, placed_id, data, uploads):
        """在源流里改一条记忆：内容写进记忆海，出现方式只记在这个源流。"""
        folder = self.folder(dwelling_id)
        recall = own_recall(data)
        with self.lock:
            store = self.read(folder, "places.json")
            item = find(store["placed"], placed_id, "这条记忆")

            def save_recall():
                if "recall" in data and item["recall"] != recall:
                    item["recall"] = recall
                    self.write(folder, "places.json", store)

            memory = self.edit_memory(item["memory_id"], data, uploads, save_recall)
            return self.joined(memory, item, self.uses(self.scan()), dwelling_id)

    def edit_place(self, dwelling_id, place_id, data):
        """一个光球（位置）的设置，只影响这个源流。

        recall：给了，球里所有记忆都按它出现；None 表示不统一，各条用自己的。
                各条自己的设置一直留着，关掉统一就恢复。
        order： 球里记忆的先后，是 placed 编号的列表。没提到的（比如别的窗口刚加的）留在原处。
        """
        folder = self.folder(dwelling_id)
        recall = own_recall(data)
        order = data.get("order")
        if not isinstance(order, list) or not all(isinstance(i, str) for i in order) or len(set(order)) != len(order):
            raise UserError("顺序不对。")
        with self.lock:
            store = self.read(folder, "places.json")
            place = find(store["places"], place_id, "这个位置")
            items = {i["id"]: i for i in store["placed"] if i["place_id"] == place_id}
            if not set(order) <= set(items):
                raise UserError("这个光球里的记忆刚刚有变化，请刷新后再排。", 409)
            place["recall"] = recall
            # placed 里的先后就是显示的先后：把这几条按新顺序放回它们原来占的格子
            wanted = iter(order)
            store["placed"] = [items[next(wanted)] if i["id"] in order else i for i in store["placed"]]
            self.write(folder, "places.json", store)
            return self.shown(place, self.read(folder, "dwelling.json"))

    def set_removed(self, dwelling_id, placed_id, removed):
        """从这个位置拿掉（或放回）。记忆本身一直在记忆海里。"""
        folder = self.folder(dwelling_id)
        with self.lock:
            store = self.read(folder, "places.json")
            item = find(store["placed"], placed_id, "这条记忆")
            memory = find(self.read(self.library(), "memories.json")["memories"], item["memory_id"], "这条记忆")
            item["removed_at"] = now() if removed else None
            self.write(folder, "places.json", store)
            return self.joined(memory, item, self.uses(self.scan()), dwelling_id)

    def set_deleted(self, memory_id, expected, deleted):
        """从记忆海删除（或找回）。位置都还记着，找回后会回到原来的地方。"""
        return self.change_memory(
            memory_id, expected,
            lambda memory: (self.mark_deleted(memory, deleted), memory.update(deleted_with=None)),
        )

    # ---------- 到期清空 ----------

    def mark_deleted(self, item, deleted):
        """给记忆或源流打上（或去掉）删除标记。clear_from 是从什么时候开始算保留期限。"""
        settings = self.keep_settings()
        item["deleted_at"] = now() if deleted else None
        for name in ("clear_from", "due_seen"):
            item.pop(name, None)
        # 电脑时间明显不对时先不记，等时间正常了由 clear_expired 从那时算起
        if deleted and settings and not self.clock_is_behind(settings):
            item["clear_from"] = item["deleted_at"]

    def keep_settings(self):
        """保留多久的设置。文件坏了就返回 None，这时什么都不清空。"""
        library = self.library()
        if not (library / "settings.json").exists():
            return {"format": 1, "keep_days": DEFAULT_KEEP, "keep_dwelling_days": DEFAULT_KEEP, "last_seen": None}
        try:
            settings = self.read(library, "settings.json")
        except UserError:
            return None
        settings.setdefault("keep_dwelling_days", DEFAULT_KEEP)
        return settings if settings.get("keep_days") in KEEP_DAYS and settings["keep_dwelling_days"] in KEEP_DAYS else None

    @staticmethod
    def clock_is_behind(settings):
        """现在比上次运行时还早一天以上：电脑时间不对，或者上次不对。分不清，就先不清空。"""
        last = moment(settings.get("last_seen"))
        return last is not None and moment(now()) < last - DAY

    def clears_at(self, item, settings, which="keep_days"):
        """删除的记忆或源流什么时候清空。没有删除，或暂时不清空，就是 None。"""
        if not item.get("deleted_at") or not settings or self.clock_is_behind(settings):
            return None
        seen = moment(item.get("due_seen"))
        start = moment(item.get("clear_from")) or moment(now())
        return (seen + DAY if seen else start + settings[which] * DAY).isoformat(timespec="seconds")

    def clear_expired(self):
        """清空到期的记忆和源流。程序启动时和之后每小时运行一次。返回一共清空了几个。

        只看有删除标记的，拿不准就多留：
        - 没有开始时间的（这个功能出现以前删的，或从旧备份搬进来的），从现在算起。
        - 电脑时间倒退了，什么都不做。一下子跳过一年多，全部重新算起。
        - 隔了两天以上才打开，到期的再多留一天，用户来得及看到和找回。
        """
        with self.lock:
            library, settings = self.library(), self.keep_settings()
            if not settings or self.clock_is_behind(settings):
                return 0
            store = self.read(library, "memories.json")
            text, last = now(), moment(settings.get("last_seen"))
            gap = moment(text) - last if last else None
            before = json.dumps(store)
            due = [m["id"] for m in store["memories"] if self.is_due(m, settings["keep_days"], text, gap)]
            if due:
                self.erase(library, store, due)
            elif json.dumps(store) != before:
                self.write(library, "memories.json", store)
            self.erase_files(library, store)  # 上次没删成的文件（比如正被别的程序打开），再试一次
            cleared = len(due) + self.clear_dwellings(settings, text, gap)
            settings["last_seen"] = text
            self.write(library, "settings.json", settings, backup=False)
            return cleared

    @staticmethod
    def is_due(item, days, text, gap):
        """一条记忆或一个源流该不该现在清空。没删除的永远不该。需要时更新它的 clear_from 和 due_seen。

        gap 是离上次运行多久，None 表示不知道。
        """
        if not item.get("deleted_at"):
            return False
        time, start, seen = moment(text), moment(item.get("clear_from")), moment(item.get("due_seen"))
        if start is None or (gap and gap > 366 * DAY):
            item["clear_from"] = text
            item.pop("due_seen", None)
        elif time < start + days * DAY:
            item.pop("due_seen", None)
        elif seen:
            return time >= seen + DAY
        elif gap is not None and gap <= 2 * DAY:
            return True
        else:
            item["due_seen"] = text
        return False

    def clear_dwellings(self, settings, text, gap):
        """清空到期的源流：模型、位置和整个文件夹。记忆都在记忆海里，不受影响。返回清空了几个。"""
        for rest in self.root.glob(".cleared_*"):  # 上次没删完的
            shutil.rmtree(rest, ignore_errors=True)
        count = 0
        for dwelling_id, dwelling, _, error in self.scan():
            if error or not dwelling.get("deleted_at"):
                continue
            folder, before = self.root / dwelling_id, json.dumps(dwelling)
            if self.is_due(dwelling, settings["keep_dwelling_days"], text, gap):
                count += self.erase_dwelling(folder)
            elif json.dumps(dwelling) != before:
                self.write(folder, "dwelling.json", dwelling)
        return count

    def erase_dwelling(self, folder):
        """真正删掉一个源流的文件夹。里面有不认识的、或还有用的文件，就整个留着。"""
        try:
            if self.strange_files(folder):
                return False
            # 先整个改名，再慢慢删：要么完整地在，要么完全不在，不会剩半个源流
            rest = self.root / f".cleared_{uuid.uuid4().hex}"
            folder.rename(rest)
        except (UserError, OSError, KeyError, TypeError):
            return False  # 比如文件夹正被打开着，下次再试
        shutil.rmtree(rest, ignore_errors=True)
        return True

    def strange_files(self, folder):
        """源流文件夹里，不是程序自己放的、或别处还要用的文件。有的话就不能自动删这个文件夹。"""
        dwelling = self.read(folder, "dwelling.json")
        before = folder / BEFORE_MOVE
        known = {folder / "dwelling.json", folder / "places.json"} | {folder / "models" / Path(f).name for f in [v["file"] for v in dwelling["versions"]] + dwelling.get("old_models", [])}
        if (before / "memories.json").exists():
            known |= {before / "memories.json"} | {before / "media" / n for n in self.file_names(self.read(before, "memories.json")["memories"])}
        library = self.library()
        # 记忆还在、而记忆海里那一份偏偏不见了：旧文件夹里的就是唯一一份
        needed = {n for n in self.file_names(self.read(library, "memories.json")["memories"]) if not (library / "media" / n).is_file()}
        strange = []
        for path in folder.rglob("*"):
            if path.is_dir() and not path.is_symlink():
                continue
            ours = path in known or (path.parent == folder / "backup" and re.fullmatch(
                r"(dwelling|palace|places|memories)_[\d_]+\.json|v\d+(_.*)?\.glb", path.name)) or (
                path.parent == folder / "models" and re.fullmatch(r"\.new_[0-9a-f]{32}\.tmp|v\d+\.glb", path.name))
            if not ours or path.name in needed:
                strange.append(str(path.relative_to(folder)))
        return strange

    def set_keep(self, days, dwelling_days, agreed, agreed_dwellings=()):
        """改删除的记忆和源流各保留多久。dwelling_days 是 None 就不改源流的。如果有记忆或源流会因此马上清空，而用户还没同意，
        就什么都不改，把它们的编号还给网页去问用户。"""
        if any(isinstance(d, bool) or d not in KEEP_DAYS for d in (days, days if dwelling_days is None else dwelling_days)):
            raise UserError("保留的时间不对。")
        with self.lock:
            library = self.library()
            settings = self.keep_settings() or {"format": 1, "keep_dwelling_days": DEFAULT_KEEP, "last_seen": None}
            if dwelling_days is None:
                dwelling_days = settings["keep_dwelling_days"]
            store = self.read(library, "memories.json")
            dwellings = {i: d for i, d, _, error in self.scan() if not error and d.get("deleted_at")}
            text, behind = now(), self.clock_is_behind(settings)

            def expired(item, days):
                start = moment(item.get("clear_from"))
                if behind or start is None:  # 用户确认现在的时间是对的，全部从现在算起
                    item["clear_from"] = text
                    item.pop("due_seen", None)
                    return False
                return moment(text) >= start + days * DAY

            due = [m["id"] for m in store["memories"] if m["deleted_at"] and expired(m, days)]
            due_dwellings = [i for i, d in dwellings.items() if expired(d, dwelling_days) and not self.strange_files(self.root / i)]
            if not set(due) <= set(agreed) or not set(due_dwellings) <= set(agreed_dwellings):
                return {"needs": due, "dwellings": due_dwellings}
            if behind:
                self.write(library, "memories.json", store)
                for dwelling_id, dwelling in dwellings.items():
                    self.write(self.root / dwelling_id, "dwelling.json", dwelling)
            settings.update(keep_days=days, keep_dwelling_days=dwelling_days, last_seen=text)
            self.write(library, "settings.json", settings, backup=False)
            if due:
                self.erase(library, store, due)
            for dwelling_id in due_dwellings:
                self.erase_dwelling(self.root / dwelling_id)
            return {"needs": [], "dwellings": []}

    def erase(self, library, store, ids):
        """真正清空。先改 memories.json，再删文件；中途断电，下次会接着删文件。

        在 cleared 里留下编号，这样源流里的位置不会被当成“记忆丢了”。
        """
        gone = [m for m in store["memories"] if m["id"] in ids and m["deleted_at"]]
        store["memories"] = [m for m in store["memories"] if m not in gone]
        store.setdefault("cleared", []).extend(
            {"id": m["id"], "old_id": m.get("old_id"), "deleted_with": m.get("deleted_with"), "cleared_at": now(), "old": True,
             "files": [Path(f["file"]).name for f in m["files"] + m["removed_files"]]} for m in gone)
        self.write(library, "memories.json", store)
        self.erase_files(library, store)

    def erase_files(self, library, store):
        """删掉已清空的记忆的文件，和旧记录里属于它的内容；还有移出历史的旧文件。还有别的记忆在用的，绝不删。

        旧记录先清，这样万一没清完，下次还知道要接着清哪些。
        """
        waiting = [c for c in store.get("cleared", []) if c["files"] or c.get("old")]
        if not waiting and not store.get("trash"):
            return
        old = [c for c in waiting if c.get("old")]
        if old:
            self.erase_old_records(library, store, old)
        used = self.file_names(store["memories"])

        def delete(names):
            """返回没删成的，比如正被别的程序打开，下次再试。"""
            left = []
            for name in names:
                if name in used:
                    continue
                try:
                    (library / "media" / Path(name).name).unlink(missing_ok=True)
                except OSError:
                    left.append(name)
            return left

        for item in waiting:
            item["files"] = delete(item["files"])
        store["trash"] = delete(store.get("trash", []))  # 移出历史的旧文件
        self.write(library, "memories.json", store, backup=False)

    def erase_old_records(self, library, store, cleared):
        """从自动旧记录（backup）和“搬进记忆库之前”里，去掉已清空的记忆的文字和文件。

        只去掉属于它的那几项，别的记忆的旧记录原样留着。有读不出来的就跳过，下次再试。
        """
        alive = {m["id"] for m in store["memories"]}
        ids = {c["id"] for c in cleared} - alive
        # 还有记忆在用、而记忆海里那一份偏偏不见了的，旧文件夹里的就是唯一一份，不能删
        used = {name for name in self.file_names(store["memories"]) if not (library / "media" / name).is_file()}
        done = True
        for path in (library / "backup").glob("memories_*.json"):
            done &= self.strip_record(path, lambda m: m["id"] in ids) is not None
        renamed = {m["id"]: m["old_id"] for m in store["memories"] + cleared if m.get("old_id")}
        for folder in self.dwelling_folders():
            before = folder / BEFORE_MOVE
            records = [*(folder / "backup").glob("memories_*.json"), before / "memories.json"]
            records = [p for p in records if p.exists()]
            if not records:
                continue
            try:
                placed = {i["memory_id"] for i in self.read(folder, "places.json")["placed"]}
            except (UserError, KeyError, TypeError):
                done = False
                continue
            # 搬家时编号撞了、换过编号的：旧记录里还是原来的编号，要对得上才删
            now_id = {renamed[i]: i for i in placed if i in renamed}
            gone = lambda m: (current := now_id.get(m["id"], m["id"])) in ids and current in placed
            names = set()
            for path in records:
                found = self.strip_record(path, gone)
                done &= found is not None
                names |= found or set()
            if (before / "memories.json").exists():
                try:
                    names -= self.file_names(self.read(before, "memories.json")["memories"])
                except (UserError, KeyError, TypeError):
                    names, done = set(), False
            for name in names - used:
                try:
                    (before / "media" / Path(name).name).unlink(missing_ok=True)
                except OSError:
                    # 记录已经改了，文件没删成：把名字留在记忆海，下次接着删
                    next(c for c in cleared if c["id"] in ids).setdefault("old_files", []).append(f"{folder.name}/{name}")
                    done = False
        for item in cleared:
            left = []
            for entry in item.pop("old_files", []):
                dwelling, name = entry.split("/", 1)
                try:
                    if name not in used:
                        (self.root / Path(dwelling).name / BEFORE_MOVE / "media" / Path(name).name).unlink(missing_ok=True)
                except OSError:
                    left.append(entry)
            if left:
                item["old_files"] = left
            item["old"] = not done

    @staticmethod
    def file_names(memories):
        return {Path(f["file"]).name for m in memories for f in m["files"] + m["removed_files"]}

    def strip_record(self, path, gone):
        """从一份旧记录里去掉几条记忆，返回它们的文件名。读不出来或写不进去就返回 None，原样留着。"""
        try:
            data = self.read(path.parent, path.name)
            strip = [m for m in data["memories"] if gone(m)]
            names = self.file_names(strip)
            if strip:
                data["memories"] = [m for m in data["memories"] if not gone(m)]
                self.write(path.parent, path.name, data, backup=False)
            return names
        except (UserError, OSError, KeyError, TypeError):
            return None

    def media_path(self, file_id):
        library = self.library()
        for memory in self.read(library, "memories.json")["memories"]:
            for item in memory["files"] + memory["removed_files"]:
                if item["id"] == file_id:
                    path = library / "media" / Path(item["file"]).name
                    if path.is_file():
                        return path, item
        raise UserError("找不到这个文件。", 404)
