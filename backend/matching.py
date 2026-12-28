"""更新模型时，为放了记忆的物体，在新模型里寻找对应的物体。

只计算，不读写任何文件。权重和分数线都在 matching.json 里，可以自己调。

顺序是这样的：
1. 编号（palace_id）在新旧模型里都只有一个，形状也没有明显矛盾：直接对应。
2. 否则打分。四种线索各得 0 到 1 分，按权重平均；缺少的线索不算，剩下的权重重新分配。
3. 分数够高、又明显比第二名高，才自动保留。还要反过来看一遍：旧模型里有没有别的
   物体更像这个新物体。比如课桌甲删掉了，旁边一模一样的课桌乙不能顶替它。
4. 其余的都请用户确认；一个像样的候选也没有，就是“没找到”。
空间里的点默认留在原来的坐标，周围变化很大时请用户确认。
"""

import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from statistics import median

RULES_FILE = Path(__file__).with_name("matching.json")
NEIGHBOURS = 6      # 比较周围物体时，看最近的几个
CLOSE = 0.05        # 5 厘米以内当作没动


class RulesError(ValueError):
    """matching.json 改坏了。"""


def load_rules(path=RULES_FILE):
    try:
        rules = json.loads(Path(path).read_text(encoding="utf-8"))
        weights = rules["权重"]
        numbers = [weights[k] for k in ("名称和层级", "形状和材质", "位置", "周围物体")]
        numbers += [rules[k] for k in ("自动保留_最低分", "自动保留_领先第二名", "候选_最低分", "候选_最多几个",
                                       "形状矛盾_比例", "空间点_周围几米", "空间点_最少几成没变", "空间点_旁边物体挪了几米")]
        if any(isinstance(n, bool) or not isinstance(n, (int, float)) or not 0 <= n < 1000 for n in numbers) or not sum(numbers[:4]):
            raise ValueError
        return rules
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise RulesError(f"{path} 读不懂，可能改错了。这次没有更新模型。") from error


# ---------- 小工具 ----------

def minus(a, b):
    return [x - y for x, y in zip(a, b)]


@lru_cache(maxsize=100_000)
def plain(name):
    """去掉 Blender 给重名物体加的尾巴：课桌.001 -> 课桌"""
    return re.sub(r"\.\d{3,}$", "", name)


@lru_cache(maxsize=100_000)
def pieces(name):
    """把名字拆成两个字一组：红课桌 -> {红课, 课桌}。只有一个字时就是它自己。"""
    name = plain(name)
    return frozenset(name[k:k + 2] for k in range(len(name) - 1)) or frozenset([name])


def alike(a, b):
    """两个名字有多像，0 到 1。"""
    if a == b:
        return 1.0
    if plain(a) == plain(b):
        return 0.9
    # “室内_餐桌_浅木”和“室内_茶几_浅木”只是写法像，不能给高分
    x, y = pieces(a), pieces(b)
    return max(0.0, 2 * len(x & y) / (len(x) + len(y)) - 0.5) * 1.2


def ratio(a, b, extra=0.01):
    """两个长度差多少：一样是 1，差得越多越接近 0。extra 让很薄的东西不会因为差几毫米就大减分。"""
    return (min(a, b) + extra) / (max(a, b) + extra)


def average(parts):
    """[(分数, 权重), ...] 的加权平均。分数是 None 的线索不算。全都没有时返回 None。"""
    parts = [(score, weight) for score, weight in parts if score is not None and weight > 0]
    total = sum(weight for _, weight in parts)
    return sum(score * weight for score, weight in parts) / total if total else None


def box_distance(point, low, high):
    """点到一个长方体有多远，在里面就是 0。"""
    return math.hypot(*(max(l - p, 0, p - h) for p, l, h in zip(point, low, high)))


