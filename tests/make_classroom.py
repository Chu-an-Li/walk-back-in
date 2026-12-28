"""用代码生成一间简单的教室 GLB，给自动测试用，也用来练习。

运行：python tests/make_classroom.py   会写出 examples 里的教室，中文名和英文名各两版
第二版里，有的东西移动、改名、改形状、删除、新增或复制了，有的没了编号。
每个物体还带一个 truth（真实身份），只有测试会看，用来核对匹配得对不对。

单位是米，Y 轴朝上。教室长 9 米（X）、宽 7 米（Z）、高 3 米。
"""

import json
import struct
import zlib
from pathlib import Path


def box(size, center=(0, 0, 0)):
    """一个长方体：24 个顶点、12 个三角形。"""
    positions, normals, uvs, indices = [], [], [], []
    for axis in range(3):
        for sign in (-1, 1):
            u, v = (axis + 1) % 3, (axis + 2) % 3
            start = len(positions)
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                p, n = [0, 0, 0], [0, 0, 0]
                p[axis], p[u], p[v] = sign, a, b
                n[axis] = sign
                positions.append([center[i] + p[i] * size[i] / 2 for i in range(3)])
                normals.append(n)
                uvs.append([(a + 1) / 2, (b + 1) / 2])
            order = (0, 1, 2, 0, 2, 3) if sign > 0 else (0, 2, 1, 0, 3, 2)
            indices += [start + i for i in order]
    return positions, normals, uvs, indices


def join(*parts):
    """把几个长方体合成一个网格，比如 桌面 + 四条腿。"""
    result = ([], [], [], [])
    for positions, normals, uvs, indices in parts:
        start = len(result[0])
        result[0].extend(positions)
        result[1].extend(normals)
        result[2].extend(uvs)
        result[3].extend(start + i for i in indices)
    return result


def small_png():
    """一张 8x8 的黑板绿格子贴图。"""
    rows = b"".join(
        b"\0" + b"".join(bytes((30, 80 + 20 * ((x + y) % 2), 60)) for x in range(8)) for y in range(8)
    )

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


class GlbWriter:
    def __init__(self):
        self.data = bytearray()
        self.gltf = {
            "asset": {"version": "2.0", "generator": "walk-back-in test"},
            "scene": 0, "scenes": [{"nodes": []}],
            "nodes": [], "meshes": [], "materials": [], "accessors": [], "bufferViews": [],
        }

    def view(self, blob):
        while len(self.data) % 4:
            self.data.append(0)
        self.gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(self.data), "byteLength": len(blob)})
        self.data += blob
        return len(self.gltf["bufferViews"]) - 1

    def accessor(self, rows, kind, fmt, component):
        flat = [v for row in rows for v in row] if kind != "SCALAR" else rows
        item = {"bufferView": self.view(struct.pack(f"<{len(flat)}{fmt}", *flat)),
                "componentType": component, "count": len(rows), "type": kind}
        if kind == "VEC3":
            item["min"] = [min(c) for c in zip(*rows)]
            item["max"] = [max(c) for c in zip(*rows)]
        self.gltf["accessors"].append(item)
        return len(self.gltf["accessors"]) - 1

    def material(self, name, color, textured=False):
        pbr = {"baseColorFactor": [*color, 1], "metallicFactor": 0, "roughnessFactor": 0.9}
        if textured:
            self.gltf["images"] = [{"bufferView": self.view(small_png()), "mimeType": "image/png"}]
            self.gltf["textures"] = [{"source": 0}]
            pbr["baseColorTexture"] = {"index": 0}
        self.gltf["materials"].append({"name": name, "pbrMetallicRoughness": pbr})
        return len(self.gltf["materials"]) - 1

    def mesh(self, name, *shapes):
        """shapes 是 [(长方体数据, 材质), ...]，一个网格可以有多种材质。"""
        primitives = []
        for (positions, normals, uvs, indices), material in shapes:
            primitives.append({"attributes": {
                "POSITION": self.accessor(positions, "VEC3", "f", 5126),
                "NORMAL": self.accessor(normals, "VEC3", "f", 5126),
                "TEXCOORD_0": self.accessor(uvs, "VEC2", "f", 5126),
            }, "indices": self.accessor(indices, "SCALAR", "H", 5123), "material": material})
        self.gltf["meshes"].append({"name": name, "primitives": primitives})
        return len(self.gltf["meshes"]) - 1

    def node(self, name, mesh=None, at=(0, 0, 0), palace_id=None, parent=None, truth=None):
        node = {"name": name, "translation": list(at)}
        if mesh is not None:
            node["mesh"] = mesh
        extras = {k: v for k, v in (("palace_id", palace_id), ("truth", truth)) if v}
        if extras:
            node["extras"] = extras
        self.gltf["nodes"].append(node)
        index = len(self.gltf["nodes"]) - 1
        owner = self.gltf["scenes"][0]["nodes"] if parent is None else self.gltf["nodes"][parent].setdefault("children", [])
        owner.append(index)
        return index

    def save(self, path):
        while len(self.data) % 4:
            self.data.append(0)
        self.gltf["buffers"] = [{"byteLength": len(self.data)}]
        text = json.dumps(self.gltf, ensure_ascii=False).encode("utf-8")
        text += b" " * (-len(text) % 4)
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(
            struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(self.data))
            + struct.pack("<I4s", len(text), b"JSON") + text
            + struct.pack("<I4s", len(self.data), b"BIN\0") + bytes(self.data)
        )
        return path


