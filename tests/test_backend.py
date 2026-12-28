"""后端自动测试。运行：.venv\\Scripts\\python -m pytest tests"""

import io
import json
import threading

import pytest
from fastapi.testclient import TestClient

from backend import storage as storage_module
from backend.glb_info import GlbError, inspect
from backend.main import create_app, open_folder
from tests.make_classroom import GlbWriter, box, make_classroom

BASE = "http://127.0.0.1:8777"


@pytest.fixture(scope="session")
def classroom(tmp_path_factory):
    return make_classroom(tmp_path_factory.mktemp("model") / "教室.glb")


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / "dwellings"


@pytest.fixture
def client(data_dir):
    return TestClient(create_app(data_dir), base_url=BASE)


@pytest.fixture
def dwelling(client, classroom):
    with open(classroom, "rb") as f:
        reply = client.post("/api/dwellings", data={"name": "我的教室"}, files={"model": ("教室.glb", f)})
    assert reply.status_code == 200, reply.text
    return "/api/dwellings/" + reply.json()["id"]


def desks(client, dwelling):
    return [o for o in client.get(dwelling).json()["objects"] if o["name"] == "课桌"]


def add(client, dwelling, data, files=()):
    return client.post(dwelling + "/memories", data={"data": json.dumps(data)}, files=[("files", f) for f in files])


def library(data_dir):
    return data_dir / "记忆海"


def post(client, url, data, method="post"):
    return getattr(client, method)(url, data={"data": json.dumps(data)})


def point_place(**more):
    return {"kind": "point", "position": [1, 1, 1], "radius": 0, "model_version": "v001", **more}


# ---------- 读模型 ----------

def test_classroom_objects(classroom):
    info = inspect(classroom)
    assert info["summary"]["object_count"] == 31
    assert info["summary"]["with_id"] == 16
    assert info["summary"]["size"] == pytest.approx([9.4, 3.1, 7.4], abs=0.01)
    found = [o for o in info["objects"] if o["name"] == "课桌"]
    assert len(found) == 12
    assert len({o["node_index"] for o in found}) == 12  # 名字一样，索引不一样
    # 父物体“家具”挪了 0.5 米，这也要算进去
    middle = (found[0]["box_min"][0] + found[0]["box_max"][0]) / 2
    assert middle == pytest.approx(-1.5)
    assert found[0]["path"] == ["教室", "家具", "课桌"]


def test_bad_models(tmp_path, classroom):
    cut = tmp_path / "cut.glb"
    cut.write_bytes(classroom.read_bytes()[:-100])
    with pytest.raises(GlbError, match="不完整"):
        inspect(cut)
    fake = tmp_path / "fake.glb"
    fake.write_bytes(b"hello" * 20)
    with pytest.raises(GlbError, match="不是 GLB"):
        inspect(fake)


def test_model_without_ids(tmp_path, client):
    w = GlbWriter()
    mesh = w.mesh("m", (box((1, 1, 1)), w.material("a", (1, 1, 1))))
    w.node("一整块", mesh)
    path = w.save(tmp_path / "one.glb")
    reply = client.post("/api/dwellings", data={"name": "整块"}, files={"model": ("one.glb", path.read_bytes())})
    assert any("连成一块" in text for text in reply.json()["summary"]["warnings"])


def test_failed_upload_leaves_nothing(client, data_dir):
    reply = client.post("/api/dwellings", data={"name": "坏的"}, files={"model": ("x.glb", b"not a model at all.....")})
    assert reply.status_code == 400
    assert list(data_dir.iterdir()) == []
    reply = client.post("/api/dwellings", data={"name": "x"}, files={"model": ("x.blend", b"x")})
    assert "Blender" in reply.json()["error"]


def test_same_name_makes_two_folders(client, classroom, data_dir):
    for _ in range(2):
        client.post("/api/dwellings", data={"name": "学校"}, files={"model": ("a.glb", classroom.read_bytes())})
    assert sorted(p.name for p in data_dir.iterdir()) == ["学校", "学校_2"]
    # “记忆海”这个文件夹名留给记忆海
    made = client.post("/api/dwellings", data={"name": "记忆海"}, files={"model": ("a.glb", classroom.read_bytes())}).json()
    assert made["id"] == "记忆海_2" and len(client.get("/api/dwellings").json()) == 3


def test_model_file_unchanged(client, dwelling, classroom):
    assert client.get(dwelling + "/models/v001").content == classroom.read_bytes()


# ---------- 记忆 ----------

def test_four_kinds_survive_restart(client, dwelling, data_dir):
    desk = desks(client, dwelling)[4]
    contents = {"照片.png": b"\x89PNG-image", "声音.mp3": b"ID3-audio", "录像.mp4": b"mp4-video", "日记.txt": "你好".encode()}
    reply = add(client, dwelling, {
        "title": "同桌", "text": "第二排\n$x^2$",
        "place": {"kind": "object", "node_index": desk["node_index"], "position": [0, 1, 0], "model_version": "v001"},
    }, contents.items())
    assert reply.status_code == 200, reply.text
    place = reply.json()["place"]
    assert place["object"]["palace_id"] == "desk-05"
    assert place["label"] == "课桌"

    # 换一个全新的程序实例，相当于关掉再打开
    again = TestClient(create_app(data_dir), base_url=BASE)
    opened = again.get(dwelling).json()
    assert opened["memories"] == [reply.json()["memory"]]
    assert opened["places"] == [place]
    for item in opened["memories"][0]["files"]:
        got = again.get(f"/api/media/{item['id']}")
        assert got.content == contents[item["original_name"]]
    # 不用程序，直接看文件夹也找得到
    text = (library(data_dir) / "memories.json").read_text(encoding="utf-8")
    assert "同桌" in text
    assert len(list((library(data_dir) / "media").iterdir())) == 4


def test_many_memories_in_one_place(client, dwelling):
    first = add(client, dwelling, {"text": "一", "place": point_place(radius=2)}).json()
    second = add(client, dwelling, {"text": "二", "place_id": first["place"]["id"]}).json()
    assert second["place"]["id"] == first["place"]["id"]
    opened = client.get(dwelling).json()
    assert len(opened["places"]) == 1 and len(opened["memories"]) == 2
    assert opened["places"][0]["radius"] == 2


def test_edit_keeps_removed_files(client, dwelling):
    memory = add(client, dwelling, {"text": "a", "place": point_place()}, [("a.png", b"1"), ("b.png", b"2")]).json()["memory"]
    url = f"{dwelling}/placed/{memory['placed_id']}"
    change = {"title": "新", "text": "b", "keep_files": [memory["files"][1]["id"]], "updated_at": memory["updated_at"]}
    reply = client.put(url, data={"data": json.dumps(change)}, files=[("files", ("c.png", b"3"))])
    assert [f["original_name"] for f in reply.json()["files"]] == ["b.png", "c.png"]
    assert client.get(f"/api/media/{memory['files'][0]['id']}").content == b"1"
    # 用旧的 updated_at 再改一次：相当于另一个窗口，不能盖掉
    assert client.put(url, data={"data": json.dumps(change)}).status_code == 409


def test_delete_and_restore(client, dwelling):
    memory = add(client, dwelling, {"text": "a", "place": point_place()}).json()["memory"]
    url = f"/api/memories/{memory['id']}/deleted"
    gone = client.post(url, data={"data": json.dumps({"deleted": True, "updated_at": memory["updated_at"]})}).json()
    assert gone["deleted_at"]
    back = client.post(url, data={"data": json.dumps({"deleted": False, "updated_at": gone["updated_at"]})}).json()
    assert back["deleted_at"] is None and back["text"] == "a"


