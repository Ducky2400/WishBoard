"""离线布局 / DFA 检查：解析嘉立创 EDA 的 .epcb2，不依赖打开中的会话。

检查口径来自 skill/references/pcb-playbook.md：
- L1 外廓重叠（旋转后的封装世界 bbox）
- L2 邻件间隙：SMT 基线 20mil；返修件（连接器、SOT-23、THT 等）目标 40mil
- L3 器件外廓被板框（圆角矩形/多边形）完整包住
- L4 连接器贴边，USB-C 开口朝最近的板边
- L5 丝印越板框 / 压焊盘 / 文字互相重叠

单位：mil；坐标系与 EDA PCB 文档一致（Y 向上）。
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Iterable

DEFAULT_RULES: dict[str, float] = {
    "smt_clearance_mil": 20.0,
    "rework_clearance_mil": 40.0,
    "connector_edge_max_mil": 100.0,
    "usb_open_edge_max_mil": 80.0,
    "usb_open_edge_slack_mil": 30.0,
    "tolerance_mil": 0.5,
}

# 封装外廓取图形层并集（与示范板 component_boxes 的口径一致）
_BODY_LAYERS = {3, 7, 12, 48, 49, 50}
_SILK_LAYERS = {3, 4}
_TOP_SILK = 3
_BOT_SILK = 4
_CONNECTOR_TOKENS = ("TYPE-C", "USB-C", "USB_C", "HDR", "HEADER", "CONN", "SOCKET", "PLUG", "JST", "XH")
_REWORK_TOKENS = ("SOT", "USB", "TYPE-C", "HDR", "HEADER", "CONN", "SOCKET", "SW", "BUTTON", "KEY", "PLUG", "JST", "XH")


class LayoutCheckError(ValueError):
    """PCB 文件无法解析或缺少必要信息。"""


# --------------------------------------------------------------------------- JSON 流解码
def _decode_section(sec: str) -> list[dict]:
    """一个 DOCHEAD 段里是连续拼接的 JSON 对象（可能有多余字符），逐个解出来。"""
    dec = json.JSONDecoder()
    objs: list[dict] = []
    i, n = 0, len(sec)
    while i < n:
        if sec[i] == "{":
            try:
                obj, j = dec.raw_decode(sec, i)
            except json.JSONDecodeError:
                i += 1
                continue
            if isinstance(obj, dict):
                objs.append(obj)
            i = j
        else:
            i += 1
    return objs


def _read_sections(path: Path) -> list[list[dict]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    parts = text.split('{"type":"DOCHEAD"')
    # split 会吃掉每段的 DOCHEAD 前缀；补回去再解析，但 DOCHEAD 本身只是 marker
    decoded: list[list[dict]] = []
    for part in parts:
        if not part.strip():
            continue
        objs = _decode_section(part)
        if objs:
            decoded.append(objs)
        else:
            # DOCHEAD 那一段：把 marker 自身补成对象，保留文档头
            try:
                marker, _ = json.JSONDecoder().raw_decode('{"type":"DOCHEAD"' + part)
                decoded.append([marker])
            except json.JSONDecodeError:
                continue
    return decoded


def _find_head(objs: list[dict], doc_type: str) -> dict | None:
    for o in objs[:8]:
        if o.get("docType") == doc_type:
            return o
    return None


def _find_title(objs: list[dict]) -> str:
    for o in objs[:10]:
        t = o.get("title")
        if isinstance(t, str) and t and t.lower() not in {"meta", "layers", "objects"}:
            return t
    return ""


# --------------------------------------------------------------------------- 几何工具
def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _path_points(path: Any) -> list[tuple[float, float]]:
    """把 EDA path（扁平命令串或嵌套段）近似成点集，用于 bbox / 圆角矩形。"""
    pts: list[tuple[float, float]] = []
    if not isinstance(path, list):
        return pts
    if path and isinstance(path[0], list):
        for seg in path:
            pts.extend(_path_points(seg))
        return pts
    if not path:
        return pts
    head = path[0]
    if isinstance(head, str):
        cmd = head.upper()
        nums = [v for v in path[1:] if _is_num(v)]
        if cmd == "CIRCLE" and len(nums) >= 3:
            cx, cy, r = nums[0], nums[1], nums[2]
            return [(cx - r, cy - r), (cx + r, cy - r), (cx + r, cy + r), (cx - r, cy + r)]
        if cmd == "R" and len(nums) >= 4:
            x, y, w, h = nums[0], nums[1], nums[2], nums[3]
            return [(x, y - h), (x + w, y - h), (x + w, y), (x, y)]
        # ARC / 其它：按命令参数布局保守取点；"ARC", angle, x, y 只取终点与起点
        if cmd == "ARC":
            i = 0
            while i + 2 < len(nums):
                pts.append((float(nums[i + 1]), float(nums[i + 2])))
                i += 3
            return pts
        for i in range(0, len(nums) - 1, 2):
            pts.append((float(nums[i]), float(nums[i + 1])))
        return pts
    # 扁平串：[x, y, "L", x, y, ...]；遇到 "ARC", angle, x, y 跳过 angle
    i = 0
    while i < len(path):
        v = path[i]
        if isinstance(v, str):
            if v.upper() == "ARC":
                if i + 3 < len(path) and _is_num(path[i + 2]) and _is_num(path[i + 3]):
                    pts.append((float(path[i + 2]), float(path[i + 3])))
                    i += 4
                    continue
            i += 1
            continue
        if _is_num(v) and i + 1 < len(path) and _is_num(path[i + 1]):
            pts.append((float(v), float(path[i + 1])))
            i += 2
        else:
            i += 1
    return pts


def _bbox_from_points(points: Iterable[tuple[float, float]]) -> tuple[float, float, float, float] | None:
    pts = list(points)
    if not pts:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def _bbox_union(a: tuple[float, float, float, float] | None, b: tuple[float, float, float, float] | None):
    if a is None:
        return b
    if b is None:
        return a
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _rotate(x: float, y: float, angle_deg: float) -> tuple[float, float]:
    r = math.radians(angle_deg)
    c, s = math.cos(r), math.sin(r)
    return x * c - y * s, x * s + y * c


def _transform_bbox(local: tuple[float, float, float, float], ox: float, oy: float, angle_deg: float):
    x0, y0, x1, y1 = local
    corners = [_rotate(x, y, angle_deg) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    xs = [ox + p[0] for p in corners]
    ys = [oy + p[1] for p in corners]
    return (min(xs), min(ys), max(xs), max(ys))


# --------------------------------------------------------------------------- 板框
class Outline:
    """一块板子的外形（目前支持单个圆角矩形或简单多边形外框）。"""

    def __init__(self, kind: str, *, bbox: tuple[float, float, float, float],
                 radius: float = 0.0, points: list[tuple[float, float]] | None = None):
        self.kind = kind
        self.bbox = bbox
        self.radius = radius
        self.points = points or []

    def contains_point(self, x: float, y: float, eps: float = 0.05) -> bool:
        x0, y0, x1, y1 = self.bbox
        if x < x0 - eps or x > x1 + eps or y < y0 - eps or y > y1 + eps:
            return False
        if self.kind == "rounded_rect":
            r = self.radius
            if r <= 0:
                return True
            cx = x0 + r if x < x0 + r else (x1 - r if x > x1 - r else x)
            cy = y0 + r if y < y0 + r else (y1 - r if y > y1 - r else y)
            return (x - cx) ** 2 + (y - cy) ** 2 <= (r + eps) ** 2
        return _point_in_polygon(x, y, self.points)

    def contains_bbox(self, box: tuple[float, float, float, float]) -> bool:
        x0, y0, x1, y1 = box
        if self.kind == "rounded_rect":
            return all(self.contains_point(x, y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)))
        if not self.points:
            return False
        # 多边形：角点、边中点都要在内，且 bbox 边不能穿越外框边
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            if not self.contains_point(x, y):
                return False
        for i in range(4):
            ax, ay = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))[i]
            bx, by = ((x1, y0), (x1, y1), (x0, y1), (x0, y0))[i]
            for t in (0.25, 0.5, 0.75):
                if not self.contains_point(ax + (bx - ax) * t, ay + (by - ay) * t):
                    return False
            for j in range(len(self.points)):
                cx, cy = self.points[j]
                dx, dy = self.points[(j + 1) % len(self.points)]
                if _segments_intersect((ax, ay), (bx, by), (cx, cy), (dx, dy)):
                    return False
        return True

    def to_dict(self) -> dict:
        d = {"kind": self.kind, "bbox": [round(v, 3) for v in self.bbox]}
        if self.kind == "rounded_rect":
            d["radius"] = round(self.radius, 3)
        else:
            d["points"] = [[round(x, 3), round(y, 3)] for x, y in self.points]
        return d


def _point_in_polygon(x: float, y: float, pts: list[tuple[float, float]]) -> bool:
    inside = False
    j = len(pts) - 1
    for i in range(len(pts)):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _orient(a, b, c) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segments_intersect(p1, p2, p3, p4) -> bool:
    d1, d2 = _orient(p3, p4, p1), _orient(p3, p4, p2)
    d3, d4 = _orient(p1, p2, p3), _orient(p1, p2, p4)
    return (d1 * d2 < 0) and (d3 * d4 < 0)


def _parse_outline(paths: list[list[Any]]) -> Outline | None:
    if not paths:
        return None
    # 目前只取第一条外框；多外框/挖空不在本检查器能力内
    path = paths[0]
    x0, y0, x1, y1 = 0.0, 0.0, 0.0, 0.0
    if path and path[0] == "R" and len(path) >= 4 and all(_is_num(v) for v in path[1:5]):
        x, y, w, h = (float(v) for v in path[1:5])
        radius = float(path[6]) if len(path) >= 7 and _is_num(path[6]) else 0.0
        # EDA R 路径：y 是上边，向下延伸 h（Y 向上坐标系）
        bbox = (x, y - h, x + w, y)
        return Outline("rounded_rect", bbox=bbox, radius=radius)
    pts = _path_points(path)
    bbox = _bbox_from_points(pts)
    if bbox is None:
        return None
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    if len(pts) >= 3:
        return Outline("polygon", bbox=bbox, points=pts)
    return None


# --------------------------------------------------------------------------- 快照解析
def _pad_local_bbox(pad: dict) -> tuple[float, float, float, float] | None:
    dp = pad.get("defaultPad") or {}
    path = dp.get("path")
    if path:
        bb = _bbox_from_points(_path_points(path))
        if bb:
            return bb
    if _is_num(pad.get("centerX")) and _is_num(pad.get("centerY")):
        cx, cy = float(pad["centerX"]), float(pad["centerY"])
        special = pad.get("specialPad") or []
        for sp in special:
            if isinstance(sp, dict) and sp.get("path"):
                bb = _bbox_from_points(_path_points(sp["path"]))
                if bb:
                    return bb
        if _is_num(dp.get("width")) and _is_num(dp.get("height")):
            w, h = float(dp["width"]), float(dp["height"])
            return (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
        hole = pad.get("hole") or {}
        if _is_num(hole.get("width")) and _is_num(hole.get("height")):
            w, h = float(hole["width"]), float(hole["height"])
            return (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
    return None


def _hole_size(pad: dict) -> float:
    hole = pad.get("hole") or {}
    if isinstance(hole, dict):
        w, h = hole.get("width"), hole.get("height")
        if _is_num(w) and _is_num(h) and float(w) > 0 and float(h) > 0:
            return max(float(w), float(h))
    return 0.0


def _parse_footprints(sections: list[list[dict]]) -> dict[str, dict]:
    fps: dict[str, dict] = {}
    for objs in sections:
        head = _find_head(objs, "FOOTPRINT")
        if not head or not head.get("uuid"):
            continue
        title = _find_title(objs)
        layers: dict[int, tuple[float, float, float, float]] = {}
        for o in objs:
            if "path" in o and "layerId" in o:
                lid = o.get("layerId")
                if lid not in _BODY_LAYERS:
                    continue
                bb = _bbox_from_points(_path_points(o["path"]))
                if bb:
                    layers[lid] = _bbox_union(layers.get(lid), bb)  # type: ignore[assignment]
        body = None
        for lid in _BODY_LAYERS:
            if lid in layers:
                body = _bbox_union(body, layers[lid])
        pads: list[dict] = []
        for o in objs:
            if "num" in o and "centerX" in o:
                pbb = _pad_local_bbox(o)
                if not pbb:
                    continue
                hole = _hole_size(o)
                pads.append({
                    "num": str(o.get("num", "")),
                    "layer": int(o.get("layerId") or 1),
                    "local_bbox": pbb,
                    "hole": hole,
                    "center": (float(o["centerX"]), float(o["centerY"])),
                })
        fps[str(head["uuid"])] = {"title": title, "body": body, "pads": pads}
    return fps


def _parse_board(objects: list[dict], fps: dict[str, dict]) -> dict:
    outline_paths: list[list[Any]] = []
    components_raw: list[dict] = []
    attrs_by_parent: dict[str, list[dict]] = {}
    strings: list[dict] = []

    for idx, o in enumerate(objects):
        if o.get("layerId") == 11 and "path" in o and isinstance(o.get("path"), list):
            outline_paths.append(o["path"])
        if "footprintPrimitives" in o and all(_is_num(o.get(k)) for k in ("x", "y")):
            cid = None
            if idx > 0 and objects[idx - 1].get("type") == "COMPONENT":
                cid = objects[idx - 1].get("id")
            components_raw.append({
                "id": cid,
                "x": float(o["x"]),
                "y": float(o["y"]),
                "angle": float(o.get("angle") or 0.0),
            })
        if "parentId" in o and "key" in o:
            attrs_by_parent.setdefault(str(o["parentId"]), []).append(o)
        if isinstance(o.get("text"), str) and o.get("layerId") in _SILK_LAYERS:
            strings.append({
                "kind": "string",
                "text": o["text"],
                "x": float(o.get("x") or 0.0),
                "y": float(o.get("y") or 0.0),
                "layer": int(o["layerId"]),
                "font_size": float(o.get("fontSize") or 20.0),
                "stroke_width": float(o.get("strokeWidth") or 0.0),
                "origin": str(o.get("origin") or "CENTER_MIDDLE"),
                "angle": float(o.get("angle") or 0.0),
            })

    outline = _parse_outline(outline_paths)
    if outline is None:
        raise LayoutCheckError("PCB 文件里没有找到 BOARD_OUTLINE 层的闭合板框")

    components: list[dict] = []
    for raw in components_raw:
        attrs = attrs_by_parent.get(raw["id"] or "", [])
        fp_uuid = None
        designator = raw["id"] or "?"
        for a in attrs:
            if a.get("key") == "Footprint":
                fp_uuid = a.get("value")
            elif a.get("key") == "Designator":
                designator = str(a.get("value") or designator)
                # 可见的原生位号也纳入丝印检查（隐藏的不管）
                visible = a.get("valueVisible", True) is not False and a.get("layerId") in _SILK_LAYERS
                if visible and _is_num(a.get("x")) and _is_num(a.get("y")):
                    strings.append({
                        "kind": "designator",
                        "text": designator,
                        "x": float(a["x"]),
                        "y": float(a["y"]),
                        "layer": int(a["layerId"]),
                        "font_size": float(a.get("fontSize") or 30.0),
                        "stroke_width": float(a.get("strokeWidth") or 0.0),
                        "origin": str(a.get("origin") or "LEFT_BOTTOM"),
                        "angle": float(a.get("angle") or 0.0),
                    })
        if not fp_uuid:
            continue
        fp = fps.get(str(fp_uuid))
        if not fp or not fp.get("body"):
            continue
        world_body = _transform_bbox(fp["body"], raw["x"], raw["y"], raw["angle"])
        pads_world: list[dict] = []
        for p in fp["pads"]:
            pbb = _transform_bbox(p["local_bbox"], raw["x"], raw["y"], raw["angle"])
            pc = _rotate(p["center"][0], p["center"][1], raw["angle"])
            pads_world.append({
                "num": p["num"],
                "layer": p["layer"],
                "bbox": pbb,
                "hole": p["hole"],
                "center": (raw["x"] + pc[0], raw["y"] + pc[1]),
            })
        title = fp.get("title") or ""
        components.append({
            "designator": designator,
            "footprint": title,
            "x": raw["x"],
            "y": raw["y"],
            "angle": raw["angle"],
            "bbox": world_body,
            "pads": pads_world,
            "is_connector": _is_connector(designator, title),
            "is_usb": _is_usb(title),
            "is_rework": _is_rework(designator, title, pads_world),
        })

    # 安装孔等板级焊盘（没有 component parent）也作为丝印避让对象
    board_holes: list[dict] = []
    for o in objects:
        if "num" in o and "centerX" in o and "parentId" not in o:
            pbb = _pad_local_bbox(o)
            if not pbb:
                continue
            hole = _hole_size(o) or 0.0
            board_holes.append({"num": str(o.get("num", "")), "layer": int(o.get("layerId") or 12),
                                "bbox": pbb, "hole": hole})

    return {
        "outline": outline,
        "components": sorted(components, key=lambda c: c["designator"]),
        "strings": strings,
        "board_holes": board_holes,
    }


def _is_connector(designator: str, footprint: str) -> bool:
    t = footprint.upper()
    if any(tok in t for tok in _CONNECTOR_TOKENS):
        return True
    return bool(re.match(r"^(J|P|CN)\d+$", designator.upper())) and ("TH_" in t or "SMD" in t)


def _is_usb(footprint: str) -> bool:
    t = footprint.upper()
    return "TYPE-C" in t or "USB-C" in t or "USB_C" in t


def _is_rework(designator: str, footprint: str, pads: list[dict]) -> bool:
    t = footprint.upper()
    if any(tok in t for tok in _REWORK_TOKENS):
        return True
    if _is_connector(designator, footprint):
        return True
    return any(p.get("hole", 0) > 0 for p in pads)


def load_snapshot(pcb_path: str | Path) -> dict:
    """读取 .epcb2，返回板框/器件/焊盘/丝印的抽象快照。"""
    path = Path(pcb_path).expanduser().resolve()
    if not path.is_file():
        raise LayoutCheckError(f"找不到 PCB 文件: {path}")
    sections = _read_sections(path)
    if not sections:
        raise LayoutCheckError(f"PCB 文件无法解析: {path}")
    fps = _parse_footprints(sections)
    board_objs: list[dict] | None = None
    for objs in reversed(sections):
        if _find_head(objs, "PCB"):
            board_objs = objs
            break
    if board_objs is None:
        raise LayoutCheckError(f"PCB 文件里没有 PCB 文档段: {path}")
    snap = _parse_board(board_objs, fps)
    snap["path"] = str(path)
    return snap


# --------------------------------------------------------------------------- 文字 bbox
def _char_width(ch: str, fs: float) -> float:
    if ord(ch) > 0x2E80:
        return fs
    if ch.isspace():
        return fs * 0.35
    return fs * 0.6


def text_bbox(item: dict) -> tuple[float, float, float, float]:
    text = str(item.get("text") or "")
    fs = float(item.get("font_size") or 20.0)
    sw = float(item.get("stroke_width") or 0.0)
    w = sum(_char_width(ch, fs) for ch in text) + sw
    h = fs + sw
    x, y = float(item.get("x") or 0.0), float(item.get("y") or 0.0)
    origin = str(item.get("origin") or "CENTER_MIDDLE").upper()
    if origin.startswith("CENTER"):
        lx0, lx1 = -w / 2, w / 2
    elif "RIGHT" in origin:
        lx0, lx1 = -w, 0.0
    else:  # LEFT
        lx0, lx1 = 0.0, w
    if "BOTTOM" in origin:
        ly0, ly1 = 0.0, h
    elif "TOP" in origin:
        ly0, ly1 = -h, 0.0
    else:
        ly0, ly1 = -h / 2, h / 2
    ang = float(item.get("angle") or 0.0)
    if abs(ang) < 1e-6:
        return (x + lx0, y + ly0, x + lx1, y + ly1)
    corners = [_rotate(px, py, ang) for px, py in ((lx0, ly0), (lx1, ly0), (lx1, ly1), (lx0, ly1))]
    xs = [x + c[0] for c in corners]
    ys = [y + c[1] for c in corners]
    return (min(xs), min(ys), max(xs), max(ys))


# --------------------------------------------------------------------------- 检查
def _overlap(a, b) -> tuple[float, float]:
    return (min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1]))


def _signed_gap(a, b) -> float:
    return max(a[0] - b[2], b[0] - a[2], a[1] - b[3], b[1] - a[3])


def _fmt_box(b) -> str:
    return f"x[{b[0]:.1f},{b[2]:.1f}] y[{b[1]:.1f},{b[3]:.1f}]"


def check_layout(snapshot: dict, rules: dict[str, float] | None = None) -> dict:
    """对快照跑 L1–L5，返回可落盘 JSON 的检查报告；不修改任何文件。"""
    rr = dict(DEFAULT_RULES)
    rr.update(rules or {})
    outline: Outline = snapshot["outline"]
    comps: list[dict] = snapshot["components"]
    findings: list[dict] = []

    def add(code: str, severity: str, message: str, **extra):
        item = {"code": code, "severity": severity, "message": message}
        item.update(extra)
        findings.append(item)

    # L1 外廓重叠
    for i in range(len(comps)):
        for j in range(i + 1, len(comps)):
            a, b = comps[i], comps[j]
            ox, oy = _overlap(a["bbox"], b["bbox"])
            if ox > 1e-6 and oy > 1e-6:
                add("overlap", "fail",
                    f"{a['designator']} 与 {b['designator']} 外廓重叠 {min(ox, oy):.1f}mil",
                    parts=[a["designator"], b["designator"]], overlap=[round(ox, 2), round(oy, 2)])

    # L2 邻件间隙（SMT 基线 20mil；返修件目标 40mil）
    for i in range(len(comps)):
        for j in range(i + 1, len(comps)):
            a, b = comps[i], comps[j]
            ox, oy = _overlap(a["bbox"], b["bbox"])
            if ox > 1e-6 and oy > 1e-6:
                continue  # 已在 L1 报
            gap = _signed_gap(a["bbox"], b["bbox"])
            if gap <= 0:
                gap = 0.0
            need = rr["rework_clearance_mil"] if (a["is_rework"] or b["is_rework"]) else rr["smt_clearance_mil"]
            tol = rr["tolerance_mil"]
            if gap < rr["smt_clearance_mil"] - tol:
                add("clearance", "fail",
                    f"{a['designator']} 与 {b['designator']} 间隙 {gap:.1f}mil < SMT 基线 {rr['smt_clearance_mil']:.0f}mil",
                    parts=[a["designator"], b["designator"]], gap_mil=round(gap, 2), required_mil=rr["smt_clearance_mil"])
            elif gap < need - tol:
                add("rework_clearance", "warn",
                    f"{a['designator']} 与 {b['designator']} 间隙 {gap:.1f}mil < 返修目标 {need:.0f}mil",
                    parts=[a["designator"], b["designator"]], gap_mil=round(gap, 2), required_mil=need)

    # L3 器件外廓被板框完整包住
    for c in comps:
        if not outline.contains_bbox(c["bbox"]):
            add("outside_board", "fail",
                f"{c['designator']} 外廓越出板框（或压到圆角弧线）: {_fmt_box(c['bbox'])}",
                parts=[c["designator"]])

    # L4 连接器贴边 / USB-C 开口朝外
    bx0, by0, bx1, by1 = outline.bbox
    for c in comps:
        if not c["is_connector"]:
            continue
        b = c["bbox"]
        sides = {
            "left": b[0] - bx0,
            "right": bx1 - b[2],
            "bottom": b[1] - by0,
            "top": by1 - b[3],
        }
        nearest = min(sides, key=sides.get)
        min_gap = sides[nearest]
        if min_gap > rr["connector_edge_max_mil"] + 1e-6:
            add("connector_not_on_edge", "fail",
                f"{c['designator']} 离最近板边 {min_gap:.1f}mil > {rr['connector_edge_max_mil']:.0f}mil（最近边 {nearest}）",
                parts=[c["designator"]], gap_mil=round(min_gap, 2))
        if c["is_usb"]:
            smd_pads = [p for p in c["pads"] if p["layer"] in (1, 2) and p["hole"] <= 0]
            if not smd_pads:
                add("usb_orientation_unknown", "warn",
                    f"{c['designator']} 找不到贴片信号焊盘，无法推断 USB-C 开口方向",
                    parts=[c["designator"]])
                continue
            px = sum(p["center"][0] for p in smd_pads) / len(smd_pads)
            py = sum(p["center"][1] for p in smd_pads) / len(smd_pads)
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            dx, dy = cx - px, cy - py
            if abs(dx) >= abs(dy):
                opening = "right" if dx > 0 else "left"
            else:
                opening = "top" if dy > 0 else "bottom"
            front_gap = sides[opening]
            ok = (front_gap <= rr["usb_open_edge_max_mil"] + 1e-6
                  and front_gap <= min_gap + rr["usb_open_edge_slack_mil"] + 1e-6)
            if not ok:
                add("usb_opening_away", "fail",
                    f"{c['designator']} 开口推断朝 {opening}，但该侧离板边 {front_gap:.1f}mil（最近边 {nearest} {min_gap:.1f}mil）",
                    parts=[c["designator"]], opening=opening,
                    front_gap_mil=round(front_gap, 2), nearest_side=nearest, nearest_gap_mil=round(min_gap, 2))

    # L5 丝印：越板框 / 压焊盘 / 文字互相重叠
    silk = []
    for s in snapshot["strings"]:
        txt = str(s.get("text") or "").strip()
        if not txt:
            continue
        bb = text_bbox(s)
        rec = dict(s)
        rec["bbox"] = bb
        silk.append(rec)
        if not outline.contains_bbox(bb):
            add("silk_outside", "fail",
                f"丝印「{txt}」越出板框（或压到圆角）: {_fmt_box(bb)}",
                text=txt, layer=s["layer"], bbox=[round(v, 2) for v in bb])

    for s in silk:
        layer = s["layer"]
        pads: list[dict] = list(snapshot.get("board_holes") or [])
        for c in comps:
            for p in c["pads"]:
                if layer == _TOP_SILK and p["layer"] in (1, 12):
                    pads.append({**p, "owner": c["designator"]})
                elif layer == _BOT_SILK and p["layer"] in (2, 12):
                    pads.append({**p, "owner": c["designator"]})
        for p in pads:
            ox, oy = _overlap(s["bbox"], p["bbox"])
            if ox > 0.5 and oy > 0.5:
                owner = p.get("owner", "HOLE")
                add("silk_over_pad", "fail",
                    f"丝印「{s['text']}」压住 {owner} 焊盘 {p['num']}（重叠 {min(ox, oy):.1f}mil）",
                    text=s["text"], pad=f"{owner}.{p['num']}", layer=layer,
                    overlap=[round(ox, 2), round(oy, 2)])

    for i in range(len(silk)):
        for j in range(i + 1, len(silk)):
            a, b = silk[i], silk[j]
            if a["layer"] != b["layer"]:
                continue
            ox, oy = _overlap(a["bbox"], b["bbox"])
            if ox > 0.5 and oy > 0.5:
                add("silk_text_overlap", "fail",
                    f"丝印「{a['text']}」与「{b['text']}」重叠（{min(ox, oy):.1f}mil）",
                    texts=[a["text"], b["text"]], layer=a["layer"],
                    overlap=[round(ox, 2), round(oy, 2)])

    # 分组汇总
    check_defs = [
        ("L1", "外廓重叠", lambda f: f["code"] == "overlap"),
        ("L2", "邻件/返修间隙", lambda f: f["code"] in ("clearance", "rework_clearance")),
        ("L3", "板框包住旋转外廓", lambda f: f["code"] == "outside_board"),
        ("L4", "连接器贴边/开口", lambda f: f["code"] in ("connector_not_on_edge", "usb_opening_away", "usb_orientation_unknown")),
        ("L5", "丝印避让", lambda f: f["code"] in ("silk_outside", "silk_over_pad", "silk_text_overlap")),
    ]
    checks = []
    for cid, name, pred in check_defs:
        items = [f for f in findings if pred(f)]
        fails = [f for f in items if f["severity"] == "fail"]
        warns = [f for f in items if f["severity"] == "warn"]
        status = "fail" if fails else ("warn" if warns else "pass")
        checks.append({"id": cid, "name": name, "status": status,
                       "findings": len(items), "fails": len(fails), "warns": len(warns)})
    fail_n = sum(1 for f in findings if f["severity"] == "fail")
    warn_n = sum(1 for f in findings if f["severity"] == "warn")
    return {
        "ok": fail_n == 0,
        "pcb": snapshot.get("path"),
        "rules": rr,
        "board": {"outline": outline.to_dict(), "bbox": [round(v, 3) for v in outline.bbox]},
        "summary": {
            "components": len(comps),
            "strings": len(silk),
            "checks": len(checks),
            "fails": fail_n,
            "warns": warn_n,
            "status": "fail" if fail_n else ("warn" if warn_n else "pass"),
        },
        "checks": checks,
        "findings": findings,
    }


def check_pcb_file(pcb_path: str | Path, rules: dict[str, float] | None = None) -> dict:
    return check_layout(load_snapshot(pcb_path), rules=rules)


# --------------------------------------------------------------------------- 定位工程文件
def find_pcb_files(workspace: str | Path) -> list[Path]:
    ws = Path(workspace).expanduser().resolve()
    if not ws.is_dir():
        return []
    return sorted(ws.glob("**/pcb/*.epcb2"), key=lambda p: p.stat().st_mtime, reverse=True)


def resolve_pcb(workspace: str | Path, board: str | None = None) -> Path | None:
    files = find_pcb_files(workspace)
    if not files:
        return None
    if board:
        needle = board.lower()
        for p in files:
            if p.stem.lower() == needle or needle in p.stem.lower() or needle in str(p.parent).lower():
                return p
        return None
    return files[0]