# 第二版里每件东西的变化。没写的都没变
CHANGES = {
    "课桌1": {"move": (0.0, 0, 0.6)},            # 移动，有编号
    "课桌2": {"name": "旧课桌"},                  # 改名，有编号
    "课桌3": {"gone": True},                      # 删除，有编号
    "课桌4": {"copy": (3.2, 0, 3.0)},             # 复制了一张，编号也跟着重复
    "课桌5": {"shape": "高一点"},                 # 改形状，有编号
    "课桌6": {"shape": "柜子"},                   # 编号还在，但形状完全变了
    "课桌7": {"no_id": True},                     # 编号丢了，别的没变
    "课桌9": {"no_id": True, "move": (0, 0, 0.7)},
    "课桌11": {"gone": True},                     # 删除，本来就没有编号
    "课桌12": {"move": (0.3, 0, -0.5)},           # 移动，没有编号
    "椅子1": {"gone": True},
    "讲台": {"no_id": True, "name": "木台"},
    "黑板": {"move": (0, 0.2, 0)},
}


# 练习用的教室，英文版里各样东西叫什么
ENGLISH = {
    "教室": "Classroom", "地面": "Floor", "前墙": "Front wall", "后墙": "Back wall", "窗边墙": "Window wall", "门边墙": "Door wall",
    "黑板": "Blackboard", "讲台": "Platform", "木台": "Wooden stage", "家具": "Furniture", "书架": "Bookshelf", "课桌": "Desk",
    "旧课桌": "Old desk", "高课桌": "Tall desk", "椅子": "Chair", "柜子": "Cupboard",
    "白墙": "White wall", "水泥地": "Concrete", "木头": "Wood", "铁架": "Metal",
}