@pytest.mark.parametrize("data, files", [
    ({"text": "", "place": {}}, []),
    ({"text": "a", "place": {"kind": "object", "node_index": 9999, "position": [0, 0, 0], "model_version": "v001"}}, []),
    ({"text": "a", "place": {"kind": "point", "position": [0, 0], "model_version": "v001"}}, []),
    ({"text": "a", "place": {"kind": "point", "position": [0, 0, 0], "model_version": "v999"}}, []),
    ({"text": "a", "place": point_place()}, [("bad.exe", b"x")]),
    ({"text": "a", "place": point_place()}, [("ok.png", b"x"), ("empty.png", b"")]),
])
def test_bad_memory_changes_nothing(client, dwelling, data_dir, data, files):
    client.get("/api/memories")
    paths = [data_dir / "我的教室" / "places.json", library(data_dir) / "memories.json"]
    before = [p.read_bytes() for p in paths]
    assert add(client, dwelling, data, files).status_code in (400, 409)
    assert [p.read_bytes() for p in paths] == before
    assert list((library(data_dir) / "media").iterdir()) == []


def test_many_saves_at_once(client, dwelling):
    errors = []

    def save(n):
        if add(client, dwelling, {"text": str(n), "place": point_place()}).status_code != 200:
            errors.append(n)

    threads = [threading.Thread(target=save, args=(n,)) for n in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert {m["text"] for m in client.get(dwelling).json()["memories"]} == {str(n) for n in range(20)}


def test_power_cut_keeps_old_file(client, dwelling, data_dir, monkeypatch):
    add(client, dwelling, {"text": "旧的", "place": point_place()})
    path = library(data_dir) / "memories.json"
    before = path.read_bytes()

    def broken(*_):
        raise OSError("硬盘满了")

    monkeypatch.setattr(storage_module.os, "replace", broken)
    reply = add(client, dwelling, {"text": "新的", "place": point_place()}, [("a.png", b"1")])
    assert reply.status_code == 500 and "没有保存成功" in reply.json()["error"]
    assert path.read_bytes() == before


def test_second_file_fails_then_try_again(client, dwelling, data_dir, monkeypatch):
    """内容存好了、位置没存上：整条撤回，再按一次保存不会变成两条。"""
    real = storage_module.os.replace

    def broken(source, target):
        if str(target).endswith("places.json"):
            raise OSError("硬盘满了")
        real(source, target)

    monkeypatch.setattr(storage_module.os, "replace", broken)
    assert add(client, dwelling, {"text": "一", "place": point_place()}, [("a.png", b"1")]).status_code == 500
    assert client.get("/api/memories").json()["memories"] == [] and list((library(data_dir) / "media").iterdir()) == []
    monkeypatch.setattr(storage_module.os, "replace", real)
    assert add(client, dwelling, {"text": "一", "place": point_place()}, [("a.png", b"1")]).status_code == 200
    assert len(client.get("/api/memories").json()["memories"]) == 1


@pytest.mark.parametrize("which", ["places", "library", "library_gone"])
def test_damaged_json_is_not_overwritten(client, dwelling, data_dir, which):
    add(client, dwelling, {"text": "a", "place": point_place()})
    path = data_dir / "我的教室" / "places.json" if which == "places" else library(data_dir) / "memories.json"
    if which == "library_gone":
        path.unlink()
    else:
        path.write_text("{坏了", encoding="utf-8")
    assert add(client, dwelling, {"text": "a", "place": point_place()}).status_code == 500
    if which == "library_gone":
        assert not path.exists()  # 绝不会悄悄换成一个空的
        assert client.get("/api/memories").status_code == 500
    else:
        assert path.read_text(encoding="utf-8") == "{坏了"
    if which == "places":
        assert client.get("/api/dwellings").json()[0]["error"]
        assert client.get("/api/memories").json()["broken"] == ["我的教室"]


def test_start_position(client, dwelling):
    start = {"position": [1, 1.6, 2], "yaw": 0.5, "pitch": 0}
    assert client.put(dwelling + "/start", data={"data": json.dumps(start)}).status_code == 200
    assert client.get(dwelling).json()["dwelling"]["start"] == start


# ---------- 安全 ----------

def test_other_websites_are_refused(client, dwelling):
    assert client.get("/api/dwellings", headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/dwellings", headers={"Host": "evil.example"}).status_code == 403
    assert client.get("/api/dwellings", headers={"Origin": BASE}).status_code == 200


def test_cannot_leave_dwelling_folder(client, dwelling):
    for bad in ("..", "%2e%2e", "..%5c..", ".new_x"):
        assert client.get(f"/api/dwellings/{bad}").status_code in (404, 405)


def test_page_is_not_cached(data_dir, tmp_path):
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "index.html").write_text("hi")
    page = TestClient(create_app(data_dir, tmp_path / "web"), base_url=BASE).get("/")
    assert page.headers["cache-control"] == "no-cache"


# ---------- 出现方式 ----------

NEAR = {"mode": "near", "distance": 4, "gaze_seconds": 2, "glow": False, "autoplay": True}


def test_recall_settings(client, dwelling):
    assert client.get(dwelling).json()["dwelling"]["recall"]["mode"] == "click"
    assert client.get(dwelling).json()["dwelling"]["recall"]["autoplay"] is False
    assert client.put(dwelling + "/recall", data={"data": json.dumps(NEAR)}).json() == NEAR
    follow = add(client, dwelling, {"text": "a", "place": point_place()}).json()["memory"]
    own = add(client, dwelling, {"text": "b", "place": point_place(), "recall": {**NEAR, "mode": "hidden"}}).json()["memory"]
    opened = client.get(dwelling).json()
    assert opened["dwelling"]["recall"] == NEAR
    assert [m["recall"] for m in opened["memories"]] == [None, own["recall"]]
    # 修改时不提出现方式，就保持原样；提了 null，就改回跟随源流
    url = f"{dwelling}/placed/{own['placed_id']}"
    change = {"text": "c", "keep_files": [], "updated_at": own["updated_at"]}
    own2 = client.put(url, data={"data": json.dumps(change)}).json()
    assert own2["recall"]["mode"] == "hidden"
    own3 = client.put(url, data={"data": json.dumps({**change, "updated_at": own2["updated_at"], "recall": None})}).json()
    assert own3["recall"] is None and follow["recall"] is None


@pytest.mark.parametrize("bad", [{"mode": "x"}, {"distance": -1}, {"distance": "3"}, {"gaze_seconds": 99}, {"glow": 1}, {"autoplay": None}])
def test_bad_recall_refused(client, dwelling, bad):
    assert client.put(dwelling + "/recall", data={"data": json.dumps({**NEAR, **bad})}).status_code == 400


def test_folder_with_old_file_name_still_opens(client, dwelling, data_dir):
    """改名之前的源流（里面叫 palace.json）放进来，照样能打开，内容不变。"""
    memory = add(client, dwelling, {"text": "旧的", "place": point_place()}).json()["memory"]
    folder = data_dir / "我的教室"
    before = (folder / "dwelling.json").read_bytes()
    for look in (lambda: client.get("/api/dwellings").json()[0]["memory_count"] == 1,
                 lambda: client.get(dwelling).json()["memories"][0]["id"] == memory["id"]):
        (folder / "dwelling.json").rename(folder / "palace.json")
        assert look()
        assert (folder / "dwelling.json").read_bytes() == before and not (folder / "palace.json").exists()


# ---------- 首页：重命名、删除、打开文件夹 ----------

def test_rename_keeps_everything(client, dwelling, data_dir):
    add(client, dwelling, {"text": "一", "place": point_place()}, [("a.png", b"1")])
    before = (library(data_dir) / "memories.json").read_bytes()
    assert post(client, dwelling + "/name", {"name": " 小学/三楼 "}, "put").json() == {"name": "小学/三楼"}
    item = client.get("/api/dwellings").json()[0]
    assert (item["id"], item["name"], item["memory_count"]) == ("我的教室", "小学/三楼", 1)  # 文件夹没变，网址照样能用
    assert client.get(dwelling).json()["dwelling"]["name"] == "小学/三楼"
    assert (library(data_dir) / "memories.json").read_bytes() == before
    for bad in ("", "  ", None, "长" * 61):
        assert post(client, dwelling + "/name", {"name": bad}, "put").status_code == 400


def test_delete_and_get_back(client, dwelling, data_dir):
    memory = add(client, dwelling, {"text": "一", "place": point_place()}, [("a.png", b"1")]).json()["memory"]
    files = lambda: {p.relative_to(data_dir): p.read_bytes() for p in data_dir.rglob("*") if p.is_file() and p.name != "dwelling.json" and p.parent.name != "backup"}
    before, opened = files(), client.get(dwelling).json()
    assert post(client, dwelling + "/deleted", {"deleted": True}).status_code == 200
    assert client.get("/api/dwellings").json()[0]["deleted"] is True
    assert client.get(dwelling).status_code == 410
    assert files() == before  # 硬盘上什么都没少
    # 另一个窗口还开着时，正在写的记忆照样能存
    assert add(client, dwelling, {"text": "二", "place_id": memory["place_id"]}).status_code == 200
    assert post(client, dwelling + "/deleted", {"deleted": False}).status_code == 200
    again = client.get(dwelling).json()
    assert again["memories"][0] == opened["memories"][0] and len(again["memories"]) == 2
    assert post(client, dwelling + "/deleted", {"deleted": "yes"}).status_code == 400


def test_show_folder(client, dwelling, data_dir, monkeypatch):
    shown = []
    monkeypatch.setattr("backend.main.open_folder", shown.append)
    assert client.post(dwelling + "/folder").status_code == 200
    assert shown == [(data_dir / "我的教室").resolve()]
    assert client.post("/api/dwellings/..%5C..%5Cx/folder").status_code == 404 and len(shown) == 1
    assert client.post(dwelling + "/folder", headers={"Origin": "https://evil.example"}).status_code == 403 and len(shown) == 1


# ---------- 总的记忆海 ----------

def upload(client, data, files=()):
    return client.post("/api/memories", data={"data": json.dumps(data)}, files=[("files", f) for f in files])


def entry(client, memory_id):
    return next(m for m in client.get("/api/memories").json()["memories"] if m["id"] == memory_id)


@pytest.fixture
def second(client, classroom):
    reply = client.post("/api/dwellings", data={"name": "第二个"}, files={"model": ("a.glb", classroom.read_bytes())})
    return "/api/dwellings/" + reply.json()["id"]


def test_upload_first_then_place_in_two(client, dwelling, second):
    memory = upload(client, {"title": "合影", "text": "a"}, [("a.png", b"1")]).json()
    assert entry(client, memory["id"])["uses"] == []
    assert client.get(dwelling).json()["memories"] == []
    one = add(client, dwelling, {"memory_id": memory["id"], "place": point_place(label="窗边")}).json()
    two = add(client, second, {"memory_id": memory["id"], "place": point_place(label="门口"), "recall": NEAR}).json()
    assert one["memory"]["id"] == two["memory"]["id"] == memory["id"]
    assert two["memory"]["elsewhere"] == ["“我的教室”"]
    assert [(u["name"], u["label"]) for u in entry(client, memory["id"])["uses"]] == [("我的教室", "窗边"), ("第二个", "门口")]
    # 同一个位置不能放两次；换个位置可以
    assert add(client, dwelling, {"memory_id": memory["id"], "place_id": one["place"]["id"]}).status_code == 409
    # 在一边改内容，另一边一起变；出现方式各管各的
    change = {"title": "合影", "text": "改过", "keep_files": [memory["files"][0]["id"]], "updated_at": memory["updated_at"], "recall": {**NEAR, "mode": "hidden"}}
    assert post(client, f"{dwelling}/placed/{one['memory']['placed_id']}", change, "put").status_code == 200
    there = client.get(second).json()["memories"][0]
    assert there["text"] == "改过" and there["recall"] == NEAR
    assert client.get(dwelling).json()["memories"][0]["recall"]["mode"] == "hidden"
    # 只改出现方式，不算改了内容，别的窗口不会因此存不了
    now = client.get(dwelling).json()["memories"][0]
    change = {**change, "updated_at": now["updated_at"], "recall": None}
    assert post(client, f"{dwelling}/placed/{now['placed_id']}", change, "put").json()["updated_at"] == now["updated_at"]


def test_take_off_keeps_memory(client, dwelling, second):
    one = add(client, dwelling, {"text": "a", "place": point_place()}).json()
    add(client, second, {"memory_id": one["memory"]["id"], "place": point_place()})
    url = f"{dwelling}/placed/{one['memory']['placed_id']}/removed"
    assert post(client, url, {"removed": True}).json()["removed_at"]
    assert [u["name"] for u in entry(client, one["memory"]["id"])["uses"]] == ["第二个"]
    assert client.get("/api/dwellings").json()[0]["memory_count"] == 0
    assert post(client, url, {"removed": False}).json()["removed_at"] is None
    # 拿掉以后，从记忆海再放到同一处，也只有一份
    post(client, url, {"removed": True})
    back = add(client, dwelling, {"memory_id": one["memory"]["id"], "place_id": one["place"]["id"]}).json()["memory"]
    assert back["placed_id"] == one["memory"]["placed_id"] and len(client.get(dwelling).json()["memories"]) == 1


def test_delete_from_library_and_get_back(client, dwelling, second):
    one = add(client, dwelling, {"text": "a", "place": point_place()}).json()["memory"]
    add(client, second, {"memory_id": one["id"], "place": point_place()})
    gone = post(client, f"/api/memories/{one['id']}/deleted", {"deleted": True, "updated_at": one["updated_at"]}).json()
    assert [d["memory_count"] for d in client.get("/api/dwellings").json()] == [0, 0]
    assert client.get(second).json()["memories"][0]["deleted_at"]
    assert add(client, second, {"memory_id": one["id"], "place": point_place()}).status_code == 409
    assert post(client, f"/api/memories/{one['id']}/deleted", {"deleted": False, "updated_at": one["updated_at"]}).status_code == 409
    assert post(client, f"/api/memories/{one['id']}/deleted", {"deleted": False, "updated_at": gone["updated_at"]}).status_code == 200
    assert [d["memory_count"] for d in client.get("/api/dwellings").json()] == [1, 1]


def test_get_back_restores_places_order_and_recall(client, dwelling, second):
    """全域删除再找回：每一处的位置、顺序、出现方式都和原来一样。"""
    one = add(client, dwelling, {"text": "一", "place": point_place(label="甲"), "recall": NEAR}).json()
    two = add(client, dwelling, {"text": "二", "place_id": one["place"]["id"]}).json()["memory"]
    add(client, dwelling, {"memory_id": two["id"], "place": point_place(label="乙")})
    add(client, second, {"memory_id": two["id"], "place": point_place(label="丙"), "recall": {**NEAR, "mode": "hidden"}})
    post(client, f"{dwelling}/places/{one['place']['id']}", {"recall": NEAR, "order": [two["placed_id"], one["memory"]["placed_id"]]}, "put")
    look = lambda: [(o["places"], [{k: v for k, v in m.items() if k not in ("updated_at", "deleted_with")} for m in o["memories"]]) for o in (client.get(dwelling).json(), client.get(second).json())]
    before = look()
    gone = post(client, f"/api/memories/{two['id']}/deleted", {"deleted": True, "updated_at": two["updated_at"]}).json()
    assert [d["memory_count"] for d in client.get("/api/dwellings").json()] == [1, 0]
    post(client, f"/api/memories/{two['id']}/deleted", {"deleted": False, "updated_at": gone["updated_at"]})
    assert look() == before


def test_delete_dwelling_with_or_without_memories(client, dwelling, second):
    only = add(client, dwelling, {"text": "只在这里", "place": point_place()}).json()["memory"]
    shared = add(client, dwelling, {"text": "两边都有", "place": point_place()}).json()["memory"]
    add(client, second, {"memory_id": shared["id"], "place": point_place()})
    earlier = add(client, dwelling, {"text": "早就删了", "place": point_place()}).json()["memory"]
    post(client, f"/api/memories/{earlier['id']}/deleted", {"deleted": True, "updated_at": earlier["updated_at"]})
    assert client.get("/api/dwellings").json()[0]["only_here"] == 1
    alive = lambda: {m["text"] for m in client.get("/api/memories").json()["memories"] if not m["deleted_at"]}
    # 默认保留记忆
    assert post(client, dwelling + "/deleted", {"deleted": True}).json()["memories"] == 0
    assert alive() == {"只在这里", "两边都有"} and entry(client, only["id"])["uses"][0]["deleted"]
    post(client, dwelling + "/deleted", {"deleted": False})
    # 一起删除：别处在用的不动；找回源流时一起回来，早先单独删的不会跟着回来
    assert post(client, dwelling + "/deleted", {"deleted": True, "memories": [only["id"]]}).json()["memories"] == 1
    assert alive() == {"两边都有"}
    assert client.get(second).json()["memories"][0]["text"] == "两边都有"
    assert post(client, dwelling + "/deleted", {"deleted": False}).json()["memories"] == 1
    assert alive() == {"只在这里", "两边都有"}


def test_delete_dwelling_keep_some(client, dwelling, second):
    a, b, shared = (add(client, dwelling, {"text": t, "place": point_place(label=t)}).json()["memory"] for t in ("甲", "乙", "共用"))
    add(client, second, {"memory_id": shared["id"], "place": point_place()})
    before = client.get(dwelling).json()
    deleted = lambda: {m["text"] for m in client.get("/api/memories").json()["memories"] if m["deleted_at"]}
    # 名单里混进别处在用的、或不存在的：整个不做，什么都不删
    for bad in ([a["id"], shared["id"]], ["m_x"], "m_x", [1]):
        assert post(client, dwelling + "/deleted", {"deleted": True, "memories": bad}).status_code in (400, 409)
    assert client.get(dwelling).status_code == 200 and deleted() == set()
    assert post(client, dwelling + "/deleted", {"deleted": True, "memories": [a["id"]]}).json()["memories"] == 1
    assert deleted() == {"甲"}
    # 找回源流：位置、出现方式都和删之前一样
    post(client, dwelling + "/deleted", {"deleted": False})
    after = client.get(dwelling).json()
    skip = ("updated_at", "deleted_with")
    clean = lambda o: [{k: v for k, v in m.items() if k not in skip} for m in o["memories"]]
    assert clean(after) == clean(before) and after["places"] == before["places"] and deleted() == set()


def test_delete_with_memories_refused_when_unsure(client, dwelling, second, data_dir):
    memory = add(client, dwelling, {"text": "a", "place": point_place()}).json()["memory"]
    (data_dir / "第二个" / "places.json").write_text("{坏了", encoding="utf-8")
    assert post(client, dwelling + "/deleted", {"deleted": True, "memories": [memory["id"]]}).status_code == 409
    assert client.get(dwelling).status_code == 200 and not entry(client, memory["id"])["deleted_at"]
    assert post(client, dwelling + "/deleted", {"deleted": True}).status_code == 200


# ---------- 光球：统一的出现方式和顺序 ----------

def test_place_order_and_shared_recall(client, dwelling, second):
    first = add(client, dwelling, {"text": "一", "place": point_place(), "recall": {**NEAR, "mode": "hidden"}}).json()
    place = first["place"]["id"]
    rest = [add(client, dwelling, {"text": t, "place_id": place}).json()["memory"] for t in ("二", "三")]
    other = add(client, dwelling, {"text": "别的球", "place": point_place()}).json()["memory"]
    away = [add(client, second, {"memory_id": m["id"], "place": point_place()}).json() for m in (first["memory"], rest[0])]
    texts = lambda url=dwelling: [m["text"] for m in client.get(url).json()["memories"]]
    one, two, three = first["memory"]["placed_id"], rest[0]["placed_id"], rest[1]["placed_id"]
    url = f"{dwelling}/places/{place}"
    assert "recall" not in client.get(dwelling).json()["places"][0]  # 没设置过的，什么都不多

    assert post(client, url, {"recall": NEAR, "order": [three, one, two]}, "put").json()["recall"] == NEAR
    assert texts() == ["三", "一", "二", "别的球"] and texts(second) == ["一", "二"]
    opened = client.get(dwelling).json()
    assert opened["places"][0]["recall"] == NEAR
    assert opened["memories"][1]["recall"]["mode"] == "hidden"  # 自己的设置还留着
    # 新加的排在最后；没提到的留在原处
    add(client, dwelling, {"text": "四", "place_id": place})
    assert texts() == ["三", "一", "二", "别的球", "四"]
    post(client, url, {"recall": None, "order": [two, one]}, "put")
    assert texts() == ["三", "二", "一", "别的球", "四"]
    assert client.get(dwelling).json()["places"][0]["recall"] is None
    for bad in ([one, one], [other["placed_id"]], ["r_x"], "x", None):
        assert post(client, url, {"recall": None, "order": bad}, "put").status_code in (400, 409)
    assert post(client, url, {"recall": {**NEAR, "mode": "x"}, "order": []}, "put").status_code == 400
    assert texts() == ["三", "二", "一", "别的球", "四"]


# ---------- 到期清空 ----------

@pytest.fixture
def clock(monkeypatch):
    """可以拨动的时钟。clock.day = 3 就是第三天。"""
    start = storage_module.datetime.fromisoformat("2027-01-01T12:00:00+01:00")

    class Clock:
        day = 0

    monkeypatch.setattr(storage_module, "now", lambda: (start + Clock.day * storage_module.DAY).isoformat(timespec="milliseconds"))
    return Clock


def run_days(client, clock, first, last):
    """每天开一次程序，从第 first 天到第 last 天。"""
    for clock.day in range(first, last + 1):
        client.app.state.storage.clear_expired()


def new(client, text, files=()):
    return client.post("/api/memories", data={"data": json.dumps({"text": text})}, files=[("files", f) for f in files]).json()


def remove(client, memory):
    return post(client, f"/api/memories/{memory['id']}/deleted", {"deleted": True, "updated_at": memory["updated_at"]}).json()


def texts_left(client):
    return [m["text"] for m in client.get("/api/memories").json()["memories"]]


def media_left(data_dir):
    return {p.name.split("_", 2)[2] for p in (library(data_dir) / "media").iterdir()}


def test_only_expired_deleted_memories_are_cleared(client, data_dir, dwelling, clock):
    alive = new(client, "留着", [("a.png", b"a")])
    edited = new(client, "改过", [("b.png", b"b"), ("c.png", b"c")])
    post(client, f"/api/memories/{edited['id']}", {"text": "改过", "keep_files": [edited["files"][0]["id"]], "updated_at": edited["updated_at"]}, "put")
    gone = add(client, dwelling, {"text": "删了", "place": point_place()}, [("d.png", b"d")]).json()["memory"]
    taken = add(client, dwelling, {"text": "只是拿掉", "place": point_place()}, [("e.png", b"e")]).json()["memory"]
    post(client, f"{dwelling}/placed/{taken['placed_id']}/removed", {"removed": True})
    remove(client, gone)
    run_days(client, clock, 0, 29)
    assert "删了" in texts_left(client) and media_left(data_dir) == {"a.png", "b.png", "c.png", "d.png", "e.png"}
    run_days(client, clock, 30, 30)
    assert texts_left(client) == ["留着", "改过", "只是拿掉"] and media_left(data_dir) == {"a.png", "b.png", "c.png", "e.png"}
    opened = client.get(dwelling).json()
    assert opened["missing"] == 0 and [m["text"] for m in opened["memories"]] == ["只是拿掉"]
    run_days(client, clock, 31, 400)
    assert texts_left(client) == ["留着", "改过", "只是拿掉"] and media_left(data_dir) == {"a.png", "b.png", "c.png", "e.png"}
    assert client.get(f"/api/media/{alive['files'][0]['id']}").content == b"a"


def test_restored_memory_is_never_cleared(client, clock):
    memory = remove(client, new(client, "找回来"))
    run_days(client, clock, 0, 29)
    memory = post(client, f"/api/memories/{memory['id']}/deleted", {"deleted": False, "updated_at": memory["updated_at"]}).json()
    run_days(client, clock, 30, 80)
    remove(client, memory)  # 再删一次，重新算 30 天
    run_days(client, clock, 81, 109)
    assert texts_left(client) == ["找回来"]
    run_days(client, clock, 110, 110)
    assert texts_left(client) == []


def test_deleted_before_this_feature_counts_from_now(client, data_dir, clock):
    remove(client, new(client, "以前删的"))
    path = library(data_dir) / "memories.json"
    store = json.loads(path.read_text(encoding="utf-8"))
    store["memories"][0].pop("clear_from")
    store["memories"][0]["deleted_at"] = "2020-01-01T00:00:00+01:00"
    path.write_text(json.dumps(store), encoding="utf-8")
    run_days(client, clock, 0, 29)
    assert texts_left(client) == ["以前删的"]
    run_days(client, clock, 30, 30)
    assert texts_left(client) == []


def test_unsure_about_time_keeps_everything(client, data_dir, clock):
    remove(client, new(client, "一"))
    run_days(client, clock, 0, 1)
    clock.day = 60  # 两个月没打开：先多留一天
    sweep = client.app.state.storage.clear_expired
    assert sweep() == 0 and sweep() == 0 and texts_left(client) == ["一"]
    clock.day = -500  # 电脑时间倒退
    assert sweep() == 0 and client.get("/api/memories").json()["keep"]["held"] == "clock"
    remove(client, new(client, "二"))  # 时间不对的时候删的
    clock.day = 60.5
    assert sweep() == 0
    clock.day = 61
    assert sweep() == 1 and texts_left(client) == ["二"]  # “二”从时间正常后算起
    clock.day = 5000  # 一下跳了十几年
    assert sweep() == 0
    clock.day = 5001
    assert sweep() == 0 and texts_left(client) == ["二"]
    clock.day = 70  # 时间改回来：等用户确认，再从现在算起
    assert sweep() == 0 and client.get("/api/memories").json()["keep"]["held"] == "clock"
    assert post(client, "/api/memories/keep", {"days": 30}, "put").json()["needs"] == []
    assert client.get("/api/memories").json()["keep"]["held"] is None
    run_days(client, clock, 71, 99)
    assert texts_left(client) == ["二"]
    run_days(client, clock, 100, 100)
    assert texts_left(client) == []
    (library(data_dir) / "settings.json").write_text("{坏了", encoding="utf-8")
    remove(client, new(client, "三"))
    run_days(client, clock, 101, 200)
    assert texts_left(client) == ["三"] and client.get("/api/memories").json()["keep"]["held"] == "settings"


def test_shorter_keep_asks_first(client, clock):
    old, fresh = new(client, "旧"), new(client, "新")
    remove(client, old)
    run_days(client, clock, 0, 10)
    remove(client, fresh)
    keep = lambda **data: post(client, "/api/memories/keep", data, "put")
    assert keep(days=14).json()["needs"] == []
    assert keep(days=7).json()["needs"] == [old["id"]] == keep(days=7, agreed=[fresh["id"]]).json()["needs"]
    assert client.get("/api/memories").json()["keep"]["days"] == 14 and texts_left(client) == ["旧", "新"]
    assert keep(days=7, agreed=[old["id"], fresh["id"]]).json()["needs"] == [] and texts_left(client) == ["新"]
    for bad in (0, 1, True, "7", None, 9999):
        assert keep(days=bad).status_code == 400
    run_days(client, clock, 11, 16)
    assert texts_left(client) == ["新"]
    run_days(client, clock, 17, 17)
    assert texts_left(client) == []


def test_file_in_use_is_cleared_later_and_shared_file_stays(client, data_dir, clock, monkeypatch):
    one, two = new(client, "一", [("x.png", b"x")]), new(client, "二", [("y.png", b"y")])
    path = library(data_dir) / "memories.json"
    store = json.loads(path.read_text(encoding="utf-8"))
    store["memories"][0]["files"].append(two["files"][0])  # 两条记忆用同一个文件
    path.write_text(json.dumps(store), encoding="utf-8")
    remove(client, one)
    real = storage_module.Path.unlink

    def busy(self, *args, **more):
        if self.suffix == ".png":
            raise PermissionError("正在使用")
        real(self, *args, **more)

    monkeypatch.setattr(storage_module.Path, "unlink", busy)
    run_days(client, clock, 0, 31)
    assert texts_left(client) == ["二"] and media_left(data_dir) == {"x.png", "y.png"}
    monkeypatch.setattr(storage_module.Path, "unlink", real)
    run_days(client, clock, 32, 32)
    assert media_left(data_dir) == {"y.png"}


def everything_on_disk(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_old_records_are_cleared_too(client, data_dir, classroom, clock):
    """搬进来的记忆到期清空后，硬盘上哪里都找不到它的文字和照片；别的记忆的旧记录还在。"""
    folder, store = old_folder(data_dir, classroom, text="只此一句")
    (folder / "backup").mkdir()
    (folder / "backup" / "memories_20260101_000000_000000.json").write_text(json.dumps(store), encoding="utf-8")
    same_as_before(client, "旧的", store)
    keep = new(client, "别的记忆", [("k.png", b"keep")])
    memory = next(m for m in client.get("/api/memories").json()["memories"] if m["id"] == "m_1")
    remove(client, memory)
    run_days(client, clock, 0, 29)
    before = everything_on_disk(data_dir)
    assert any(b"photo" == b for b in before.values())
    run_days(client, clock, 30, 30)
    after = everything_on_disk(data_dir)
    for name, content in after.items():
        assert content not in (b"photo", b"removed"), name
        assert "只此一句".encode() not in content and "只此一句" not in content.decode("unicode_escape", "ignore"), name
    old = json.loads((folder / "搬进记忆库之前" / "memories.json").read_text(encoding="utf-8"))
    assert old["memories"] == []  # m_2 也是删过的，同一天到期
    assert client.get(f"/api/media/{keep['files'][0]['id']}").content == b"keep"
    assert any("别的记忆".encode() in b for n, b in after.items() if "backup" in n)
    cleared = json.loads((library(data_dir) / "memories.json").read_text(encoding="utf-8"))["cleared"]
    assert all(not c["old"] and not c["files"] for c in cleared)


def test_old_records_of_living_memories_stay(client, data_dir, classroom, clock):
    """两份旧记录编号一样、内容不同：清空一条，另一条的旧记录和照片一点都不能少。"""
    one, first = old_folder(data_dir, classroom, "甲", "现在的")
    same_as_before(client, "甲", first)
    two, _ = old_folder(data_dir, classroom, "乙", "以前的")
    client.get("/api/dwellings/乙")
    memories = {m["text"]: m for m in client.get("/api/memories").json()["memories"]}
    remove(client, memories["现在的"])
    run_days(client, clock, 0, 30)
    assert "现在的" not in texts_left(client) and "以前的" in texts_left(client)
    read = lambda folder: [m["text"] for m in json.loads((folder / "搬进记忆库之前" / "memories.json").read_text(encoding="utf-8"))["memories"]]
    assert read(one) == [] and read(two) == ["以前的"]
    kept = {p.name for p in (two / "搬进记忆库之前" / "media").iterdir()}
    assert kept == {"f_1_照片.png", "f_2_拿掉的.png"} and client.get("/api/media/f_1").content == b"photo"
    remove(client, memories["以前的"])  # 换过编号的，旧记录也要对得上
    run_days(client, clock, 31, 61)
    assert read(two) == [] and list((two / "搬进记忆库之前" / "media").iterdir()) == []
    assert not any(b == b"photo" for b in everything_on_disk(data_dir).values())


def test_old_record_that_cannot_be_read_waits(client, data_dir, classroom, clock):
    folder, store = old_folder(data_dir, classroom)
    same_as_before(client, "旧的", store)
    record = folder / "搬进记忆库之前" / "memories.json"
    good = record.read_text(encoding="utf-8")
    record.write_text("{坏了", encoding="utf-8")
    remove(client, next(m for m in client.get("/api/memories").json()["memories"] if m["id"] == "m_1"))
    run_days(client, clock, 0, 30)
    assert texts_left(client) == [] and record.read_text(encoding="utf-8") == "{坏了"
    record.write_text(good, encoding="utf-8")
    run_days(client, clock, 31, 31)
    assert json.loads(record.read_text(encoding="utf-8"))["memories"] == [] and list((record.parent / "media").iterdir()) == []


def home(client, name):
    return next(d for d in client.get("/api/dwellings").json() if d["name"] == name)


def test_expired_dwelling_is_cleared_but_memories_stay(client, data_dir, dwelling, second, clock):
    """源流到期清空：选择保留的、别处在用的记忆，一点都不能少。没删除的源流永远不动。"""
    kept = add(client, dwelling, {"text": "保留", "place": point_place()}, [("k.png", b"k")]).json()["memory"]
    gone = add(client, dwelling, {"text": "一起删", "place": point_place()}, [("g.png", b"g")]).json()["memory"]
    shared = add(client, dwelling, {"text": "共用", "place": point_place()}, [("s.png", b"s")]).json()["memory"]
    add(client, second, {"memory_id": shared["id"], "place": point_place()})
    other = client.get(second).json()["memories"]
    folder = data_dir / dwelling.rsplit("/", 1)[1]
    post(client, dwelling + "/deleted", {"deleted": True, "memories": [gone["id"]]})
    run_days(client, clock, 0, 29)
    item = home(client, "我的教室")
    assert folder.exists() and (item["memory_count"], item["cleared_count"], item["strange"]) == (3, 0, []) and item["clears_at"].startswith("2027-01-31")
    run_days(client, clock, 30, 30)
    assert not folder.exists() and list(data_dir.glob(".cleared_*")) == []
    assert texts_left(client) == ["保留", "共用"] and media_left(data_dir) == {"k.png", "s.png"}
    assert client.get(f"/api/media/{kept['files'][0]['id']}").content == b"k"
    now = client.get(second).json()["memories"]
    assert [(m["text"], m["files"], m["recall"]) for m in now] == [(m["text"], m["files"], m["recall"]) for m in other]
    run_days(client, clock, 31, 200)
    assert client.get(second).status_code == 200 and texts_left(client) == ["保留", "共用"]


def test_restored_dwelling_is_never_cleared(client, data_dir, dwelling, clock):
    add(client, dwelling, {"text": "一", "place": point_place()})
    post(client, dwelling + "/deleted", {"deleted": True})
    run_days(client, clock, 0, 29)
    post(client, dwelling + "/deleted", {"deleted": False})
    run_days(client, clock, 30, 90)
    assert len(client.get(dwelling).json()["memories"]) == 1
    # 这个功能出现以前删的：从现在算起；电脑时间倒退就不清
    path = data_dir / dwelling.rsplit("/", 1)[1] / "dwelling.json"
    info = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**info, "deleted_at": "2020-01-01T00:00:00+01:00"}), encoding="utf-8")
    run_days(client, clock, 91, 120)
    clock.day = 10
    assert client.app.state.storage.clear_expired() == 0 and home(client, "我的教室")["clears_at"] is None
    assert path.exists()
    run_days(client, clock, 121, 121)
    assert not path.parent.exists()


