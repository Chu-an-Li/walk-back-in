"""追洄：给物体编号（Blender 插件，只有这一个文件，可以直接发给建模的人）。

安装：Blender 里 编辑 > 偏好设置 > 插件 > 右上角小箭头 > 从磁盘安装，选这个文件。
使用：3D 视图里按 N，点“追洄”这一页。

- “给物体编号”只在物体上写一个自定义属性 palace_id，不改形状和材质。
  编号跟着原文件走，以后一直修改同一份文件就行。
- “导出给网页”另开一个 Blender，在临时副本上把花纹和玻璃换成网页认识的
  写法，再导出 GLB。正在编辑的文件不会变。

编号的规则：
- 已经有编号的物体不改，改名、移动、改形状都没关系。
- 复制物体会连编号一起复制。插件同时记下编号时的物体名称 (palace_id_name)：
  名称还对得上的是原来的，其他是复制品，换新编号。
- 分不清谁是原来的，就都不动，让人来选。

Walk Back In: gives every object a permanent ID and exports a GLB for the web app.

Install: Edit > Preferences > Add-ons > small arrow at the top right > Install from Disk,
then choose this file. Use: press N in the 3D view and open the “Walk Back In” tab.
The language follows Blender and can be changed in the add-on's preferences.
"""

import json
import math
import os
import subprocess
import sys
import tempfile
import uuid
from collections import defaultdict
from pathlib import Path

import bpy

bl_info = {
    "name": "Walk Back In · 追洄",
    "description": "Permanent object IDs and GLB export. 给物体写入固定编号，并导出网页用的 GLB",
    "author": "Walk Back In",
    "version": (1, 2, 1),
    "blender": (4, 2, 0),
    "location": "3D View > Sidebar (N) > Walk Back In / 追洄",
    "category": "Object",
}

# 这两个名字已经写在以前编过号的模型和记忆里，改了就认不出旧编号，所以一直不变
ID, NAME = "palace_id", "palace_id_name"
# 除了网格，曲线和文字导出 GLB 后也会变成网格，所以一起写
KINDS = {"MESH", "CURVE", "SURFACE", "FONT", "META"}
# 玻璃有多实：0 完全看不见，1 完全不透明
GLASS_ALPHA = 0.18


# ---------- 语言 ----------

def chinese():
    """面板用不用中文。默认跟着 Blender 的语言，也可以在插件的偏好设置里选。"""
    addon = bpy.context.preferences.addons.get(__name__)
    chosen = addon.preferences.language if addon and addon.preferences else "AUTO"
    return chosen == "ZH" or chosen == "AUTO" and bpy.app.translations.locale.startswith("zh")


def t(zh, en):
    return zh if chinese() else en


def num(n, one, many=None):
    """英文的单数和复数。"""
    return f"{n} {one if n == 1 else many or one + 's'}"


# ---------- 编号 ----------

def has_id(obj):
    return isinstance(obj.get(ID), str) and bool(obj[ID].strip())


def new_id(obj):
    obj[ID] = str(uuid.uuid4())
    obj[NAME] = obj.name


def look():
    """看看现在的情况，什么都不改。返回 (能编号的物体, 还没编号的, 编号相同的几组)。"""
    objects = [o for o in bpy.data.objects if o.type in KINDS and not o.library and not o.override_library]
    groups = defaultdict(list)
    for obj in objects:
        if has_id(obj):
            groups[obj[ID]].append(obj)
    return objects, [o for o in objects if not has_id(o)], [g for g in groups.values() if len(g) > 1]