def make_classroom(path, changes=None, shift=(0, 0, 0), ids=True, words=None):
    """changes 是每件东西的变化；shift 把整间教室挪开；ids=False 就一个编号也没有。
    words 是练习用的：把名字换成另一种语言，也不带 truth。"""
    changes, new = changes or {}, changes is not None
    w = GlbWriter()
    wall = w.material("白墙", (0.9, 0.88, 0.8))
    floor = w.material("水泥地", (0.5, 0.5, 0.48))
    wood = w.material("木头", (0.6, 0.4, 0.22))
    metal = w.material("铁架", (0.3, 0.33, 0.36))
    board = w.material("黑板", (1, 1, 1), textured=True)

    def put(truth, name, mesh, at=(0, 0, 0), palace_id=None, parent=None):
        change = changes.get(truth, {})
        if change.get("gone"):
            return
        palace_id = palace_id if ids and not change.get("no_id") else None
        mesh = {"高一点": taller, "柜子": cupboard}.get(change.get("shape"), mesh)
        moved = [a + b for a, b in zip(at, change.get("move", (0, 0, 0)))]
        w.node(change.get("name", name), mesh, moved, palace_id, parent, truth)
        if "copy" in change:
            w.node(name, mesh, change["copy"], palace_id, parent, truth + "的复制品")

    taller = w.mesh("高课桌", (box((0.5, 0.04, 1.1), (0, 0.86, 0)), wood), (box((0.4, 0.84, 1.0), (0, 0.42, 0)), metal)) if new else None
    cupboard = w.mesh("柜子", (box((0.1, 2.6, 4)), wall)) if new else None
    room = w.node("教室", at=shift)
    put("地面", "地面", w.mesh("地面", (box((9, 0.1, 7), (0, -0.05, 0)), floor)), palace_id="room-floor", parent=room)
    put("前墙", "前墙", w.mesh("前墙", (box((0.2, 3, 7)), wall)), (-4.6, 1.5, 0), "room-front", room)
    put("后墙", "后墙", w.mesh("后墙", (box((0.2, 3, 7)), wall)), (4.6, 1.5, 0), "room-back", room)
    put("窗边墙", "窗边墙", w.mesh("窗边墙", (box((9, 1, 0.2)), wall)), (0, 0.5, -3.6), "room-window", room)
    # 门边墙留一个 1 米宽的门洞
    put("门边墙", "门边墙", w.mesh("门边墙", (box((7, 3, 0.2)), wall)), (1, 1.5, 3.6), "room-door", room)
    put("黑板", "黑板", w.mesh("黑板", (box((0.05, 1.2, 3.5)), board)), (-4.45, 1.6, 0), "blackboard", room)
    put("讲台", "讲台", w.mesh("讲台", (box((1.2, 0.2, 4)), wood)), (-3.7, 0.1, 0), "podium", room)

    legs = [box((0.05, 0.72, 0.05), (x, 0.36, z)) for x in (-0.2, 0.2) for z in (-0.5, 0.5)]
    desk = w.mesh("课桌", (box((0.5, 0.04, 1.1), (0, 0.74, 0)), wood), (join(*legs), metal))
    chair = w.mesh("椅子", (join(box((0.4, 0.04, 0.4), (0, 0.44, 0)), box((0.04, 0.5, 0.4), (0.2, 0.7, 0)),
                                box((0.3, 0.42, 0.3), (0, 0.21, 0))), wood))
    furniture = w.node("家具", at=(0.5, 0, 0), parent=room)
    if new:  # 新加的东西放在最前面，所有节点索引都跟着变
        w.node("书架", w.mesh("书架", (box((0.3, 1.8, 1.2)), wood)), (3.7, 0.9, -2.8), None, furniture, "新书架")
    for row in range(4):
        for column in range(3):
            n = row * 3 + column + 1
            at = (-2 + row * 1.4, 0, -2 + column * 2)
            # 12 张课桌一模一样，连名字都一样；最后 3 张故意没有 ID
            put(f"课桌{n}", "课桌", desk, at, f"desk-{n:02d}" if n <= 9 else None, furniture)
            put(f"椅子{n}", "椅子", chair, (at[0] + 0.5, 0, at[2]), None, furniture)
    if words is not None:
        for item in w.gltf["nodes"] + w.gltf["meshes"] + w.gltf["materials"]:
            item["name"] = words.get(item["name"], item["name"])
            if item.get("extras", {}).pop("truth", None) and not item["extras"]:
                del item["extras"]
    return w.save(path)


if __name__ == "__main__":
    folder = Path(__file__).parent.parent / "examples"
    for title, words in (("教室", {}), ("classroom", ENGLISH)):
        make_classroom(folder / f"{title}_v1.glb", words=words)
        make_classroom(folder / f"{title}_v2.glb", CHANGES, words=words)
    print("OK:", folder)