def test_dwelling_with_unknown_file_is_kept(client, data_dir, dwelling, clock):
    folder = data_dir / dwelling.rsplit("/", 1)[1]
    (folder / "我的笔记.txt").write_text("别删", encoding="utf-8")
    post(client, dwelling + "/deleted", {"deleted": True})
    run_days(client, clock, 0, 40)
    item = home(client, "我的教室")
    assert (folder / "我的笔记.txt").exists() and (folder / "models" / "v001.glb").exists()
    assert item["strange"] == ["我的笔记.txt"] and item["clears_at"] is None
    assert post(client, "/api/memories/keep", {"days": 5, "dwelling_days": 5}, "put").json() == {"needs": [], "dwellings": []} and folder.exists()
    (folder / "我的笔记.txt").unlink()
    run_days(client, clock, 41, 41)
    assert not folder.exists()


def test_only_copy_in_old_folder_is_kept(client, data_dir, classroom, clock):
    """记忆还在，记忆海里的照片却不见了：旧文件夹里的是唯一一份，源流不能清空。"""
    folder, store = old_folder(data_dir, classroom)
    same_as_before(client, "旧的", store)
    post(client, "/api/dwellings/旧的/deleted", {"deleted": True})
    (library(data_dir) / "media" / "f_1_照片.png").unlink()
    run_days(client, clock, 0, 60)
    assert (folder / "搬进记忆库之前" / "media" / "f_1_照片.png").read_bytes() == b"photo"
    (library(data_dir) / "media" / "f_1_照片.png").write_bytes(b"photo")
    run_days(client, clock, 61, 61)
    assert not folder.exists() and client.get("/api/media/f_1").content == b"photo"