def give_ids():
    """写入和检查 ID。返回 (统计, 拿不准的说明)。"""
    stats = {"物体总数": 0, "新写入 ID": 0, "原来就有 ID": 0, "复制品换了新 ID": 0}
    unsure = []
    groups = defaultdict(list)

    for obj in bpy.data.objects:
        if obj.type not in KINDS:
            continue
        stats["物体总数"] += 1
        if obj.library or obj.override_library:
            unsure.append(f"“{obj.name}”是从别的文件链接来的，脚本没有改它。")
        elif has_id(obj):
            stats["原来就有 ID"] += 1
            groups[obj[ID]].append(obj)
        else:
            new_id(obj)
            stats["新写入 ID"] += 1

    for palace_id, same in groups.items():
        originals = [o for o in same if o.get(NAME) == o.name]
        if len(same) == 1:
            obj = same[0]
            if NAME in obj and not originals:
                unsure.append(
                    f"“{obj[NAME]}”现在叫“{obj.name}”。如果只是改了名，没有问题；"
                    f"如果它其实是复制品（原来的已删），请删掉它的 {ID} 属性再运行一次。"
                )
            obj[NAME] = obj.name
        elif len(originals) == 1:
            for obj in same:
                if obj is not originals[0]:
                    new_id(obj)
                    stats["复制品换了新 ID"] += 1
        else:
            names = "、".join(o.name for o in same)
            unsure.append(
                f"这些物体的 ID 相同，分不清谁是原来的，没有改动：{names}。"
                f"请在复制品的“物体属性 > 自定义属性”里删掉 {ID}，再运行一次。"
            )
    return stats, unsure


# ---------- 换成网页认识的材质（只用在导出的副本上） ----------

def color_source(material):
    """材质的颜色是不是算出来的（砖缝、水泥斑这类）。是就返回接在颜色上的插口。

    GLB 只认识普通贴图。算出来的花纹不处理的话，在网页里会变成一片白。
    """
    if not material or not material.node_tree:
        return None
    for node in material.node_tree.nodes:
        if node.type == "BSDF_PRINCIPLED" and node.inputs["Base Color"].is_linked:
            link = node.inputs["Base Color"].links[0]
            source = link.from_node
            if source.type == "TEX_IMAGE":
                vector = source.inputs["Vector"]
                if not vector.is_linked or vector.links[0].from_node.type == "UVMAP" or vector.links[0].from_socket.name == "UV":
                    return None  # 普通贴图，GLB 本来就支持
            return link.from_socket
    return None


def simplify_materials():
    """GLB 只认识“原理化 BSDF”材质，别的（比如自己拼的玻璃）会变成白板。

    这里换成最接近的写法：带透明的做成淡淡的透明玻璃，其他的保留颜色。
    只影响导出的 GLB。返回换掉的材质名。
    """
    clear = {"BSDF_TRANSPARENT", "BSDF_GLASS", "BSDF_REFRACTION"}
    changed = []
    for material in bpy.data.materials:
        tree = material.node_tree
        if not material.users or not tree or any(n.type == "BSDF_PRINCIPLED" for n in tree.nodes):
            continue
        output = next((n for n in tree.nodes if n.type == "OUTPUT_MATERIAL"), None)
        shaders = [n for n in tree.nodes if (n.type.startswith("BSDF_") or n.type == "EMISSION") and "Color" in n.inputs]
        if not output or not shaders:
            continue
        glass = next((n for n in shaders if n.type in clear), None)
        color = (glass or shaders[0]).inputs["Color"]
        plain = tree.nodes.new("ShaderNodeBsdfPrincipled")
        plain.inputs["Base Color"].default_value = color.default_value
        if color.is_linked:
            tree.links.new(color.links[0].from_socket, plain.inputs["Base Color"])
        if glass:
            plain.inputs["Alpha"].default_value = GLASS_ALPHA
            plain.inputs["Roughness"].default_value = 0.05
        tree.links.new(plain.outputs[0], output.inputs["Surface"])
        changed.append(material.name)
    return changed


def has_thin_lines(material):
    """花纹里会不会有细线。只有噪点、渐变这类柔和的才算没有，拿不准的都算有。"""
    source = color_source(material)
    seen, todo = set(), [source.node] if source else []
    while todo:  # 从颜色往回找，只看真正影响颜色的节点
        node = todo.pop()
        if node in seen:
            continue
        seen.add(node)
        if node.type == "GROUP" or node.type.startswith("TEX_") and node.type not in ("TEX_NOISE", "TEX_GRADIENT", "TEX_COORD"):
            return True
        todo += [link.from_node for socket in node.inputs for link in socket.links]
    return False


