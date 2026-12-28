"""更新模型的自动测试：不会自动放错，拿不准的进待确认，任何记忆都不会丢。"""

import json
import random

import pytest
from fastapi.testclient import TestClient

from backend import matching
from backend import storage as storage_module
from backend.glb_info import inspect, read_glb_json
from backend.main import create_app
from tests.make_classroom import CHANGES, make_classroom

BASE = "http://127.0.0.1:8777"
RULES = matching.load_rules()


def load(path):
    """物体列表，和每个节点的真实身份。"""
    truth = {i: n.get("extras", {}).get("truth") for i, n in enumerate(read_glb_json(path)["nodes"])}
    return inspect(path, full=True)["objects"], truth


def compare(old_path, new_path):
    """为旧模型里的每个物体找对应。返回 {真实身份: (结果, 自动对应到谁, 候选都是谁)}"""
    (old, was), (new, is_now) = load(old_path), load(new_path)
    matcher = matching.Matcher(old, new, RULES)
    result = {}
    for o in old:
        found = matcher.find(o["node_index"])
        names = [is_now[c["node_index"]] for c in found["candidates"]]
        result[was[o["node_index"]]] = (found, names[0] if found["status"] in ("id", "score") else None, names)
    return result


@pytest.fixture(scope="module")
def rooms(tmp_path_factory):
    folder = tmp_path_factory.mktemp("rooms")
    return make_classroom(folder / "v1.glb"), make_classroom(folder / "v2.glb", CHANGES)


# ---------- 匹配 ----------

def test_known_changes(rooms):
    result = compare(*rooms)
    status = {name: found["status"] for name, (found, *_) in result.items()}
    assert [name for name, (_, auto, _) in result.items() if auto and auto != name] == []  # 一个都没有自动放错
    for name in ("课桌1", "课桌2", "课桌5", "课桌8", "黑板", "地面"):
        assert status[name] == "id", name
    for name in ("课桌4", "课桌7", "课桌10", "椅子5"):  # 编号重复、丢了，或本来没有，但别的线索很足
        assert status[name] == "score", (name, result[name][0])
    assert status["课桌3"] in ("lost", "confirm") and status["课桌11"] in ("lost", "confirm") and status["椅子1"] in ("lost", "confirm")
    assert status["课桌6"] == "confirm" and "形状差很多" in result["课桌6"][0]["reasons"][0] and result["课桌6"][2][0] == "课桌6"
    for name in ("课桌9", "课桌12", "讲台"):  # 不自动，也要把真的那个列进候选
        assert status[name] == "score" or name in result[name][2], (name, result[name])


@pytest.mark.parametrize("ids", [True, False])
def test_same_model_matches_everything(tmp_path, ids):
    """只重新导出，什么都没改：每一件都自动对上。"""
    result = compare(make_classroom(tmp_path / "a.glb", ids=ids), make_classroom(tmp_path / "b.glb", {}, ids=ids))
    assert all(auto == name for name, (_, auto, _) in result.items())


def test_whole_room_moved_without_ids(tmp_path):
    result = compare(make_classroom(tmp_path / "a.glb", ids=False), make_classroom(tmp_path / "b.glb", {}, shift=(20, 0, 5), ids=False))
    assert all(auto == name for name, (_, auto, _) in result.items())


@pytest.mark.parametrize("seed", range(12))
def test_random_changes_are_never_wrong(tmp_path, seed):
    """随便乱改 12 次：自动对上的，必须都是对的。"""
    dice = random.Random(seed)
    changes = {}
    for name in [f"{kind}{n}" for kind in ("课桌", "椅子") for n in range(1, 13)] + ["讲台", "黑板"]:
        change = {}
        if dice.random() < 0.25:
            change["gone"] = True
        if dice.random() < 0.3:
            change["move"] = (dice.uniform(-0.6, 0.6), 0, dice.uniform(-0.8, 0.8))
        if dice.random() < 0.3:
            change["no_id"] = True
        if dice.random() < 0.15:
            change["name"] = dice.choice(["旧家具", "课桌.001", "椅子", "桌"])
        if dice.random() < 0.15:
            change["shape"] = dice.choice(["高一点", "柜子"])
        if dice.random() < 0.15:
            change["copy"] = (dice.uniform(2.6, 3.4), 0, dice.uniform(-3, 3))
        changes[name] = change
    result = compare(make_classroom(tmp_path / "a.glb", ids=seed % 3 > 0), make_classroom(tmp_path / "b.glb", changes, ids=seed % 3 > 0))
    wrong = {name: (auto, found["score"], found["reasons"]) for name, (found, auto, _) in result.items() if auto and auto != name}
    assert wrong == {}