def test_shorter_keep_asks_about_dwellings_and_count_says_cleared(client, data_dir, dwelling, second, clock):
    ids = [add(client, dwelling, {"text": t, "place": point_place()}).json()["memory"]["id"] for t in ("一", "二", "三")]
    post(client, dwelling + "/deleted", {"deleted": True, "memories": ids[:1]})
    run_days(client, clock, 0, 10)
    keep = lambda **data: post(client, "/api/memories/keep", data, "put").json()
    name = client.get("/api/dwellings").json()
    name = next(d["id"] for d in name if d["deleted"])
    assert keep(days=7) == {"needs": ids[:1], "dwellings": []}  # 只改记忆的，源流不受影响
    assert keep(days=30, dwelling_days=7) == {"needs": [], "dwellings": [name]}
    for bad in (0, 3, "7", True):
        assert "error" in keep(days=30, dwelling_days=bad)
    assert keep(days=7, dwelling_days=7) == {"needs": ids[:1], "dwellings": [name]} == keep(days=7, dwelling_days=7, agreed=ids[:1])
    shown = client.get("/api/memories").json()["keep"]
    assert (shown["days"], shown["dwelling_days"]) == (30, 30)
    # 只有记忆到期、源流因为有不认识的文件留着时，条数要写明有几条已清空
    (data_dir / name / "x.txt").write_text("x", encoding="utf-8")
    assert keep(days=7, dwelling_days=7, agreed=ids[:1]) == {"needs": [], "dwellings": []}
    item = home(client, "我的教室")
    assert (item["memory_count"], item["cleared_count"]) == (3, 1)
    (data_dir / name / "x.txt").unlink()
    assert keep(days=5, dwelling_days=5, agreed_dwellings=[name]) == {"needs": [], "dwellings": []}
    assert not (data_dir / name).exists() and texts_left(client) == ["二", "三"]