def picture_size(obj):
    """贴图要多少像素，才能让每米约有 300 个。按表面的面积算：一整间屋子的墙，比它最长的一边大得多。"""
    layer, real, flat = obj.data.uv_layers.active.uv, 0, 0
    for face in obj.data.polygons:
        corners = [layer[i].vector for i in face.loop_indices]
        flat += abs(sum(a.x * b.y - b.x * a.y for a, b in zip(corners, corners[1:] + corners[:1]))) / 2
        real += face.area
    real *= abs(obj.matrix_world.determinant()) ** (2 / 3)  # 物体放大缩小过
    pixels = 300 * math.sqrt(real / flat) if flat else 256
    return min(2048, max(128, math.ceil(pixels / 128) * 128))


def bake_patterns():
    """把算出来的花纹画成普通贴图。只影响导出的 GLB，不影响存好的 .blend。"""
    window, home = bpy.context.window, bpy.context.scene
    todo = [o for o in home.objects if o.type == "MESH" and o.visible_get()
            and any(color_source(slot.material) for slot in o.material_slots)]
    # 每个物体单独放进一个空场景里画。在原来的场景里，每一步 Blender 都要把所有物体重算一遍，很慢
    scene = bpy.data.scenes.new("bake")
    window.scene = scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.use_adaptive_sampling = scene.cycles.use_denoising = False
    scene.render.bake.margin = 8
    done = []
    for obj in todo:
        obj.hide_render = False
        scene.collection.objects.link(obj)
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        layer = obj.data.uv_layers.new(name="web_bake", do_init=False)
        obj.data.uv_layers.active = layer
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.005)
        bpy.ops.object.mode_set(mode="OBJECT")

        pixels = picture_size(obj)
        # 有砖缝这类细线的，每个像素取 16 个点再平均。只取一个点的话，比像素还细的砖缝会时有时无，
        # 几块小砖看起来就连成一大块。只有柔和斑纹的取一个点就够，快很多
        scene.cycles.samples = 16 if any(has_thin_lines(slot.material) for slot in obj.material_slots) else 1
        image = bpy.data.images.new(f"{obj.name}_花纹", pixels, pixels)
        plans = []
        for slot in obj.material_slots:
            if not slot.material:
                slot.material = bpy.data.materials.new("空")
            material = slot.material = slot.material.copy()
            tree = material.node_tree
            uv = tree.nodes.new("ShaderNodeUVMap")
            uv.uv_map = "web_bake"
            picture = tree.nodes.new("ShaderNodeTexImage")
            picture.image = image
            tree.links.new(uv.outputs[0], picture.inputs["Vector"])
            tree.nodes.active = picture  # Blender 会把结果画到“当前选中的图片”上
            source = color_source(material)
            if source:
                # 临时让物体自己发出这个颜色的光，画出来就是不带阴影的原色
                output = next(n for n in tree.nodes if n.type == "OUTPUT_MATERIAL")
                before = output.inputs["Surface"].links[0].from_socket
                glow = tree.nodes.new("ShaderNodeEmission")
                tree.links.new(source, glow.inputs["Color"])
                tree.links.new(glow.outputs[0], output.inputs["Surface"])
                plans.append((tree, picture, output, before, glow))
        bpy.ops.object.bake(type="EMIT", uv_layer="web_bake")
        for tree, picture, output, before, glow in plans:
            tree.links.new(before, output.inputs["Surface"])
            tree.nodes.remove(glow)
            tree.links.new(picture.outputs["Color"], before.node.inputs["Base Color"])
        image.pack()
        scene.collection.objects.unlink(obj)
        done.append(obj.name)
    window.scene = home
    bpy.data.scenes.remove(scene)
    return done