def test_point_on_something_that_moved_asks(tmp_path):
    """讲台挪了 30 厘米，点还在台面上，但已经不是原来那个角落了，所以要问。地面加长不用问。"""
    old, _ = load(make_classroom(tmp_path / "a.glb"))
    spot = lambda new, p: matching.Matcher(old, load(new)[0], RULES).check_point(p)
    moved = make_classroom(tmp_path / "b.glb", {"讲台": {"move": (0, 0, 0.3)}})
    found = spot(moved, [-3.7, 0.2, 0.5])
    assert found["status"] == "confirm" and found["candidates"][0]["position"] == pytest.approx([-3.7, 0.2, 0.8])
    assert spot(moved, [2.5, 0, 0])["status"] == "same"


def test_missing_cues_are_left_out():
    assert matching.average([(1.0, 0.3), (None, 0.5), (0.5, 0.3)]) == pytest.approx(0.75)
    assert matching.average([(None, 1)]) is None


def test_point_follows_turned_object():
    """物体转了 90 度，上面的点也要跟着转。"""
    a = {"matrix": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], "own_min": [-1, 0, -0.5], "own_max": [1, 1, 0.5],
         "box_min": [-1, 0, -0.5], "box_max": [1, 1, 0.5], "size": [2, 1, 1]}
    b = {**a, "matrix": [0, 0, -1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 5, 0, 0, 1]}
    assert matching.carry([1, 1, 0], a, b) == pytest.approx([5, 1, -1])
    longer = {**a, "own_max": [1.4, 1, 0.5], "box_max": [1.4, 1, 0.5]}
    assert matching.carry([0, 1, 0], a, longer) == pytest.approx([0.2, 1, 0])


def test_broken_rules_are_explained(tmp_path):
    bad = tmp_path / "matching.json"
    bad.write_text("{", encoding="utf-8")
    with pytest.raises(matching.RulesError, match="读不懂"):
        matching.load_rules(bad)


# ---------- 整个流程 ----------

@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / "dwellings"


@pytest.fixture
def client(data_dir):
    return TestClient(create_app(data_dir), base_url=BASE)


def post(client, url, data, method="post"):
    return getattr(client, method)(url, data={"data": json.dumps(data)})


def upload(client, dwelling, path):
    return client.post(dwelling + "/model", files={"model": (path.name, path.read_bytes())})


@pytest.fixture
def full(client, rooms):
    """每个物体上都放一条记忆，另外有几个空间里的点。返回 (网址, {真实身份: 位置编号})。"""
    old, truth = load(rooms[0])
    made = client.post("/api/dwellings", data={"name": "教室"}, files={"model": ("v1.glb", rooms[0].read_bytes())}).json()
    url, places = "/api/dwellings/" + made["id"], {}
    view = {"position": [0, 0, 3], "yaw": 0.5, "pitch": 0}

    def add(name, place):
        reply = post(client, url + "/memories", {"title": name, "text": "关于" + name, "place": {"model_version": "v001", "view": view, **place}})
        assert reply.status_code == 200, reply.text
        places[name] = reply.json()["place"]["id"]

    for o in old:
        top = [(a + b) / 2 for a, b in zip(o["box_min"], o["box_max"])]
        top[1] = o["box_max"][1]
        add(truth[o["node_index"]], {"kind": "object", "node_index": o["node_index"], "position": top})
    desk = {truth[o["node_index"]]: o for o in old}
    add("点·走廊外", {"kind": "point", "position": [30, 1, 30], "radius": 1})
    add("点·课桌8上", {"kind": "point", "position": [(a + b) / 2 if i != 1 else b for i, (a, b) in enumerate(zip(desk["课桌8"]["box_min"], desk["课桌8"]["box_max"]))], "radius": 0})
    add("点·课桌1上", {"kind": "point", "position": [desk["课桌1"]["box_min"][0] + 0.2, 0.76, desk["课桌1"]["box_min"][2] + 0.1], "radius": 0})
    return url, places


def opened(client, url):
    data = client.get(url).json()
    return data, {p["id"]: p for p in data["places"]}