def test_folder_in_use_is_cleared_later(client, data_dir, dwelling, clock, monkeypatch):
    folder = data_dir / dwelling.rsplit("/", 1)[1]
    post(client, dwelling + "/deleted", {"deleted": True})
    real = storage_module.Path.rename
    monkeypatch.setattr(storage_module.Path, "rename", lambda *_: (_ for _ in ()).throw(PermissionError("开着")))
    run_days(client, clock, 0, 31)
    assert (folder / "models" / "v001.glb").exists() and home(client, "我的教室")["deleted"]
    monkeypatch.setattr(storage_module.Path, "rename", real)
    (data_dir / ".cleared_x").mkdir()  # 上次删到一半留下的
    run_days(client, clock, 32, 32)
    assert not folder.exists() and list(data_dir.glob(".cleared_*")) == []


def change(client, memory, text, keep=None, files=()):
    data = {"text": text, "keep_files": [f["id"] for f in memory["files"]] if keep is None else keep, "updated_at": memory["updated_at"]}
    return client.put(f"/api/memories/{memory['id']}", data={"data": json.dumps(data)}, files=[("files", f) for f in files]).json()


def test_history_and_restore(client, data_dir, clock):
    memory = new(client, "0", [("a.png", b"a")])
    past = lambda: client.get(f"/api/memories/{memory['id']}/history").json()
    back = lambda i, m: post(client, f"/api/memories/{m['id']}/history/{past()[i]['id']}", {"updated_at": m["updated_at"]})
    assert memory["versions"] == 0 and past() == []
    memory = change(client, memory, "1", keep=[], files=[("b.png", b"b")])
    first = past()[0]
    assert (first["text"], [f["original_name"] for f in first["files"]], memory["versions"]) == ("0", ["a.png"], 1)
    assert client.get(f"/api/media/{first['files'][0]['id']}").content == b"a"  # 历史里的照片还能看
    assert change(client, memory, "1")["versions"] == 1  # 没改内容，不算
    gone = remove(client, memory)  # 删除、找回也不算改动
    memory = post(client, f"/api/memories/{memory['id']}/deleted", {"deleted": False, "updated_at": gone["updated_at"]}).json()
    assert memory["versions"] == 1 and "history" not in memory

    memory = back(0, memory).json()  # 恢复第一版，刚才的内容进历史
    assert memory["text"] == "0" and memory["files"][0]["original_name"] == "a.png"
    assert [v["text"] for v in past()] == ["1"] and media_left(data_dir) == {"a.png", "b.png"}
    assert back(0, {**memory, "updated_at": "别的窗口改过"}).status_code == 409
    for i in range(2, 6):
        memory = change(client, memory, str(i))
    assert [v["text"] for v in past()] == ["4", "3", "2", "0", "1"] and media_left(data_dir) == {"a.png", "b.png"}
    memory = change(client, memory, "6")  # “1”移出历史，只有它用的 b.png 一起删
    assert [v["text"] for v in past()] == ["5", "4", "3", "2", "0"] and media_left(data_dir) == {"a.png"}
    memory = change(client, memory, "7", keep=[])
    for i in range(8, 12):
        memory = change(client, memory, str(i))
        assert media_left(data_dir) == {"a.png"}
    memory = back(4, memory).json()  # 最早的一版也能恢复，它的照片不会被删
    assert memory["text"] == "6" and client.get(f"/api/media/{memory['files'][0]['id']}").content == b"a"
    remove(client, memory)
    run_days(client, clock, 0, 30)  # 到期清空，历史一起没有
    assert texts_left(client) == [] and media_left(data_dir) == set()
    assert client.get(f"/api/memories/{memory['id']}/history").status_code == 404