def export_glb(path):
    """把当前文件导出成 GLB。会改动当前文件里的材质，所以只能在副本上用。返回做了什么。"""
    simplified = simplify_materials()
    baked = bake_patterns()
    hidden = [o.name for o in bpy.context.scene.objects if o.type in KINDS and not o.visible_get()]
    bpy.ops.export_scene.gltf(
        filepath=str(path), export_format="GLB",
        export_extras=True,       # 带上自定义属性，也就是 palace_id
        export_apply=True,        # 应用修改器，网页里看到的才和 Blender 一样
        export_yup=True, use_visible=True,
        export_cameras=False, export_lights=False, export_animations=False,
    )
    return {"simplified": simplified, "baked": baked, "hidden": hidden}


def web_path():
    """网页用的 GLB 放在 .blend 旁边。"""
    source = Path(bpy.data.filepath)
    return source.with_name(source.stem + t("_网页用", "_web") + ".glb")


# ---------- 界面 ----------

message = []  # 面板下面显示的几行字
renamed = {}  # 这次发现改过名的物体：现在的名字 -> 编号时的名字
job = None    # 正在进行的导出


def say(*lines):
    message[:] = lines
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


class WALKBACK_OT_number(bpy.types.Operator):
    bl_idname = "walkback.number"
    bl_label = "Number objects"
    words = ("给物体编号", "Number objects",
             "只写入编号，不改形状和材质。已经有的编号不变",
             "Only writes IDs. Shapes and materials don't change, and existing IDs stay the same")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        objects, _, _ = look()
        before = {o.name: (o[ID], o[NAME]) for o in objects if has_id(o) and NAME in o and o[NAME] != o.name}
        stats, _ = give_ids()
        unclear = {o.name for group in look()[2] for o in group}
        renamed.clear()
        # 名字变了但编号没变的，列出来给人看一眼。换了新编号的复制品不算
        renamed.update({name: old for name, (number, old) in before.items()
                        if name not in unclear and bpy.data.objects[name][ID] == number})
        added, copies = stats["新写入 ID"], stats["复制品换了新 ID"]
        lines = [t(f"新编号 {added} 个，原来的 {stats['原来就有 ID'] - copies} 个没有变。", f"{added} new, {stats['原来就有 ID'] - copies} existing unchanged.")]
        if copies:
            lines.append(t(f"有 {copies} 个复制品，换了新编号。", f"{num(copies, 'copy', 'copies')} got a new ID."))
        lines.append(t("请按 Ctrl+S 保存，编号才会留在文件里。", "Press Ctrl+S to keep the IDs in the file."))
        say(*lines)
        self.report({"INFO"}, lines[0])
        return {"FINISHED"}


class WALKBACK_OT_original(bpy.types.Operator):
    bl_idname = "walkback.original"
    bl_label = "This is the original"
    words = ("这个是原来的", "This is the original",
             "它保留原来的编号，其他几个换新编号",
             "It keeps the ID. The others get new ones")
    bl_options = {"REGISTER", "UNDO"}
    name: bpy.props.StringProperty()

    def execute(self, context):
        keep = bpy.data.objects[self.name]
        for group in look()[2]:
            if keep in group:
                for obj in group:
                    if obj is not keep:
                        new_id(obj)
        keep[NAME] = keep.name
        say(t(f"“{keep.name}”保留原来的编号。", f"“{keep.name}” keeps its ID."), t("请按 Ctrl+S 保存。", "Press Ctrl+S to save."))
        return {"FINISHED"}


class WALKBACK_OT_fresh(bpy.types.Operator):
    bl_idname = "walkback.fresh"
    bl_label = "It's a new object"
    words = ("其实是新物体", "It's a new object",
             "它其实是复制出来的新物体，不是原来那个改了名",
             "It is a copy, not the old object with a new name")
    bl_options = {"REGISTER", "UNDO"}
    name: bpy.props.StringProperty()

    def execute(self, context):
        new_id(bpy.data.objects[self.name])
        renamed.pop(self.name, None)
        say(t(f"“{self.name}”换了新编号。", f"“{self.name}” got a new ID."), t("请按 Ctrl+S 保存。", "Press Ctrl+S to save."))
        return {"FINISHED"}


