"""检查英文界面：后台的每句中文都有英文，用户自己写的内容不会被翻译。"""

import ast
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.language import ENGLISH, english, translate
from backend.main import create_app
from tests.make_classroom import make_classroom

BACKEND = Path(__file__).parent.parent / "backend"
CHINESE = re.compile("[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")
# 不会显示在网页上的：文件夹名、文件里的键、检查模型时内部用的名字
INSIDE = {"记忆海", "记忆库", "搬进记忆库之前", "文件", "追洄 · Walk Back In", "材质X", "节点X", "X_文件X", "权重", "名称和层级", "形状和材质",
          "位置", "周围物体", "形状矛盾_比例"}


def sentences(path):
    """程序里会用到的每句中文。f"…" 里会变的部分换成 X。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}  # 函数的说明
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            skip.update(id(part) for part in node.values)
    for node in ast.walk(tree):
        if id(node) in skip:
            continue
        if isinstance(node, ast.JoinedStr):
            text = "".join(p.value if isinstance(p, ast.Constant) else "X" for p in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
        else:
            continue
        if CHINESE.search(text) and text not in INSIDE and not text.startswith(("自动保留_", "候选_", "空间点_")):
            yield text


@pytest.mark.parametrize("name", ["glb_info", "main", "matching", "storage"])
def test_every_sentence_has_english(name):
    # 这几句是拼起来用的，单独没有意思，下面的 test_joined_sentences 会检查拼好的样子
    pieces = {"模型用了网页打不开的功能：", "、", "。导出时请关掉它。", "（已删除）", "X 米", "X 厘米", "离原来的位置 X", "移动了 X",
              "原来挨着的“X”X"}
    missing = [s for s in sentences(BACKEND / f"{name}.py") if s not in pieces and CHINESE.search(english(s))]
    assert not missing


@pytest.mark.parametrize("text, wanted", [
    ("模型用了网页打不开的功能：A、B。导出时请关掉它。", "The model uses features that can't be opened here: A, B. Please turn them off when exporting."),
    ("原来挨着的“课桌”移动了 60 厘米", "“课桌”, which it was next to, moved 60 cm"),
    ("离原来的位置 1.6 米", "1.6 m from the old spot"),
    ("标题太长了，最多 200 个字。", "Too long: title. The limit is 200 characters."),
    ("找不到这条记忆，请刷新网页。", "Can't find this memory. Please reload the page."),
    ("“外婆家”（已删除）", "“外婆家” (deleted)"),
])
def test_joined_sentences(text, wanted):
    assert english(text) == wanted


def test_same_number_of_gaps():
    assert all(zh.count("{}") == en.count("{}") and not CHINESE.search(en) for zh, en in ENGLISH.items())


def test_words_of_the_user_are_never_translated():
    mine = {"title": "标题", "text": "位置没变", "name": "源流", "label": "名字", "original_name": "时间"}
    assert translate(mine) == mine


def test_page_and_backend_use_the_same_words():
    page = (BACKEND.parent / "frontend" / "src" / "dwelling.ts").read_text(encoding="utf-8")
    assert f't("位置没变", "{ENGLISH["位置没变"]}")' in page  # 网页靠这句话分出“位置没变”的


def test_language_only_changes_the_reply(tmp_path):
    client = TestClient(create_app(tmp_path / "dwellings"), base_url="http://127.0.0.1:8777")
    en = {"X-Language": "en"}
    with open(make_classroom(tmp_path / "a.glb"), "rb") as f:
        made = client.post("/api/dwellings", data={"name": "源流"}, files={"model": ("a.glb", f)}, headers=en).json()
    url = "/api/dwellings/" + made["id"]
    data = {"kind": "point", "position": [1, 1, 1], "radius": 0, "model_version": "v001"}
    client.post(url + "/memories", data={"data": json.dumps({"title": "标题", "text": "位置没变", "place": data})}, headers=en)
    changed = make_classroom(tmp_path / "b.glb", {"课桌1": {"move": (0, 0, 0.6)}})
    with open(changed, "rb") as f:
        assert client.post(url + "/model", files={"model": ("b.glb", f)}, headers=en).status_code == 200
    zh_view, en_view = client.get(url).json(), client.get(url, headers=en).json()
    assert zh_view["places"][0]["match"]["reasons"] == ["坐标没变"]
    assert en_view["places"][0]["match"]["reasons"] == ["same coordinates"]
    assert en_view["dwelling"]["name"] == "源流" and en_view["memories"][0]["text"] == "位置没变"
    bad = {"data": {"data": "?"}}
    assert client.put(url + "/name", **bad).json()["error"].startswith("网页发来")
    assert client.put(url + "/name", **bad, headers=en).json()["error"].startswith("The request")
