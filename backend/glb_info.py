"""读懂 GLB 模型文件（只读，不修改模型）。

GLB 文件 = 文件头 + 一段 JSON（写着有哪些物体） + 一段二进制（顶点、贴图）。
这里只用 Python 自带的库，所以 Blender 里的脚本也能直接用它。

物体用 glTF 的“节点索引”(node index) 来认，不用名称：
three.js 会改动重名物体的名字，而索引前后端是一样的。
"""

import json
import struct
from collections import Counter
from pathlib import Path

# 网页能处理的扩展功能。模型“必须”用到别的扩展时，直接说明打不开。
SUPPORTED_EXTENSIONS = {
    "KHR_draco_mesh_compression",
    "KHR_lights_punctual",
    "KHR_materials_anisotropy",
    "KHR_materials_clearcoat",
    "KHR_materials_dispersion",
    "KHR_materials_emissive_strength",
    "KHR_materials_ior",
    "KHR_materials_iridescence",
    "KHR_materials_sheen",
    "KHR_materials_specular",
    "KHR_materials_transmission",
    "KHR_materials_unlit",
    "KHR_materials_volume",
    "KHR_mesh_quantization",
    "KHR_texture_transform",
    "EXT_meshopt_compression",
    "EXT_texture_avif",
    "EXT_texture_webp",
}

# 超过这些数字时提醒“网页可能会卡”，可以自己调
MANY_TRIANGLES = 2_000_000
MANY_OBJECTS = 3_000
BIG_FILE_BYTES = 200 * 1024 * 1024


class GlbError(ValueError):
    """模型有问题。错误文字会直接显示给用户看。"""


# ---------- 4x4 矩阵（glTF 按列存放，一共 16 个数） ----------

IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def multiply(a, b):
    """矩阵相乘 a × b。"""
    return [
        sum(a[k * 4 + row] * b[col * 4 + k] for k in range(4))
        for col in range(4)
        for row in range(4)
    ]


def transform_point(m, p):
    x, y, z = p
    return [m[i] * x + m[4 + i] * y + m[8 + i] * z + m[12 + i] for i in range(3)]


def local_matrix(node):
    """把一个节点的 移动/旋转/缩放 合成一个矩阵。"""
    if "matrix" in node:
        return list(node["matrix"])
    tx, ty, tz = node.get("translation", [0, 0, 0])
    x, y, z, w = node.get("rotation", [0, 0, 0, 1])
    sx, sy, sz = node.get("scale", [1, 1, 1])
    return [
        (1 - 2 * (y * y + z * z)) * sx, 2 * (x * y + z * w) * sx, 2 * (x * z - y * w) * sx, 0,
        2 * (x * y - z * w) * sy, (1 - 2 * (x * x + z * z)) * sy, 2 * (y * z + x * w) * sy, 0,
        2 * (x * z + y * w) * sz, 2 * (y * z - x * w) * sz, (1 - 2 * (x * x + y * y)) * sz, 0,
        tx, ty, tz, 1,
    ]


# ---------- 读文件 ----------