class WALKBACK_OT_find(bpy.types.Operator):
    bl_idname = "walkback.find"
    bl_label = "Show this object"
    words = ("看看是哪个", "Show this object",
             "选中并框住这个物体",
             "Select this object and frame it in the view")
    name: bpy.props.StringProperty()

    def execute(self, context):
        obj = context.view_layer.objects.get(self.name)
        if not obj or not obj.visible_get():
            self.report({"WARNING"}, t("这个物体现在是隐藏的。", "This object is hidden right now."))
            return {"CANCELLED"}
        for other in context.selected_objects:
            other.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        if context.mode == "OBJECT" and context.region:
            region = next((r for r in context.area.regions if r.type == "WINDOW"), None)
            if region:
                with context.temp_override(region=region):
                    bpy.ops.view3d.view_selected()
        return {"FINISHED"}


class WALKBACK_OT_export(bpy.types.Operator):
    bl_idname = "walkback.export"
    bl_label = "Export for the web"
    words = ("导出给网页", "Export for the web",
             "在旁边另存一份网页用的 GLB。正在编辑的文件不会变",
             "Saves a GLB for the web app next to this file. The file you are editing doesn't change")

    def execute(self, context):
        global job
        objects, missing, same = look()
        problem = (
            t("没有可以导出的物体。", "There are no objects to export.") if not objects else
            t(f"还有 {len(missing)} 个物体没有编号，请先点“给物体编号”。", f"{num(len(missing), 'object')} without an ID. Click “Number objects” first.") if missing else
            t("有几个物体编号相同，请先选出哪个是原来的。", "Some objects share an ID. First choose the original.") if same else
            t("请先按 Ctrl+S 保存。这样网页里的编号才和文件里的一样。", "Press Ctrl+S first, so the exported IDs match the file.") if bpy.data.is_dirty or not bpy.data.filepath else
            t("上一次导出还没有结束。", "The last export is still running.") if job else "")
        if problem:
            say(problem)
            self.report({"WARNING"}, problem)
            return {"CANCELLED"}
        folder = tempfile.TemporaryDirectory(prefix="walkback_")
        copy = Path(folder.name) / "copy.blend"
        # copy=True：正在编辑的还是原来的文件；贴图路径会自动改对
        bpy.ops.wm.save_as_mainfile(filepath=str(copy), copy=True)
        log = open(Path(folder.name) / "log.txt", "w+", encoding="utf-8", errors="replace")
        process = subprocess.Popen(
            [bpy.app.binary_path, "--background", "--factory-startup", "--disable-autoexec", str(copy),
             "--python-exit-code", "1", "--python", str(Path(__file__).resolve()), "--", "--export", str(web_path())],
            stdout=log, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONUTF8": "1"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        job = {"process": process, "log": log, "folder": folder, "target": web_path()}
        say(t("正在导出，可以继续做别的事……", "Exporting. You can keep working…"))
        bpy.app.timers.register(wait_for_export, first_interval=0.5)
        return {"FINISHED"}


def wait_for_export():
    """每半秒看一次导出好了没有。"""
    global job
    if job["process"].poll() is None:
        return 0.5
    job["log"].seek(0)
    text = job["log"].read()
    job["log"].close()
    result = next((json.loads(line[7:]) for line in text.splitlines() if line.startswith("RESULT ")), None)
    if job["process"].returncode or not result:
        problem = next((line for line in reversed(text.splitlines()) if "Error" in line), t("没有说明原因", "No reason was given"))
        say(t("导出没有成功，原来的文件没有变。", "Export failed. Your files are unchanged."), problem[:200])
        print(text)
    else:
        lines = [t(f"导出好了：{job['target'].name}", f"Exported: {job['target'].name}"), t("它在 .blend 文件旁边，上传到网页就行。", "It is next to the .blend. Choose it in the web app.")]
        if result["baked"]:
            lines.append(t(f"{len(result['baked'])} 个物体的花纹画成了贴图。", f"Patterns turned into images: {num(len(result['baked']), 'object')}."))
        if result["simplified"]:
            lines.append(t("换了写法的材质：" + "、".join(result["simplified"][:5]), "Simplified materials: " + ", ".join(result["simplified"][:5])))
        if result["hidden"]:
            lines.append(t(f"{len(result['hidden'])} 个隐藏的物体没有导出。", f"Hidden, not exported: {num(len(result['hidden']), 'object')}."))
        say(*lines)
    job["folder"].cleanup()
    job = None
    return None


class WALKBACK_PT_panel(bpy.types.Panel):
    bl_label = "Walk Back In"
    bl_idname = "WALKBACK_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Walk Back In"

    def draw(self, context):
        layout = self.layout
        objects, missing, same = look()
        layout.label(text=t(f"{len(objects)} 个物体，{len(missing)} 个还没有编号", f"{num(len(objects), 'object')}, {len(missing)} without an ID"))
        layout.operator("walkback.number", icon="LINENUMBERS_ON")

        for group in same:
            box = layout.box()
            box.label(text=t("编号相同，哪个是原来的？", "Same ID. Which is the original?"), icon="QUESTION")
            for obj in group[:10]:
                row = box.row(align=True)
                row.operator("walkback.find", text=obj.name, icon="VIEWZOOM").name = obj.name
                row.operator("walkback.original", text=t("这个是原来的", "This one")).name = obj.name
        for now, before in list(renamed.items())[:10]:
            if now not in bpy.data.objects:
                continue
            box = layout.box()
            box.label(text=t(f"“{before}”现在叫“{now}”，编号没变", f"“{before}” is now “{now}”, same ID"))
            row = box.row(align=True)
            row.operator("walkback.find", text=t("看看", "Show"), icon="VIEWZOOM").name = now
            row.operator("walkback.fresh").name = now

        layout.separator()
        row = layout.row()
        row.enabled = job is None
        row.operator("walkback.export", icon="EXPORT")
        if message:
            box = layout.box().column(align=True)
            for line in message:
                box.label(text=line)


def redraw_words(self=None, context=None):
    """换了语言：重新注册一次，按钮、说明和侧边栏的名字才会跟着变。"""
    def later():
        remove_buttons()
        add_buttons()
    bpy.app.timers.register(later, first_interval=0.01)  # 不能在画面板的时候换


class WALKBACK_preferences(bpy.types.AddonPreferences):
    bl_idname = __name__
    language: bpy.props.EnumProperty(name="Language / 语言", update=redraw_words, items=[
        ("AUTO", "Same as Blender / 跟随 Blender", ""), ("ZH", "中文", ""), ("EN", "English", "")])

    def draw(self, context):
        self.layout.prop(self, "language")


OPERATORS = (WALKBACK_OT_number, WALKBACK_OT_original, WALKBACK_OT_fresh, WALKBACK_OT_find, WALKBACK_OT_export)


def add_buttons():
    for item in OPERATORS:
        zh_name, en_name, zh_about, en_about = item.words
        item.bl_label, item.bl_description = t(zh_name, en_name), t(zh_about, en_about)
        bpy.utils.register_class(item)
    WALKBACK_PT_panel.bl_label = WALKBACK_PT_panel.bl_category = t("追洄", "Walk Back In")
    bpy.utils.register_class(WALKBACK_PT_panel)


def remove_buttons():
    bpy.utils.unregister_class(WALKBACK_PT_panel)
    for item in reversed(OPERATORS):
        bpy.utils.unregister_class(item)


def register():
    bpy.utils.register_class(WALKBACK_preferences)
    add_buttons()


def unregister():
    remove_buttons()
    bpy.utils.unregister_class(WALKBACK_preferences)


if __name__ == "__main__" and "--export" in sys.argv:
    # “导出给网页”另开的那个 Blender 会走到这里，打开的是临时副本
    target = Path(sys.argv[sys.argv.index("--export") + 1])
    temporary = target.with_name(target.stem + "_正在导出.glb")
    try:
        done = export_glb(temporary)
        os.replace(temporary, target)  # 全部写好才换上去，中途出错不会弄坏上一次的
    finally:
        temporary.unlink(missing_ok=True)
    print("RESULT " + json.dumps(done), flush=True)