def test_history_is_shared_and_old_removed_files_stay(client, data_dir, dwelling, second, classroom):
    memory = add(client, dwelling, {"text": "旧", "place": point_place()}).json()["memory"]
    add(client, second, {"memory_id": memory["id"], "place": point_place()})
    client.put(f"{dwelling}/placed/{memory['placed_id']}", data={"data": json.dumps({"text": "新", "keep_files": [], "updated_at": memory["updated_at"]})})
    there = client.get(second).json()["memories"][0]
    assert there["versions"] == 1 and "history" not in there
    post(client, f"/api/memories/{memory['id']}/history/{client.get('/api/memories/' + memory['id'] + '/history').json()[0]['id']}", {"updated_at": there["updated_at"]})
    assert client.get(dwelling).json()["memories"][0]["text"] == "旧"
    # 有“历史”以前就拿掉的文件，不知道来历，一直留着
    _, store = old_folder(data_dir, classroom)
    same_as_before(client, "旧的", store)
    old = next(m for m in client.get("/api/memories").json()["memories"] if m["id"] == "m_1")
    for i in range(8):
        old = change(client, old, str(i))
    assert client.get("/api/media/f_2").content == b"removed"


def test_history_file_in_use_is_deleted_later(client, data_dir, monkeypatch):
    memory = change(client, new(client, "0", [("a.png", b"a")]), "1", keep=[])
    real = storage_module.Path.unlink

    def busy(self, *args, **more):
        if self.suffix == ".png":
            raise PermissionError("正在使用")
        real(self, *args, **more)

    monkeypatch.setattr(storage_module.Path, "unlink", busy)
    for i in range(2, 7):
        memory = change(client, memory, str(i))
    assert memory["text"] == "6" and media_left(data_dir) == {"a.png"}
    monkeypatch.setattr(storage_module.Path, "unlink", real)
    client.app.state.storage.clear_expired()
    assert media_left(data_dir) == set()