def test_update_keeps_every_memory(client, data_dir, full, rooms):
    url, ids = full
    recall = {"mode": "near", "distance": 3, "gaze_seconds": 1, "glow": True, "autoplay": False}
    post(client, f"{url}/places/{ids['课桌1']}", {"recall": recall, "order": []}, "put")
    before, was = opened(client, url)
    library = (data_dir / "记忆海" / "memories.json").read_bytes()

    reply = upload(client, url, rooms[1])
    assert reply.status_code == 200, reply.text
    after, now = opened(client, url)
    assert (data_dir / "记忆海" / "memories.json").read_bytes() == library  # 内容一个字都没动
    assert after["memories"] == before["memories"] and set(now) == set(was)
    assert after["dwelling"]["current_version"] == "v002" and client.get(url + "/models/v002").content == rooms[1].read_bytes()
    _, truth = load(rooms[1])
    for name, place_id in ids.items():
        place = now[place_id]
        assert place["label"] == was[place_id]["label"]
        if place.get("unsure"):  # 还在原来的坐标，也不会指着新模型里的别的物体
            assert place["position"] == was[place_id]["position"] and "object" not in place and place["model_version"] == "v001"
        elif place["kind"] == "object":
            assert truth[place["object"]["node_index"]] == name
    desk = now[ids["课桌1"]]
    assert desk["recall"] == recall and desk["match"]["status"] == "id"
    assert desk["position"][2] == pytest.approx(was[ids["课桌1"]]["position"][2] + 0.6, abs=0.001)
    assert desk["view"]["position"][2] == pytest.approx(3.6, abs=0.001)  # 站的地方也跟着挪
    assert now[ids["课桌3"]]["unsure"] and now[ids["课桌6"]]["unsure"] == "confirm"
    # 空间里的点
    assert now[ids["点·走廊外"]]["match"]["status"] == now[ids["点·课桌8上"]]["match"]["status"] == "same"
    moved = now[ids["点·课桌1上"]]
    assert moved["unsure"] == "confirm" and moved["position"] == was[moved["id"]]["position"]
    assert moved["match"]["candidates"][0]["position"][2] == pytest.approx(moved["position"][2] + 0.6, abs=0.001)
    item = client.get("/api/dwellings").json()[0]
    assert item["unsure"] == sum(bool(p.get("unsure")) for p in now.values()) and item["update"]["back"] == "v001"


def test_undo_and_redo(client, full, rooms):
    url, ids = full
    _, was = opened(client, url)
    upload(client, url, rooms[1])
    # 更新之后：确认一处，再新放一条
    data, now = opened(client, url)
    desk = next(o for o in data["objects"] if o["name"] == "旧课桌")
    chosen = post(client, f"{url}/places/{ids['课桌3']}/where", {"to": "object", "node_index": desk["node_index"], "position": [1, 1, 1], "model_version": "v002"}, "put").json()
    assert "unsure" not in chosen and chosen["object"]["name"] == "旧课桌" and chosen["match"]["status"] == "chosen"
    fresh = post(client, url + "/memories", {"title": "新的", "place": {"kind": "object", "node_index": desk["node_index"], "position": [1, 0.8, 1], "model_version": "v002"}}).json()["place"]
    _, now = opened(client, url)

    assert post(client, url + "/model/back", {"version": "v001"}).status_code == 200
    data, back = opened(client, url)
    assert data["dwelling"]["current_version"] == "v001" and data["update"]["undone"] and data["update"]["back"] == "v002"
    assert {i: p for i, p in back.items() if i != fresh["id"]} == was  # 每一处都回到原样
    assert back[fresh["id"]]["object"]["palace_id"] == "desk-02"  # 新放的那条也没丢，按编号对到旧模型
    assert len(data["memories"]) == len(ids) + 1

    assert post(client, url + "/model/back", {"version": "v001"}).status_code == 409  # 点了两次
    assert post(client, url + "/model/back", {"version": "v002"}).status_code == 200
    assert opened(client, url)[1] == now  # 换回来，确认过的还在


def test_change_one_by_one(client, full, rooms):
    url, ids = full
    _, was = opened(client, url)
    upload(client, url, rooms[1])
    where = lambda name, data: post(client, f"{url}/places/{ids[name]}/where", {"model_version": "v002", **data}, "put")
    # 自动对上的也能改：留在原来的坐标，或放到一个点
    stay = where("课桌1", {"to": "stay"}).json()
    assert stay["kind"] == "point" and stay["position"] == was[ids["课桌1"]]["position"] and "object" not in stay
    assert where("课桌8", {"to": "point", "position": [2, 1, 2]}).json()["position"] == [2, 1, 2]
    assert where("课桌1", {"to": "object", "node_index": 99999, "position": [0, 0, 0]}).status_code == 400
    assert where("课桌1", {"to": "stay", "model_version": "v001"}).status_code == 409
    assert where("课桌1", {"to": "哪里"}).status_code == 400
    assert opened(client, url)[1][ids["课桌1"]] == stay