def read_glb_json(path):
    """取出 GLB 里的 JSON，并检查文件是否完整。"""
    path = Path(path)
    size = path.stat().st_size
    with open(path, "rb") as f:
        header = f.read(20)
        if len(header) < 20 or header[:4] != b"glTF":
            raise GlbError("这不是 GLB 文件。如果是 .blend，请先从 Blender 导出 GLB。")
        version, total, json_length = struct.unpack("<III", header[4:16])
        if version != 2:
            raise GlbError(f"这个 GLB 是第 {version} 版格式，程序只支持第 2 版。")
        if total > size:
            raise GlbError("GLB 文件不完整，可能没有复制完或导出中断了。")
        if header[16:20] != b"JSON" or 20 + json_length > size:
            raise GlbError("GLB 文件开头损坏，读不出物体列表。")
        try:
            return json.loads(f.read(json_length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise GlbError("GLB 文件里的物体列表损坏，读不出来。") from error


def mesh_summary(gltf, mesh_index):
    """一个网格的三角形数、材质名、最小角和最大角（物体自己的坐标）。"""
    accessors = gltf.get("accessors", [])
    materials = gltf.get("materials", [])
    triangles, names, lows, highs = 0, [], [], []
    for primitive in gltf["meshes"][mesh_index]["primitives"]:
        position = accessors[primitive["attributes"]["POSITION"]]
        count = accessors[primitive["indices"]]["count"] if "indices" in primitive else position["count"]
        mode = primitive.get("mode", 4)  # 4=三角形，5/6=三角形带/扇，其余是点和线
        if mode == 4:
            triangles += count // 3
        elif mode in (5, 6):
            triangles += max(0, count - 2)
        if "min" in position and "max" in position:
            # 压缩过的坐标可能是整数，要换算回小数
            divide = {5120: 127, 5121: 255, 5122: 32767, 5123: 65535}
            scale = divide.get(position["componentType"], 1) if position.get("normalized") else 1
            lows.append([v / scale for v in position["min"]])
            highs.append([v / scale for v in position["max"]])
        if "material" in primitive:
            index = primitive["material"]
            names.append(materials[index].get("name", f"材质{index}"))
    low = [min(v) for v in zip(*lows)] if lows else None
    high = [max(v) for v in zip(*highs)] if highs else None
    return {"triangles": triangles, "materials": names, "low": low, "high": high}


def list_objects(gltf, full=False):
    """列出场景里所有带网格的物体。坐标单位是米，Y 轴朝上。full 会多带上更新模型时要用的数据。"""
    nodes = gltf.get("nodes", [])
    scenes = gltf.get("scenes", [])
    if scenes:
        roots = scenes[gltf.get("scene", 0)].get("nodes", [])
    else:
        children = {c for n in nodes for c in n.get("children", [])}
        roots = [i for i in range(len(nodes)) if i not in children]

    meshes = {}
    objects = []
    seen = set()
    # 用一个“待办列表”从上往下走，不用递归，层级很深也不怕
    todo = [(index, IDENTITY, []) for index in reversed(roots)]
    while todo:
        index, parent_matrix, parent_path = todo.pop()
        if index in seen:
            raise GlbError("模型的层级关系有循环，无法打开。")
        seen.add(index)
        node = nodes[index]
        world = multiply(parent_matrix, local_matrix(node))
        name = node.get("name", "")
        path = parent_path + [name or f"节点{index}"]
        todo += [(child, world, path) for child in reversed(node.get("children", []))]
        if "mesh" not in node:
            continue
        if node["mesh"] not in meshes:  # 很多物体共用一个网格时只算一次
            meshes[node["mesh"]] = mesh_summary(gltf, node["mesh"])
        mesh = meshes[node["mesh"]]
        low = high = None
        if mesh["low"]:
            corners = [
                transform_point(world, [mesh[a][0], mesh[b][1], mesh[c][2]])
                for a in ("low", "high") for b in ("low", "high") for c in ("low", "high")
            ]
            low = [min(v) for v in zip(*corners)]
            high = [max(v) for v in zip(*corners)]
        extras = node.get("extras")
        palace_id = extras.get("palace_id") if isinstance(extras, dict) else None
        objects.append({
            "node_index": index,
            "name": name,
            "path": path,
            "palace_id": palace_id if isinstance(palace_id, str) and palace_id else None,
            "mesh_index": node["mesh"],
            "triangles": mesh["triangles"],
            "materials": mesh["materials"],
            "box_min": low,
            "box_max": high,
        })
        if full:
            own_low, own_high = mesh["low"], mesh["high"]  # 物体自己坐标里的范围，和放到场景里的矩阵
            scale = [sum(v * v for v in world[k * 4:k * 4 + 3]) ** 0.5 for k in range(3)]
            objects[-1].update(matrix=world, own_min=own_low, own_max=own_high,
                               size=[(h - l) * s for l, h, s in zip(own_low, own_high, scale)] if own_low else None)
    return objects


def inspect(path, full=False):
    """检查一个模型，返回物体列表、统计数字和给用户看的提醒。"""
    gltf = read_glb_json(path)
    try:
        return _inspect(gltf, Path(path).stat().st_size, full)
    except (KeyError, IndexError, TypeError) as error:
        raise GlbError("GLB 文件内容有缺失，无法读出物体。请重新导出一次。") from error


def _inspect(gltf, file_size, full):
    unsupported = set(gltf.get("extensionsRequired", [])) - SUPPORTED_EXTENSIONS
    if unsupported:
        raise GlbError("模型用了网页打不开的功能：" + "、".join(sorted(unsupported)) + "。导出时请关掉它。")
    if any("uri" in b and not b["uri"].startswith("data:") for b in gltf.get("buffers", [])):
        raise GlbError("模型数据放在另外的文件里。请导出成单个 .glb 文件。")

    objects = list_objects(gltf, full)
    if not objects:
        raise GlbError("模型里没有任何可以看见的物体。")

    boxes = [o for o in objects if o["box_min"]]
    low = [min(v) for v in zip(*(o["box_min"] for o in boxes))] if boxes else [0, 0, 0]
    high = [max(v) for v in zip(*(o["box_max"] for o in boxes))] if boxes else [0, 0, 0]
    size = [h - l for l, h in zip(low, high)]
    triangles = sum(o["triangles"] for o in objects)
    names = Counter(o["name"] for o in objects)
    ids = Counter(o["palace_id"] for o in objects if o["palace_id"])
    lost_images = [
        image.get("name") or image["uri"] for image in gltf.get("images", [])
        if "uri" in image and not image["uri"].startswith("data:")
    ]

    warnings = []
    biggest = max(size)
    if biggest < 2:
        warnings.append(f"整个模型最长只有 {biggest:.2f} 米，可能太小，请检查导出单位。")
    elif biggest > 5000:
        warnings.append(f"整个模型长达 {biggest:.0f} 米，可能太大，请检查导出单位。")
    if len(objects) <= 3:
        warnings.append(f"模型里只有 {len(objects)} 个独立物体，场景可能连成一块了。建议把记忆放在“点”上。")
    if triangles > MANY_TRIANGLES:
        warnings.append(f"模型有 {triangles} 个三角面，网页可能会卡。")
    if len(objects) > MANY_OBJECTS:
        warnings.append(f"模型有 {len(objects)} 个物体，网页可能会卡。")
    if file_size > BIG_FILE_BYTES:
        warnings.append(f"文件有 {file_size / 1024 / 1024:.0f} MB，打开会比较慢。")
    if lost_images:
        warnings.append(f"有 {len(lost_images)} 张贴图不在 GLB 里，会显示不出来。")
    repeated_ids = sum(1 for count in ids.values() if count > 1)
    if repeated_ids:
        warnings.append(f"有 {repeated_ids} 个 ID 被多个物体共用。请用 Blender 脚本检查。")

    return {
        "objects": objects,
        "summary": {
            "file_size": file_size,
            "object_count": len(objects),
            "triangles": triangles,
            "with_id": sum(ids.values()),
            "repeated_ids": repeated_ids,
            "unnamed": names.get("", 0),
            "repeated_names": sum(1 for name, count in names.items() if name and count > 1),
            "box_min": low,
            "box_max": high,
            "size": size,
            "warnings": warnings,
        },
    }