def turned_back(m, p):
    """把世界坐标换成物体自己的坐标（矩阵求逆）。物体被压扁到没有厚度时返回 None。"""
    a, b, c = m[0:3], m[4:7], m[8:11]
    cross = lambda u, v: [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
    dot = lambda u, v: sum(x * y for x, y in zip(u, v))
    whole = dot(a, cross(b, c))
    if abs(whole) < 1e-12:
        return None
    d = minus(p, m[12:15])
    return [dot(d, cross(b, c)) / whole, dot(a, cross(d, c)) / whole, dot(a, cross(b, d)) / whole]


def carry(p, old, new):
    """物体移动、转动、变大变小之后，它上面的一个点到了哪里。"""
    def stretch(p, low, high, new_low, new_high):
        # 按比例：原来在桌面中间，桌子变长后还在中间。很薄的一边直接平移
        return [nl + (v - l) * ((nh - nl) / (h - l) if h - l > 0.02 else 1) for v, l, h, nl, nh in zip(p, low, high, new_low, new_high)]

    if old["own_min"] and new["own_min"]:
        a, b = minus(old["own_max"], old["own_min"]), minus(new["own_max"], new["own_min"])
        local = turned_back(old["matrix"], p)
        # 物体自己的坐标还对得上，才用这种办法，它连转动都能跟上
        if local and all(ratio(x, y) > 0.6 for x, y in zip(a, b)):
            x, y, z = stretch(local, old["own_min"], old["own_max"], new["own_min"], new["own_max"])
            m = new["matrix"]
            return [m[i] * x + m[4 + i] * y + m[8 + i] * z + m[12 + i] for i in range(3)]
    if old["box_min"] and new["box_min"]:
        return stretch(p, old["box_min"], old["box_max"], new["box_min"], new["box_max"])
    return list(p)


class Scene:
    """一个版本的模型里的全部物体。这里用列表里的第几个来指代物体。"""

    def __init__(self, objects):
        self.objects = objects
        self.index = {o["node_index"]: i for i, o in enumerate(objects)}
        self.ids = Counter(o["palace_id"] for o in objects if o["palace_id"])
        self.with_id = {}
        self.names = Counter(plain(o["name"]) for o in objects if o["name"])
        for i, o in enumerate(objects):
            if o["palace_id"]:
                self.with_id.setdefault(o["palace_id"], []).append(i)
        self.centers = [[(l + h) / 2 for l, h in zip(o["box_min"], o["box_max"])] if o["box_min"] else None for o in objects]
        self._near = {}
        # 打分要比很多次，先把用得到的算好
        self.sizes = [sorted(o["size"]) if o["size"] else None for o in objects]
        self.reach = [max(1.0, math.hypot(*o["size"])) if o["size"] else 1.0 for o in objects]
        self.layers = ["/".join(map(plain, o["path"][:-1])) for o in objects]
        self.materials = [frozenset(map(plain, o["materials"])) for o in objects]

    def near(self, i, count):
        """离第 i 个物体最近的几个物体。"""
        if i not in self._near:
            here = self.centers[i]
            others = [(math.dist(here, c), j) for j, c in enumerate(self.centers) if c and j != i] if here else []
            self._near[i] = [j for _, j in sorted(others)[:NEIGHBOURS * 3]]
        return self._near[i][:count]


class Matcher:
    def __init__(self, old_objects, new_objects, rules):
        self.old, self.new, self.rules = Scene(old_objects), Scene(new_objects), rules
        # 先把编号对得上的全部物体（不管有没有记忆）配好，它们就不会再被别人占用
        self.pairs, self.doubtful = {}, {}
        for i, o in enumerate(old_objects):
            pid = o["palace_id"]
            if pid and self.old.ids[pid] == 1 and self.new.ids[pid] == 1:
                j = self.new.with_id[pid][0]
                (self.pairs if self.same_shape(o, new_objects[j]) else self.doubtful)[i] = j
        self.taken = {j: i for i, j in {**self.pairs, **self.doubtful}.items()}
        self.shift = self.usual_shift()
        self.free_old = [i for i in range(len(old_objects)) if i not in self.pairs and i not in self.doubtful]
        self.free_new = [j for j in range(len(new_objects)) if j not in self.taken]
        self.done = {}
        self.weights = {k: rules["权重"][k] for k in ("名称和层级", "形状和材质", "位置", "周围物体")}

    # ---------- 线索 ----------

    def same_shape(self, a, b):
        """形状没有明显矛盾。只比三条边的长短，转了方向不要紧。"""
        if not a["size"] or not b["size"]:
            return True
        return all(ratio(x, y, 0.03) >= self.rules["形状矛盾_比例"] for x, y in zip(sorted(a["size"]), sorted(b["size"])))

    def usual_shift(self):
        """大多数物体一起挪了多少，比如整栋楼换了原点。一般是 0。"""
        pairs = dict(self.pairs)
        if len(pairs) < 5:
            place = {plain(o["name"]): j for j, o in enumerate(self.new.objects)}
            pairs = {i: place[plain(o["name"])] for i, o in enumerate(self.old.objects)
                     if o["name"] and self.old.names[plain(o["name"])] == 1 and self.new.names[plain(o["name"])] == 1}
        moves = [minus(self.new.centers[j], self.old.centers[i]) for i, j in pairs.items() if self.new.centers[j] and self.old.centers[i]]
        if len(moves) < 5:
            return [0, 0, 0]
        middle = [median(axis) for axis in zip(*moves)]
        return middle if math.hypot(*middle) > CLOSE else [0, 0, 0]

    def names(self, i, j):
        a, b = self.old.objects[i]["name"], self.new.objects[j]["name"]
        above, below = self.old.layers[i], self.new.layers[j]
        return average([(alike(a, b), 0.75), (alike(above, below) if above and below else None, 0.25)]) if a and b else None

    def shapes(self, i, j):
        edges, theirs = self.old.sizes[i], self.new.sizes[j]
        size = sum(ratio(x, y) for x, y in zip(edges, theirs)) / 3 if edges and theirs else None
        faces = ratio(self.old.objects[i]["triangles"], self.new.objects[j]["triangles"], 1)
        stuff, others = self.old.materials[i], self.new.materials[j]
        material = len(stuff & others) / len(stuff | others) if stuff and others else None
        return average([(size, 0.6), (faces, 0.1), (material, 0.3)])

    def places(self, i, j):
        a, b = self.old.centers[i], self.new.centers[j]
        return math.exp(-math.dist([c + s for c, s in zip(a, self.shift)], b) / self.old.reach[i]) if a and b else None

    def around(self, i, j):
        """周围物体：原来的邻居，在新物体旁边差不多的方位还找得到吗。"""
        mine, theirs = self.old.near(i, NEIGHBOURS), self.new.near(j, NEIGHBOURS * 3)
        if not mine or not self.new.centers[j]:
            return None
        total = 0
        for n in mine:
            want = minus(self.old.centers[n], self.old.centers[i])
            best = 0
            for m in theirs:
                if n in self.pairs or m in self.taken:
                    same = self.pairs.get(n) == m
                else:
                    x, y = self.old.objects[n]["name"], self.new.objects[m]["name"]
                    same = bool(x) and plain(x) == plain(y)
                if same:
                    best = max(best, math.exp(-math.dist(want, minus(self.new.centers[m], self.new.centers[j]))))
            total += best
        return total / len(mine)

    def score(self, i, j, least=0.0):
        """总分和各条线索，没有的线索是 None。

        一条一条地算：就算剩下的线索全是满分也到不了 least 时，马上停下，返回 None。
        """
        weights, cues = self.weights, {}
        left = dict(weights)
        for name, work in (("名称和层级", self.names), ("位置", self.places), ("形状和材质", self.shapes), ("周围物体", self.around)):
            cues[name] = work(i, j)
            del left[name]
            parts = [(cues[k], weights[k]) for k in cues]
            best = average(parts + [(1.0, w) for w in left.values()]) or 0.0
            if best < least:
                return None
        return best, cues

    # ---------- 找一个物体 ----------

    def find(self, node):
        """为旧模型里的一个物体找对应。返回 {status, score, reasons, candidates}。

        status：id 编号对上；score 分数够高；confirm 请用户确认；lost 没找到。
        """
        i = self.old.index[node]
        if i not in self.done:
            self.done[i] = self._find(i)
        return self.done[i]

    def _find(self, i):
        rules, old = self.rules, self.old.objects[i]
        if i in self.pairs:
            j = self.pairs[i]
            return {"status": "id", "score": None, "reasons": ["编号一样", self.moved(i, j)], "candidates": [self.candidate(i, j, None, ["编号一样", self.moved(i, j)])]}
        note = []
        pool = self.free_new
        twins = self.new.with_id.get(old["palace_id"], []) if old["palace_id"] else []
        if i in self.doubtful:
            pool = [self.doubtful[i], *pool]
            note = ["编号一样，但形状差很多"]
        elif len(twins) > 1:
            pool = twins
            note = [f"新模型里有 {len(twins)} 个物体用了同一个编号"]
        elif old["palace_id"] and self.old.ids[old["palace_id"]] > 1:
            note = ["旧模型里有几个物体用了同一个编号"]
        elif old["palace_id"] and self.new.ids:
            note = ["新模型里没有它的编号"]

        ranked = []
        for j in pool:
            found = self.score(i, j, 0 if self.doubtful.get(i) == j else rules["候选_最低分"])
            if found and (found[0] >= rules["候选_最低分"] or self.doubtful.get(i) == j):
                ranked.append((found[0], j, found[1]))
        ranked.sort(key=lambda r: (self.doubtful.get(i) == r[1], r[0]), reverse=True)

        # 反过来看：旧模型里别的物体是不是更像它。明显更像的，它就是别人的，不列出来
        lead, kept, contested = rules["自动保留_领先第二名"], [], set()
        for total, j, cues in ranked[:rules["候选_最多几个"] * 3]:
            rival = 0 if self.doubtful.get(i) == j else self.best_rival(i, j, total - lead)
            if rival >= total + lead:
                continue
            if rival > total - lead:
                contested.add(j)
            kept.append((total, j, cues))
            if len(kept) == 1 and self.is_sure(i, j, total, ranked, contested):
                reasons = self.explain(i, j, cues)
                return {"status": "score", "score": round(total, 3), "reasons": reasons, "candidates": [self.candidate(i, j, total, reasons)]}
            if len(kept) >= rules["候选_最多几个"]:
                break
        if not kept:
            return {"status": "lost", "score": None, "reasons": [*note, "没有像它的物体"], "candidates": []}

        candidates = [self.candidate(i, j, total, self.explain(i, j, cues, False)) for total, j, cues in kept]
        total, j, cues = kept[0]
        second = max((r[0] for r in ranked if r[1] != j), default=0)
        why = list(note)
        if i in self.doubtful:
            return {"status": "confirm", "score": None, "reasons": why, "candidates": candidates}
        if total < rules["自动保留_最低分"]:
            why.append("最像的那个，分数也不够高")
        if total - second < lead:
            why.append("有几个物体差不多像")
        if j in contested:
            why.append("旧模型里还有别的物体也很像它")
        return {"status": "confirm", "score": None, "reasons": why, "candidates": candidates}

    def is_sure(self, i, j, total, ranked, contested):
        """够不够自动保留：分数够高，明显领先，也没有别的旧物体来抢。"""
        second = max((r[0] for r in ranked if r[1] != j), default=0)  # 被别人占了的也算第二名，更稳妥
        return (total >= self.rules["自动保留_最低分"] and total - second >= self.rules["自动保留_领先第二名"]
                and j not in contested and i not in self.doubtful)

    def best_rival(self, i, j, least):
        """旧模型里，除了第 i 个，和新物体 j 最像的有几分。低于 least 的不用细算。"""
        best = 0
        for k in self.free_old:
            if k != i:
                found = self.score(k, j, max(best, least))
                if found:
                    best = max(best, found[0])
        return best

    # ---------- 给用户看的理由 ----------

    def moved(self, i, j, sure=True):
        a, b = self.old.centers[i], self.new.centers[j]
        if not a or not b:
            return "位置不清楚"
        away = math.dist(a, b)
        far = f"{away:.1f} 米" if away >= 1 else f"{away * 100:.0f} 厘米"
        if not sure:  # 还不能说是同一个物体，所以不说“移动”
            return "就在原来的位置" if away < CLOSE else f"离原来的位置 {far}"
        return "位置没变" if away < CLOSE else f"移动了 {far}"

    def explain(self, i, j, cues, sure=True):
        name, shape, near = cues["名称和层级"], cues["形状和材质"], cues["周围物体"]
        a, b = self.old.objects[i], self.new.objects[j]
        words = []
        if name is not None:
            words.append("名称一样" if a["name"] == b["name"] else "名称差不多" if alike(a["name"], b["name"]) >= 0.4 else "名称不同")
        if shape is not None:
            words.append("形状和材质一样" if shape > 0.97 else "形状和材质差不多" if shape > 0.75 else "形状或材质变了")
        words.append(self.moved(i, j, sure))
        if near is not None:
            words.append("周围的东西没变" if near > 0.9 else "周围的东西差不多" if near > 0.5 else "周围的东西变了")
        return words

    def candidate(self, i, j, score, reasons):
        b = self.new.objects[j]
        return {"node_index": b["node_index"], "name": b["name"] or "没有名字的物体", "score": None if score is None else round(score, 3), "reasons": reasons}

    # ---------- 空间里的点 ----------

    def check_point(self, p, radius=0):
        """点周围有没有很大变化。返回 {status, score, reasons, candidates}；候选是“跟着某个物体一起移动”。"""
        rules = self.rules
        reach = max(rules["空间点_周围几米"], radius)
        near = sorted((box_distance(p, o["box_min"], o["box_max"]), math.prod(s + 0.01 for s in o["size"]), i)
                      for i, o in enumerate(self.old.objects) if o["box_min"])
        near = [n for n in near if n[0] <= reach]
        reasons, candidates = [], []
        if near:
            still = sum(self.unchanged(i) for *_, i in near[:8]) / len(near[:8])
            if still < rules["空间点_最少几成没变"]:
                reasons.append("周围的东西变了很多")
            touching = [n for n in near if n[0] <= CLOSE]
            if touching:
                i = min(touching, key=lambda n: n[1])[2]  # 挨着它的最小的那个，比如床上的凉席，而不是整间屋子
                name = self.old.objects[i]["name"] or "没有名字的物体"
                found = self.find(self.old.objects[i]["node_index"]) if not self.unchanged(i) else None
                j = self.new.index[found["candidates"][0]["node_index"]] if found and found["status"] in ("id", "score") else None
                if found and j is None:
                    reasons.append(f"原来挨着的“{name}”找不到，或拿不准是哪个")
                elif found:
                    b = self.new.objects[j]
                    # 地面只是变大了，不要紧；床整个挪开了，就要问一下
                    a = self.old.objects[i]
                    same_size = all(ratio(x, y) > 0.95 for x, y in zip(a["size"], b["size"]))
                    moved = same_size and math.dist(self.old.centers[i], self.new.centers[j]) >= rules["空间点_旁边物体挪了几米"]
                    if moved or box_distance(p, b["box_min"], b["box_max"]) > CLOSE:
                        reasons.append(f"原来挨着的“{name}”{self.moved(i, j)}")
                    if reasons:
                        at = carry(p, self.old.objects[i], b)
                        if math.dist(at, p) > CLOSE:
                            candidates = [{**self.candidate(i, j, None, [self.moved(i, j)]), "position": at}]
        return {"status": "confirm" if reasons else "same", "score": None, "reasons": reasons or ["坐标没变"], "candidates": candidates}

    def unchanged(self, i):
        """旧物体的位置上，现在还有一个一样大的东西。改了名字不要紧。"""
        a = self.old.objects[i]
        same = lambda b: b["box_min"] and all(abs(x - y) <= CLOSE for x, y in zip(a["box_min"] + a["box_max"], b["box_min"] + b["box_max"]))
        if i in self.pairs:
            return bool(same(self.new.objects[self.pairs[i]]))
        return any(same(b) for b in self.new.objects)


def match_places(old_objects, new_objects, places, rules, version):
    """给每个位置一个结果。只有 places 里 model_version 是 version（旧模型）的，才能用旧模型里的物体来比。

    返回 {位置编号: 结果}。物体的候选都带上那条记忆会落在的坐标 position。
    """
    matcher = Matcher(old_objects, new_objects, rules)
    results = {}
    for place in places:
        if place["model_version"] == version and place["kind"] == "point":
            result = matcher.check_point(place["position"], place.get("radius", 0))
        elif place["model_version"] == version and place["object"]["node_index"] in matcher.old.index:
            old = old_objects[matcher.old.index[place["object"]["node_index"]]]
            found = matcher.find(old["node_index"])
            result = {**found, "candidates": [{**c, "position": carry(place["position"], old, new_objects[matcher.new.index[c["node_index"]]])} for c in found["candidates"]]}
        else:
            result = match_left_over(matcher, place)
        results[place["id"]] = result
    # 再保险一次：两个不同的旧物体，绝不自动对应到同一个新物体
    owners = {}
    for place in places:
        if place["kind"] == "object" and results[place["id"]]["status"] in ("id", "score"):
            key = place["object"]["node_index"] if place["model_version"] == version else place["id"]
            owners.setdefault(results[place["id"]]["candidates"][0]["node_index"], set()).add(key)
    for place in places:
        result = results[place["id"]]
        if place["kind"] == "object" and result["status"] in ("id", "score") and len(owners[result["candidates"][0]["node_index"]]) > 1:
            result.update(status="confirm", score=None, reasons=["有两个旧物体都像同一个新物体"])
    return results


def match_left_over(matcher, place):
    """上一次更新时就没对上的位置。那一版模型可能已经不在了，只凭当时记下的样子找。
    只有编号可以自动对上，其余的都请用户确认。"""
    clue = place.get("clue") or {}
    if place["kind"] == "object" and clue.get("size"):
        j = matcher.new.with_id.get(clue["palace_id"], []) if clue["palace_id"] else []
        single = Matcher([clue], matcher.new.objects, matcher.rules)
        found = single.find(clue["node_index"])
        if found["status"] != "id":  # 编号已经对给别的物体的，不列出来
            found = {**found, "candidates": [c for c in found["candidates"] if matcher.new.index[c["node_index"]] not in matcher.taken]}
        if found["status"] == "id" or found["candidates"]:
            status = "id" if found["status"] == "id" and len(j) == 1 else "confirm"
            return {**found, "status": status, "score": None, "reasons": found["reasons"] if status == "id" else ["上次更新时就没对上，请看一下"],
                    "candidates": [{**c, "position": carry(place["position"], clue, matcher.new.objects[matcher.new.index[c["node_index"]]])} for c in found["candidates"]]}
        return {"status": "lost", "score": None, "reasons": ["新模型里没有像它的物体"], "candidates": []}
    return {"status": "confirm", "score": None, "reasons": ["上次更新时就没确认，请看一下"], "candidates": []}