def test_only_one_older_model_and_unsure_places_survive(client, data_dir, full, rooms, tmp_path):
    url, ids = full
    _, was = opened(client, url)
    upload(client, url, rooms[1])
    v3 = make_classroom(tmp_path / "v3.glb", {"课桌1": {"move": (0, 0, 0.3)}})
    assert upload(client, url, v3).status_code == 200
    folder = data_dir / "教室"
    assert sorted(p.name for p in (folder / "models").iterdir()) == ["v002.glb", "v003.glb"]
    data, now = opened(client, url)
    assert len(data["memories"]) == len(ids)
    # 上次没确认的课桌3，编号又回来了：对得上。课桌11 没有编号，仍然请用户看
    assert now[ids["课桌3"]]["object"]["palace_id"] == "desk-03"
    assert now[ids["课桌3"]]["position"] == pytest.approx(was[ids["课桌3"]]["position"], abs=0.001)
    assert now[ids["课桌11"]]["unsure"]
    _, truth = load(v3)
    for name, i in ids.items():
        if now[i]["kind"] == "object" and "object" in now[i]:
            assert truth[now[i]["object"]["node_index"]] == name


def test_bad_or_same_file_changes_nothing(client, data_dir, full, rooms, tmp_path):
    url, _ = full
    files = lambda: {p.relative_to(data_dir): p.read_bytes() for p in data_dir.rglob("*") if p.is_file()}
    before = files()
    broken = tmp_path / "broken.glb"
    broken.write_bytes(rooms[1].read_bytes()[:-50])
    assert "不完整" in upload(client, url, broken).json()["error"]
    assert "同一个文件" in upload(client, url, rooms[0]).json()["error"]
    blend = tmp_path / "a.blend"
    blend.write_bytes(b"x")
    assert "插件" in upload(client, url, blend).json()["error"]
    assert files() == before


@pytest.mark.parametrize("name", ["places.json", "dwelling.json"])
def test_disk_error_while_updating(client, full, rooms, monkeypatch, name):
    url, _ = full
    before = opened(client, url)
    real, failed = storage_module.Storage.write, []

    def write(self, folder, file, data, backup=True):
        if file == name and not failed:
            failed.append(1)
            raise OSError("硬盘满了")
        return real(self, folder, file, data, backup)

    monkeypatch.setattr(storage_module.Storage, "write", write)
    assert upload(client, url, rooms[1]).status_code == 500
    assert opened(client, url) == before
    assert upload(client, url, rooms[1]).status_code == 200


def test_power_cut_half_way(client, data_dir, full, rooms):
    """places.json 写完、dwelling.json 还没写就断电：再启动时接着换完。"""
    url, ids = full
    old = (data_dir / "教室" / "dwelling.json").read_bytes()
    upload(client, url, rooms[1])
    done = opened(client, url)
    (data_dir / "教室" / "dwelling.json").write_bytes(old)
    again = TestClient(create_app(data_dir), base_url=BASE)
    data, places = opened(again, url)
    assert places == done[1] and data["dwelling"]["current_version"] == "v002"
    assert [v["id"] for v in data["dwelling"]["versions"]] == ["v001", "v002"]


def test_other_dwellings_are_untouched(client, data_dir, full, rooms):
    url, _ = full
    other = client.post("/api/dwellings", data={"name": "另一个"}, files={"model": ("v1.glb", rooms[0].read_bytes())}).json()["id"]
    memory = client.get(url).json()["memories"][0]
    post(client, f"/api/dwellings/{other}/memories", {"memory_id": memory["id"], "place": {"kind": "point", "position": [1, 1, 1], "radius": 0, "model_version": "v001"}})
    files = lambda: {p: p.read_bytes() for p in (data_dir / other).rglob("*") if p.is_file()}
    before = files()
    upload(client, url, rooms[1])
    post(client, url + "/model/back", {"version": "v001"})
    assert files() == before


def test_start_is_checked(client, full, rooms):
    url, _ = full
    post(client, url + "/start", {"position": [30, 0, 30], "yaw": 0, "pitch": 0}, "put")
    upload(client, url, rooms[1])
    data, _ = opened(client, url)
    assert data["update"]["start_changed"] is False and data["dwelling"]["start"]["position"] == [30, 0, 30]