def test_only_five_backups(client, data_dir):
    for i in range(15):
        new(client, str(i))
    assert len(list((library(data_dir) / "backup").iterdir())) == 5


def test_restored_dwelling_says_what_was_cleared(client, dwelling, clock):
    ids = [add(client, dwelling, {"text": t, "place": point_place()}).json()["memory"]["id"] for t in ("一", "二")]
    assert post(client, "/api/memories/keep", {"days": 7, "dwelling_days": 30}, "put").json() == {"needs": [], "dwellings": []}
    post(client, dwelling + "/deleted", {"deleted": True, "memories": ids[:1]})
    run_days(client, clock, 0, 29)  # 记忆先到期，源流还在
    item = home(client, "我的教室")
    assert (item["memory_count"], item["cleared_count"]) == (2, 1)
    assert post(client, dwelling + "/deleted", {"deleted": False}).json() == {"deleted": False, "memories": 0, "cleared": 1}
    opened = client.get(dwelling).json()
    assert opened["missing"] == 0 and [m["text"] for m in opened["memories"]] == ["二"]
    post(client, dwelling + "/deleted", {"deleted": True})
    assert post(client, dwelling + "/deleted", {"deleted": False}).json()["cleared"] == 0


# ---------- 从旧版本搬进记忆海 ----------

