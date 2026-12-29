"""测试 Blender 插件：编号和导出。需要 Blender；没有就跳过。"""

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.glb_info import inspect, read_glb_json

ROOT = Path(__file__).resolve().parent.parent
INSTALLED = sorted(Path(os.environ.get("ProgramFiles", "")).glob("Blender Foundation/*/blender.exe"))
# 装在别的地方，就先设好环境变量 BLENDER，写上 blender.exe 的完整路径
BLENDER = Path(os.environ.get("BLENDER") or shutil.which("blender") or (INSTALLED[-1] if INSTALLED else "没有"))
pytestmark = pytest.mark.skipif(not BLENDER.exists(), reason="没有找到 Blender")


def blender(*args, **env):
    done = subprocess.run([str(BLENDER), "--background", "--factory-startup", *map(str, args)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=100, env={**os.environ, **env})
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def script(tmp_path, name, body):
    path = tmp_path / name
    path.write_text("import bpy\n" + body, encoding="utf-8")
    return path


def ids(glb):
    return {o["name"]: o["palace_id"] for o in inspect(glb)["objects"]}


# ---------- 建模的人自己用的插件 ----------

ADDON = ROOT / "blender_addon" / "walk_back_in_ids.py"
START = f"""
import importlib.util, time
spec = importlib.util.spec_from_file_location("walk_back_in_ids", {str(ADDON)!r})
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
tool.register()
def copy(name):
    new = bpy.data.objects[name].copy()
    bpy.context.scene.collection.objects.link(new)
    return new
def save(path):
    bpy.ops.wm.save_as_mainfile(filepath=path)
def export():
    assert bpy.ops.walkback.export() == {{"FINISHED"}}, tool.message
    while tool.wait_for_export() is not None:
        time.sleep(0.2)
    print(tool.message)
def shape():
    return [(o.name, [tuple(v.co) for v in o.data.vertices], [n.type for m in o.data.materials for n in m.node_tree.nodes])
            for o in sorted(bpy.data.objects, key=lambda o: o.name)]
"""


def test_addon_keeps_numbers_in_the_original_file(tmp_path):
    """同一份原文件：编号、保存、导出、继续修改、再编号、再导出。"""
    source, glb = tmp_path / "学校.blend", tmp_path / "学校_web.glb"
    blender("--python-exit-code", 1, "--python", script(tmp_path, "one.py", START + f"""
bpy.ops.wm.read_factory_settings(use_empty=True)
for i, name in enumerate(["Desk", "Lamp", "Wall", "Cup"]):
    bpy.ops.mesh.primitive_cube_add(location=(i * 3, 0, 0))
    bpy.context.object.name = name
m = bpy.data.materials.new("Tile"); m.use_nodes = True; t = m.node_tree
b = t.nodes.new("ShaderNodeTexBrick")
t.links.new(b.outputs["Color"], next(n for n in t.nodes if n.type == "BSDF_PRINCIPLED").inputs["Base Color"])
bpy.data.objects["Wall"].data.materials.append(m)
before = shape()
save({str(source)!r})
assert bpy.ops.walkback.export() == {{"CANCELLED"}}  # 还没编号，不让导出
bpy.ops.walkback.number()
save({str(source)!r})
export()
assert shape() == before and bpy.data.filepath == {str(source)!r}  # 形状、材质、打开的文件都没变
"""))
    first = ids(glb)
    assert len(set(first.values())) == 4 and all(first.values())
    assert "baseColorTexture" in str(read_glb_json(glb)["materials"])

    blender(source, "--python-exit-code", 1, "--python", script(tmp_path, "two.py", START + f"""
bpy.data.objects["Desk"].location.y = 9
copy("Desk")                               # 认得出的复制品
bpy.data.objects["Lamp"].name = "BigLamp"
copy("BigLamp")                            # 分不清的复制品
bpy.data.objects["Cup"].name = "Mug"       # 只是改名
bpy.ops.mesh.primitive_cube_add(location=(0, 9, 0)); bpy.context.object.name = "New"
bpy.ops.walkback.number()
assert tool.renamed == {{"Mug": "Cup"}}, tool.renamed
assert [sorted(o.name for o in g) for g in tool.look()[2]] == [["BigLamp", "BigLamp.001"]]
save({str(source)!r})
assert bpy.ops.walkback.export() == {{"CANCELLED"}}  # 还有分不清的，不让导出
bpy.ops.walkback.original(name="BigLamp")
save({str(source)!r})
export()
"""))
    second = ids(glb)
    assert (second["Desk"], second["BigLamp"], second["Wall"], second["Mug"]) == tuple(first[n] for n in ("Desk", "Lamp", "Wall", "Cup"))
    assert len(set(second.values())) == 7 and all(second.values())
    assert [p.name for p in tmp_path.glob("*.glb")] == [glb.name]  # 没有留下半成品


def test_glass_and_patterns(tmp_path):
    """自己拼的玻璃导出后要透明，不能变成白板；算出来的砖纹变成贴图；.blend 里的材质不变。"""
    source, glb = tmp_path / "窗.blend", tmp_path / "窗_web.glb"
    blender("--python-exit-code", 1, "--python", script(tmp_path, "glass.py", START + f"""
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_plane_add(size=1)
m = bpy.data.materials.new("Glass"); m.use_nodes = True; t = m.node_tree; t.nodes.clear()
a, b, mix, out = (t.nodes.new(k) for k in ("ShaderNodeBsdfTransparent", "ShaderNodeBsdfGlossy", "ShaderNodeMixShader", "ShaderNodeOutputMaterial"))
t.links.new(a.outputs[0], mix.inputs[1]); t.links.new(b.outputs[0], mix.inputs[2]); t.links.new(mix.outputs[0], out.inputs["Surface"])
bpy.context.object.data.materials.append(m)
bpy.ops.mesh.primitive_plane_add(size=1, location=(2, 0, 0))
m = bpy.data.materials.new("Tile"); m.use_nodes = True; t = m.node_tree
b = t.nodes.new("ShaderNodeTexBrick")
t.links.new(b.outputs["Color"], next(n for n in t.nodes if n.type == "BSDF_PRINCIPLED").inputs["Base Color"])
bpy.context.object.data.materials.append(m)
bpy.ops.walkback.number()
save({str(source)!r})
before = shape()
export()
assert shape() == before and not [i for i in bpy.data.images if i.type != "RENDER_RESULT"]
"""))
    gltf = read_glb_json(glb)
    materials = {m["name"].split(".")[0]: m for m in gltf["materials"]}
    assert materials["Glass"]["alphaMode"] == "BLEND" and 0 < materials["Glass"]["pbrMetallicRoughness"]["baseColorFactor"][3] < 0.5
    assert "baseColorTexture" in str([m for n, m in materials.items() if n != "Glass"]) and len(gltf["images"]) == 1


def test_addon_speaks_both_languages(tmp_path):
    """真的装一次插件（装在临时文件夹里），换语言后按钮、侧边栏和文件名都跟着变。"""
    blender("--python-exit-code", 1, "--python", script(tmp_path, "words.py", f"""
import sys
assert bpy.utils.user_resource("SCRIPTS").startswith({str(tmp_path)!r})
bpy.ops.preferences.addon_install(filepath={str(ADDON)!r})
bpy.ops.preferences.addon_enable(module="walk_back_in_ids")
tool = sys.modules["walk_back_in_ids"]
choice = bpy.context.preferences.addons["walk_back_in_ids"].preferences
save = bpy.ops.wm.save_as_mainfile(filepath={str(tmp_path / "a.blend")!r})
def now():
    tool.remove_buttons(); tool.add_buttons()  # 平时由 redraw_words 稍后来做
    bpy.ops.walkback.number()
    return bpy.types.WALKBACK_PT_panel.bl_category, bpy.types.WALKBACK_OT_export.bl_label, tool.web_path().name, tool.message[0]
assert now()[:3] == ("Walk Back In", "Export for the web", "a_web.glb"), now()
assert tool.message[0] == "1 new, 0 existing unchanged.", tool.message
choice.language = "ZH"
assert now() == ("追洄", "导出给网页", "a_网页用.glb", "新编号 0 个，原来的 1 个没有变。"), now()
bpy.ops.preferences.addon_disable(module="walk_back_in_ids")
"""), BLENDER_USER_SCRIPTS=str(tmp_path / "scripts"))


def test_thin_lines_stay_on_a_whole_room(tmp_path):
    """一间屋子四面都贴小瓷砖，砖缝只有 3 毫米：贴图里每条砖缝都要在，不能连成一大块。"""
    source, glb = tmp_path / "厨房.blend", tmp_path / "厨房_web.glb"
    blender("--python-exit-code", 1, "--python", script(tmp_path, "room.py", START + f"""
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, 1.4))
bpy.context.object.scale = (3.2, 2.8, 2.8)
bpy.ops.object.transform_apply(location=False)
m = bpy.data.materials.new("Tile"); m.use_nodes = True; t = m.node_tree
co, sep, add, com, b = (t.nodes.new("ShaderNode" + k) for k in ("TexCoord", "SeparateXYZ", "Math", "CombineXYZ", "TexBrick"))
L = t.links.new
L(co.outputs["Object"], sep.inputs[0]); L(sep.outputs[0], add.inputs[0]); L(sep.outputs[1], add.inputs[1])
L(add.outputs[0], com.inputs[0]); L(sep.outputs[2], com.inputs[1]); L(com.outputs[0], b.inputs["Vector"])
b.offset = 0
for k, v in (("Color1", (.8, .8, .8, 1)), ("Color2", (.8, .8, .8, 1)), ("Mortar", (.05, .05, .05, 1)), ("Scale", 1), ("Mortar Size", .0015), ("Mortar Smooth", 0), ("Brick Width", .2), ("Row Height", .2)):
    b.inputs[k].default_value = v
L(b.outputs["Color"], next(n for n in t.nodes if n.type == "BSDF_PRINCIPLED").inputs["Base Color"])
bpy.context.object.data.materials.append(m)
bpy.ops.walkback.number()
save({str(source)!r})
export()
"""))
    # 读回贴图，沿每面墙走一遍，数砖缝
    blender("--python-exit-code", 1, "--python", script(tmp_path, "count.py", f"""
import numpy as np
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath={str(glb)!r})
o = next(o for o in bpy.data.objects if o.type == "MESH")
bpy.context.view_layer.objects.active = o
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.tris_convert_to_quads()  # GLB 里都是三角形，拼回一面面墙
bpy.ops.object.mode_set(mode="OBJECT")
image = next(i for i in bpy.data.images if i.size[0] and i.type != "RENDER_RESULT")
w, h = image.size
dark = np.array(image.pixels[:]).reshape(h, w, 4)[..., 0]
uv = o.data.uv_layers[-1].uv  # 插件加的那一层
walls = 0
for face in o.data.polygons:
    if abs(face.normal.z) > .5:
        continue
    walls += 1
    p = [o.data.vertices[o.data.loops[i].vertex_index].co for i in face.loop_indices]
    q = [uv[i].vector for i in face.loop_indices]
    for i in range(len(p)):  # 沿平行于边的一条线走，离边 0.1 米，正好在一排砖的中间
        a, b, c = p[i], p[(i + 1) % len(p)], p[i - 1]
        s = .1 / (c - a).length
        start, end = q[i].lerp(q[i - 1], s), q[(i + 1) % 4].lerp(q[(i + 2) % 4], s)
        line = np.array([dark[int(k.y * h), int(k.x * w)] for k in (start.lerp(end, (j + .5) / 4000) for j in range(4000))])
        low = line < line.max() - .08
        found = int((low[1:] & ~low[:-1]).sum())
        length = (b - a).length
        print("COUNT", round(length, 2), found)
        assert found >= int(length / .2) - 1, (length, found)
assert walls == 4, walls
"""))