def old_folder(data_dir, classroom, name="旧的", text="你好"):
    """旧版本的样子：每个源流自己有 memories.json 和 media。"""
    folder = data_dir / name
    (folder / "models").mkdir(parents=True)
    (folder / "media").mkdir()
    (folder / "models" / "v001.glb").write_bytes(classroom.read_bytes())
    (folder / "media" / "f_1_照片.png").write_bytes(b"photo")
    (folder / "media" / "f_2_拿掉的.png").write_bytes(b"removed")
    f = lambda i, n: {"id": f"f_{i}", "file": f"media/f_{i}_{n}.png", "original_name": n + ".png", "kind": "image", "size": 5, "sha256": "x"}
    info = {"format": 1, "name": name, "created_at": "x", "current_version": "v001", "versions": [{"id": "v001", "file": "models/v001.glb"}], "start": None}
    base = {"place_id": "p_1", "title": "", "removed_files": [], "created_at": "t1", "updated_at": "t2", "deleted_at": None}
    store = {"format": 1, "places": [{"id": "p_1", "kind": "point", "label": "窗边", "position": [1, 2, 3], "radius": 0, "model_version": "v001"}],
             "memories": [{**base, "id": "m_1", "text": text, "files": [f(1, "照片")], "removed_files": [f(2, "拿掉的")]},  # 没有 recall 这一项
                          {**base, "id": "m_2", "text": "删过的", "files": [], "deleted_at": "t3", "recall": NEAR}]}
    (folder / "palace.json").write_text(json.dumps(info), encoding="utf-8")
    (folder / "memories.json").write_text(json.dumps(store), encoding="utf-8")
    return folder, store


def same_as_before(client, name, store):
    opened = client.get("/api/dwellings/" + name).json()
    assert opened["places"] == store["places"] and opened["missing"] == 0
    for now, before in zip(opened["memories"], store["memories"], strict=True):
        assert now["recall"] == before.get("recall") and now["removed_at"] is None
        assert all(now[k] == v for k, v in before.items())


def test_move_old_dwelling(client, data_dir, classroom):
    folder, store = old_folder(data_dir, classroom)
    before = {p.name: p.read_bytes() for p in [folder / "memories.json", *(folder / "media").iterdir()]}
    same_as_before(client, "旧的", store)
    assert client.get("/api/media/f_1").content == b"photo" and client.get("/api/media/f_2").content == b"removed"
    kept = folder / "搬进记忆库之前"
    assert {p.name: p.read_bytes() for p in [kept / "memories.json", *(kept / "media").iterdir()]} == before
    again = TestClient(create_app(data_dir), base_url=BASE)  # 重开也不会再搬一遍
    same_as_before(again, "旧的", store)
    assert len(again.get("/api/memories").json()["memories"]) == 2


def test_move_interrupted_then_again(client, data_dir, classroom, monkeypatch):
    folder, store = old_folder(data_dir, classroom)
    real = storage_module.os.replace

    def broken(source, target):
        if str(target).endswith("places.json"):
            raise OSError("断电")
        real(source, target)

    monkeypatch.setattr(storage_module.os, "replace", broken)
    assert client.get("/api/dwellings/旧的").status_code == 500
    assert json.loads((folder / "memories.json").read_text(encoding="utf-8")) == store and (folder / "media" / "f_1_照片.png").exists()
    monkeypatch.setattr(storage_module.os, "replace", real)
    same_as_before(client, "旧的", store)
    assert len(client.get("/api/memories").json()["memories"]) == 2


def test_old_backup_put_back(client, data_dir, classroom):
    """把旧备份复制进来：一样的记忆共用一条，内容不同的两份都留着。"""
    _, first = old_folder(data_dir, classroom, "甲", "现在的")
    same_as_before(client, "甲", first)
    _, other = old_folder(data_dir, classroom, "乙", "以前的")
    opened = client.get("/api/dwellings/乙").json()["memories"]
    assert [m["text"] for m in opened] == ["以前的", "删过的"]
    assert opened[0]["id"] != "m_1" and opened[1]["id"] == "m_2"
    same_as_before(client, "甲", first)
    assert len(client.get("/api/memories").json()["memories"]) == 3


def test_move_stops_when_unsure(client, data_dir, classroom):
    folder, _ = old_folder(data_dir, classroom)
    (folder / "memories.json").write_text("{坏了", encoding="utf-8")
    assert client.get("/api/dwellings").json()[0]["error"]
    assert (folder / "memories.json").read_text(encoding="utf-8") == "{坏了" and not (folder / "places.json").exists()


# ---------- “记忆库”改名“记忆海” ----------

def old_name(client, dwelling, data_dir):
    """做一份改名以前的数据。返回里面每个文件的内容。"""
    desk = desks(client, dwelling)[0]
    place = {"kind": "object", "node_index": desk["node_index"], "position": [1, 1, 1], "model_version": "v001"}
    assert add(client, dwelling, {"title": "同桌", "place": place}, [("照片.png", b"photo", "image/png")]).status_code == 200
    library(data_dir).rename(data_dir / "记忆库")
    return contents(data_dir / "记忆库")


def contents(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def restart(data_dir):
    return TestClient(create_app(data_dir), base_url=BASE)


def test_old_folder_name_becomes_the_new_one(client, dwelling, data_dir):
    before = old_name(client, dwelling, data_dir)
    again = restart(data_dir)
    assert not (data_dir / "记忆库").exists() and contents(library(data_dir)) == before
    memory = again.get(dwelling).json()["memories"][0]
    assert memory["title"] == "同桌" and again.get("/api/media/" + memory["files"][0]["id"]).content == b"photo"
    assert [d["name"] for d in again.get("/api/dwellings").json()] == ["我的教室"]


def test_folder_that_cannot_be_renamed_is_used_as_it_is(client, dwelling, data_dir, monkeypatch):
    before = old_name(client, dwelling, data_dir)
    monkeypatch.setattr(storage_module.Path, "rename", lambda *_: (_ for _ in ()).throw(PermissionError()))
    again = restart(data_dir)
    monkeypatch.undo()
    assert [m["title"] for m in again.get("/api/memories").json()["memories"]] == ["同桌"]
    assert contents(data_dir / "记忆库").items() >= before.items() and not library(data_dir).exists()
    assert [d["name"] for d in again.get("/api/dwellings").json()] == ["我的教室"]


def test_two_folders_with_memories_are_never_guessed(client, dwelling, data_dir):
    before = old_name(client, dwelling, data_dir)
    library(data_dir).mkdir()
    (library(data_dir) / "memories.json").write_text('{"format": 2, "memories": []}', encoding="utf-8")
    again = restart(data_dir)
    reply = again.get("/api/memories")
    assert reply.status_code == 500 and "两个文件夹" in reply.json()["error"]
    assert contents(data_dir / "记忆库") == before


def test_lost_records_in_the_old_folder_are_not_replaced_by_an_empty_library(client, dwelling, data_dir):
    old_name(client, dwelling, data_dir)
    (data_dir / "记忆库" / "memories.json").unlink()
    assert restart(data_dir).get("/api/memories").status_code == 500
    assert not (library(data_dir) / "memories.json").exists()


def test_a_dwelling_may_already_have_the_new_name(client, dwelling, data_dir):
    old_name(client, dwelling, data_dir)
    (data_dir / "我的教室").rename(library(data_dir))
    again = restart(data_dir)
    assert [m["title"] for m in again.get("/api/dwellings/记忆海").json()["memories"]] == ["同桌"]


# ---------- 三种系统 ----------

@pytest.mark.parametrize("system, command", [("win32", None), ("darwin", "open"), ("linux", "xdg-open")])
def test_open_folder_on_every_system(tmp_path, monkeypatch, system, command):
    shown = []
    monkeypatch.setattr("backend.main.sys.platform", system)
    monkeypatch.setattr("backend.main.os.startfile", lambda path: shown.append([None, str(path)]), raising=False)
    monkeypatch.setattr("backend.main.subprocess.Popen", lambda words, **_: shown.append(words))
    open_folder(tmp_path)
    assert shown == [[command, str(tmp_path)]]


def test_no_file_manager_says_where_the_folder_is(tmp_path, monkeypatch):
    def missing(*_, **__):
        raise FileNotFoundError()
    monkeypatch.setattr("backend.main.sys.platform", "linux")
    monkeypatch.setattr("backend.main.subprocess.Popen", missing)
    with pytest.raises(storage_module.UserError, match="文件夹在"):
        open_folder(tmp_path)
