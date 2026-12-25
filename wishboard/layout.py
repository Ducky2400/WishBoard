"""离线布局 / DFA 检查：解析嘉立创 EDA 的 .epcb2，不依赖打开中的会话。

检查口径来自 skill/references/pcb-playbook.md：
- L1 外廓重叠（旋转后的封装世界 bbox）
- L2 邻件间隙：SMT 基线 20mil；返修件（连接器、SOT-23、THT 等）目标 40mil
- L3 器件外廓被板框（圆角矩形/多边形）完整包住
- L4 连接器贴边，USB-C 开口朝最近的板边
- L5 丝印越板框 / 压焊盘 / 文字互相重叠
- L6 布线角度：每段走线方向为 45° 的整数倍（0°/45°/90°/135°…）
- L7 转角：直角/回勾（≥89.5°）判 fail，>50° 的软折判 warn
- L8 工艺下限：过孔外径/内径、过孔与焊盘尺寸关系、线宽、丝印文字（对齐嘉立创常规多层工艺）
- L9 走线穿器件：同面器件本体范围内的非引脚出线（观感/返修提示，warn）
- L10 T 型分叉：分支端点搭在主线中段，或多段端点堆在同一点（非焊盘/过孔）
- L11 同网并行冗余：同一网络在同一层并排两条线（夹角 ≤5°、间距 <2W、纵向重叠 ≥20mil）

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
    "angle_tolerance_deg": 0.5,
    # 布线角度只判「可见段」：<2mil 微段是引擎在焊盘入口的台阶，单独统计不计违规
    "min_angle_check_length_mil": 2.0,
    # 工艺下限：嘉立创常规多层板（官方工艺表）→ 0.45mm 外径 / 0.2mm 内径 / 3.5mil 线宽
    "via_outer_min_mil": 17.7,
    "via_hole_min_mil": 7.9,
    "min_trace_width_mil": 3.5,
    "silk_height_min_mil": 32.0,
    "silk_stroke_min_mil": 6.0,
    # 转角：理想 45° 折；>45°+5° 记「软折」，≥89.5° 记直角/回勾（硬失败）
    "max_corner_turn_deg": 45.0,
    "corner_soft_tol_deg": 5.0,
    "corner_right_angle_deg": 89.5,
    # 转角只判「像样的段」：<5mil 是焊盘入口台阶，坐标取整后方向会跳，不能用来判转角
    "min_corner_length_mil": 5.0,
    # T 型分叉/端点落在别的线段上：判定容差
    "junction_tolerance_mil": 0.6,
    # 走线穿器件：器件本体 bbox 收缩量（避免丝印外框边界误判）
    "body_shrink_mil": 2.0,
    # 同网同层并行冗余：两条线夹角 ≤5°、横向间距 <2W、纵向重叠 ≥20mil 视为并行双线
    "parallel_angle_tol_deg": 5.0,
    "parallel_gap_widths": 2.0,
    "parallel_min_overlap_mil": 20.0,
    "parallel_min_length_mil": 20.0,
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
    tracks: list[dict] = []
    vias: list[dict] = []
    attrs_by_parent: dict[str, list[dict]] = {}
    strings: list[dict] = []

    for idx, o in enumerate(objects):
        if o.get("layerId") == 11 and "path" in o and isinstance(o.get("path"), list):
            outline_paths.append(o["path"])
        if all(k in o for k in ("startX", "startY", "endX", "endY")) and "partId" not in o:
            if all(_is_num(o.get(k)) for k in ("startX", "startY", "endX", "endY")):
                tracks.append({
                    "layer": int(o.get("layerId") or 0),
                    "net": str(o.get("netName") or ""),
                    "start": (float(o["startX"]), float(o["startY"])),
                    "end": (float(o["endX"]), float(o["endY"])),
                    "width_mil": float(o.get("width") or 0.0),
                })
        if all(k in o for k in ("centerX", "centerY", "viaDiameter", "holeDiameter")):
            if all(_is_num(o.get(k)) for k in ("centerX", "centerY", "viaDiameter", "holeDiameter")):
                vias.append({
                    "x": float(o["centerX"]),
                    "y": float(o["centerY"]),
                    "diameter_mil": float(o["viaDiameter"]),
                    "hole_mil": float(o["holeDiameter"]),
                    "net": str(o.get("netName") or ""),
                    "via_type": str(o.get("viaType") or "NORMAL"),
                })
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
        pad_layers = {int(p["layer"]) for p in pads_world}
        if 12 in pad_layers:
            side = "both"
        elif pad_layers and pad_layers <= {1}:
            side = "top"
        elif pad_layers and pad_layers <= {2}:
            side = "bottom"
        else:
            side = "unknown"
        components.append({
            "designator": designator,
            "footprint": title,
            "x": raw["x"],
            "y": raw["y"],
            "angle": raw["angle"],
            "bbox": world_body,
            "pads": pads_world,
            "side": side,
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
        "tracks": tracks,
        "vias": vias,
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


def _point_seg(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> tuple[float, float]:
    """点到线段的距离与投影参数 t（0..1）。"""
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 <= 1e-12:
        return math.hypot(px - x1, py - y1), 0.0
    t = ((px - x1) * dx + (py - y1) * dy) / l2
    tc = max(0.0, min(1.0, t))
    return math.hypot(px - (x1 + tc * dx), py - (y1 + tc * dy)), t


def _seg_crosses_rect(x1: float, y1: float, x2: float, y2: float, box) -> bool:
    """线段与矩形是否相交（Liang–Barsky 裁剪）。"""
    x0, y0, xa, ya = box
    dx, dy = x2 - x1, y2 - y1
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x1 - x0), (dx, xa - x1), (-dy, y1 - y0), (dy, ya - y1)):
        if abs(p) < 1e-12:
            if q < 0:
                return False
            continue
        r = q / p
        if p < 0:
            if r > t1:
                return False
            t0 = max(t0, r)
        else:
            if r < t0:
                return False
            t1 = min(t1, r)
    return t0 <= t1


def _pad_hit(pads: list[dict], x: float, y: float, layer: int) -> bool:
    for p in pads:
        if p.get("layer") not in (layer, 12) and layer != 12:
            continue
        b = p["bbox"]
        if b[0] - 0.5 <= x <= b[2] + 0.5 and b[1] - 0.5 <= y <= b[3] + 0.5:
            return True
    return False


def _component_side(c: dict) -> str:
    """器件装配面：贴片脚都在顶层→top、都在底层→bottom，含通孔脚→both。"""
    side = c.get("side")
    if side:
        return side
    layers = {int(p.get("layer") or 0) for p in c.get("pads") or []}
    if not layers:
        return "unknown"
    if 12 in layers or 11 in layers or 15 in layers:
        return "both"
    if layers == {1}:
        return "top"
    if layers == {2}:
        return "bottom"
    return "unknown"


def check_layout(snapshot: dict, rules: dict[str, float] | None = None) -> dict:
    """对快照跑 L1–L10，返回可落盘 JSON 的检查报告；不修改任何文件。"""
    rr = dict(DEFAULT_RULES)
    rr.update(rules or {})
    outline: Outline = snapshot["outline"]
    comps: list[dict] = snapshot["components"]
    tracks: list[dict] = list(snapshot.get("tracks") or [])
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

    # L6 布线角度：每段方向必须落在 45° 的整数倍方向（等价于 atan2(dy,dx) mod 45° ≈ 0）
    angle_tol = float(rr["angle_tolerance_deg"])
    min_len = float(rr["min_angle_check_length_mil"])
    off_groups: dict[tuple[int, str], dict] = {}
    micro: dict[int, dict] = {}
    for t in tracks:
        (x1, y1), (x2, y2) = t["start"], t["end"]
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length <= 1e-9:
            continue  # 零长度退化段不在角度检查内
        if length < min_len:
            g = micro.setdefault(int(t.get("layer") or 0), {"count": 0, "max_len": 0.0})
            g["count"] += 1
            g["max_len"] = max(g["max_len"], length)
            continue
        a = math.degrees(math.atan2(dy, dx)) % 45.0
        dev = min(a, 45.0 - a)
        if dev <= angle_tol + 1e-9:
            continue
        key = (int(t.get("layer") or 0), str(t.get("net") or ""))
        g = off_groups.setdefault(key, {"count": 0, "max_dev": 0.0, "sample": None})
        g["count"] += 1
        if dev > g["max_dev"]:
            g["max_dev"] = dev
            g["sample"] = [round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2)]
    for (layer, net), g in sorted(off_groups.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
        add("track_off_45", "fail",
            f"层 {layer} 网络 {net or '?'} 有 {g['count']} 段走线不在 45° 整数倍方向"
            f"（最大偏差 {g['max_dev']:.1f}°）",
            layer=layer, net=net, segments=g["count"],
            max_deviation_deg=round(g["max_dev"], 2), sample=g["sample"])
    for layer, g in sorted(micro.items()):
        add("track_micro_segment", "info",
            f"层 {layer} 有 {g['count']} 段 <{min_len:g}mil 微段（最长 {g['max_len']:.2f}mil），按口径不计入角度违规",
            layer=layer, segments=g["count"], max_length_mil=round(g["max_len"], 3))

    # 公共铜对象（L7/L9/L10 与 L8 共用）
    vias: list[dict] = list(snapshot.get("vias") or [])
    all_pads: list[dict] = list(snapshot.get("board_holes") or [])
    for c in comps:
        for p in c["pads"]:
            bb = p["bbox"]
            all_pads.append({
                "num": p["num"],
                "layer": p["layer"],
                "bbox": bb,
                "short_mil": min(bb[2] - bb[0], bb[3] - bb[1]),
                "owner": c["designator"],
            })
    via_pts = [(float(v.get("x") or 0.0), float(v.get("y") or 0.0),
                float(v.get("diameter_mil") or 0.0)) for v in vias]

    def _on_copper(px: float, py: float, layer: int) -> bool:
        if _pad_hit(all_pads, px, py, layer):
            return True
        return any(math.hypot(px - vx, py - vy) <= d / 2 + 0.5 for vx, vy, d in via_pts)

    # L7 转角：理想 45° 折；>50° 记软折（warn），≥89.5° 记直角/回勾（fail）
    max_turn = float(rr["max_corner_turn_deg"])
    soft_turn = max_turn + float(rr["corner_soft_tol_deg"])
    right_turn = float(rr["corner_right_angle_deg"])
    corner_len = float(rr["min_corner_length_mil"])
    verts: dict[tuple[int, str], dict[tuple[float, float], list[tuple[float, float]]]] = {}
    for t in tracks:
        (x1, y1), (x2, y2) = t["start"], t["end"]
        if math.hypot(x2 - x1, y2 - y1) < min_len:
            continue
        key = (int(t.get("layer") or 0), str(t.get("net") or ""))
        b = verts.setdefault(key, {})
        b.setdefault((round(x1, 2), round(y1, 2)), []).append((x2, y2))
        b.setdefault((round(x2, 2), round(y2, 2)), []).append((x1, y1))
    corner_groups: dict[tuple[int, str], dict] = {}
    soft_groups: dict[tuple[int, str], dict] = {}
    for (layer, net), b in verts.items():
        for (kx, ky), others in b.items():
            if len(others) != 2 or _on_copper(kx, ky, layer):
                continue
            (ax, ay), (bx, by) = others
            l1 = math.hypot(ax - kx, ay - ky)
            l2 = math.hypot(bx - kx, by - ky)
            if l1 < corner_len or l2 < corner_len:
                continue
            cosv = ((ax - kx) * (bx - kx) + (ay - ky) * (by - ky)) / (l1 * l2)
            ang = math.degrees(math.acos(max(-1.0, min(1.0, cosv))))
            turn = 180.0 - ang      # 0=直行，45=45°折，90=直角，180=原路回勾
            if turn <= max_turn + angle_tol + 1e-9:
                continue
            bucket = corner_groups if turn >= right_turn - angle_tol else soft_groups
            g = bucket.setdefault((layer, net), {"count": 0, "max": 0.0, "sample": None})
            g["count"] += 1
            if turn > g["max"]:
                g["max"] = turn
                g["sample"] = [round(kx, 1), round(ky, 1)]
    for (layer, net), g in sorted(corner_groups.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
        add("corner_right_angle", "fail",
            f"层 {layer} 网络 {net or '?'} 有 {g['count']} 处直角/回勾转角（最大 {g['max']:.1f}°；90° 与 180° 都禁用）",
            layer=layer, net=net, corners=g["count"], max_turn_deg=round(g["max"], 2), sample=g["sample"])
    for (layer, net), g in sorted(soft_groups.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
        add("corner_soft", "warn",
            f"层 {layer} 网络 {net or '?'} 有 {g['count']} 处转角 {g['max']:.1f}°（>50°，不走标准 45° 折，观感斜扭）",
            layer=layer, net=net, corners=g["count"], max_turn_deg=round(g["max"], 2), sample=g["sample"])

    # L9 走线穿器件：同面器件的本体范围内，不应有既非本器件焊盘出线、也非焊盘间互连的走线
    bottom_layer = 16 if any(int(t.get("layer") or 0) == 16 for t in tracks) else 2
    shrink = float(rr["body_shrink_mil"])
    through: dict[tuple[str, str], dict] = {}
    for c in comps:
        side = _component_side(c)
        if side not in ("top", "bottom"):
            continue
        layer = 1 if side == "top" else bottom_layer
        b = c["bbox"]
        box = (b[0] + shrink, b[1] + shrink, b[2] - shrink, b[3] - shrink)
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        for t in tracks:
            if int(t.get("layer") or 0) != layer or not t.get("net"):
                continue
            (x1, y1), (x2, y2) = t["start"], t["end"]
            if not _seg_crosses_rect(x1, y1, x2, y2, box):
                continue
            if _pad_hit(c["pads"], x1, y1, layer) or _pad_hit(c["pads"], x2, y2, layer):
                continue      # 焊盘出线 / 本器件两脚互连：属于正常连接
            g = through.setdefault((c["designator"], str(t.get("net") or "")), {"count": 0, "sample": None})
            g["count"] += 1
            if g["sample"] is None:
                g["sample"] = [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)]
    for (des, net), g in sorted(through.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
        add("track_through_component", "warn",
            f"{des} 本体下方有 {g['count']} 段网络 {net or '?'} 走线穿过（同面器件体内走线，影响观感与返修空间）",
            part=des, net=net, segments=g["count"], sample=g["sample"])

    # L10 T 型分叉：端点落在别的走线中段（分支搭在主线上），或 ≥3 段端点堆在同一点
    jtol = float(rr["junction_tolerance_mil"])
    jgroups: dict[tuple[int, str], list[dict]] = {}
    for idx, t in enumerate(tracks):
        (x1, y1), (x2, y2) = t["start"], t["end"]
        if not t.get("net") or math.hypot(x2 - x1, y2 - y1) < min_len:
            continue
        key = (int(t.get("layer") or 0), str(t.get("net") or ""))
        jgroups.setdefault(key, []).append({"i": idx, "p1": (x1, y1), "p2": (x2, y2)})
    tee_hits: dict[tuple[int, str], dict] = {}
    for (layer, net), segs in jgroups.items():
        for s in segs:
            for px, py in (s["p1"], s["p2"]):
                if _on_copper(px, py, layer):
                    continue
                interior = coincident = 0
                for o in segs:
                    if o["i"] == s["i"]:
                        continue
                    d, tt = _point_seg(px, py, *o["p1"], *o["p2"])
                    if d > jtol:
                        continue
                    if 1e-6 < tt < 1 - 1e-6:
                        interior += 1
                    else:
                        coincident += 1
                if interior >= 1 or coincident >= 2:
                    g = tee_hits.setdefault((layer, net), {"count": 0, "sample": None})
                    g["count"] += 1
                    if g["sample"] is None:
                        g["sample"] = [round(px, 1), round(py, 1)]
    for (layer, net), g in sorted(tee_hits.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
        add("track_t_junction", "warn",
            f"层 {layer} 网络 {net or '?'} 有 {g['count']} 处 T 型分叉（分支端点搭在主线/多段端点重合，非焊盘非过孔）",
            layer=layer, net=net, junctions=g["count"], sample=g["sample"])

    # L11 同网同层并行冗余：同一网络在同一层并排两条线（夹角小、间距 <2W、纵向有重叠）
    p_ang = math.sin(math.radians(float(rr["parallel_angle_tol_deg"])))
    p_gap = float(rr["parallel_gap_widths"])
    p_ov = float(rr["parallel_min_overlap_mil"])
    p_len = float(rr["parallel_min_length_mil"])
    pgroups: dict[tuple[int, str], list[dict]] = {}
    for t in tracks:
        if not t.get("net"):
            continue
        (x1, y1), (x2, y2) = t["start"], t["end"]
        L = math.hypot(x2 - x1, y2 - y1)
        if L < p_len:
            continue
        pgroups.setdefault((int(t.get("layer") or 0), str(t["net"])), []).append({
            "p1": (x1, y1), "p2": (x2, y2), "len": L,
            "ux": (x2 - x1) / L, "uy": (y2 - y1) / L,
            "w": float(t.get("width_mil") or 0.0),
        })
    parallel: dict[tuple[int, str], dict] = {}
    for (layer, net), segs in pgroups.items():
        for i in range(len(segs)):
            a = segs[i]
            for j in range(i + 1, len(segs)):
                b = segs[j]
                # 共端点视为同一条折线的两段，不算并行双线
                if min(math.hypot(a["p1"][0] - b["p1"][0], a["p1"][1] - b["p1"][1]),
                       math.hypot(a["p1"][0] - b["p2"][0], a["p1"][1] - b["p2"][1]),
                       math.hypot(a["p2"][0] - b["p1"][0], a["p2"][1] - b["p1"][1]),
                       math.hypot(a["p2"][0] - b["p2"][0], a["p2"][1] - b["p2"][1])) <= 0.5:
                    continue
                if abs(a["ux"] * b["uy"] - a["uy"] * b["ux"]) > p_ang:
                    continue
                mx = (b["p1"][0] + b["p2"][0]) / 2
                my = (b["p1"][1] + b["p2"][1]) / 2
                d = abs((mx - a["p1"][0]) * (-a["uy"]) + (my - a["p1"][1]) * a["ux"])
                wmax = max(a["w"], b["w"]) or 10.0
                if d <= 0.2 * wmax or d > p_gap * wmax:
                    continue
                t1 = (b["p1"][0] - a["p1"][0]) * a["ux"] + (b["p1"][1] - a["p1"][1]) * a["uy"]
                t2 = (b["p2"][0] - a["p1"][0]) * a["ux"] + (b["p2"][1] - a["p1"][1]) * a["uy"]
                ov = min(max(t1, t2), a["len"]) - max(min(t1, t2), 0.0)
                if ov < p_ov:
                    continue
                g = parallel.setdefault((layer, net), {"count": 0, "sample": None})
                g["count"] += 1
                if g["sample"] is None:
                    g["sample"] = [round(a["p1"][0], 1), round(a["p1"][1], 1),
                                   round(b["p1"][0], 1), round(b["p1"][1], 1)]
    for (layer, net), g in sorted(parallel.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
        add("track_parallel_same_net", "warn",
            f"层 {layer} 网络 {net or '?'} 有 {g['count']} 对同网并行冗余走线（间距 <{p_gap:g}W、重叠 ≥{p_ov:g}mil）",
            layer=layer, net=net, pairs=g["count"], sample=g["sample"])

    # L8 工艺下限：过孔 / 线宽 / 丝印（嘉立创常规多层工艺，官方工艺表）

    # 8.1 过孔外径 / 内径：按 (外径, 内径) 组合聚合，避免几百条重复发现
    via_groups: dict[tuple[float, float], dict] = {}
    for v in vias:
        key = (round(float(v.get("diameter_mil") or 0.0), 2), round(float(v.get("hole_mil") or 0.0), 2))
        g = via_groups.setdefault(key, {"count": 0, "nets": set(), "sample": None})
        g["count"] += 1
        g["nets"].add(v.get("net") or "?")
        if g["sample"] is None:
            g["sample"] = [round(float(v.get("x") or 0.0), 1), round(float(v.get("y") or 0.0), 1)]
    for (d, h), g in sorted(via_groups.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
        if d and d < rr["via_outer_min_mil"] - 1e-6:
            add("via_outer_too_small", "fail",
                f"{g['count']} 个过孔外径 {d:g}mil < 工艺下限 {rr['via_outer_min_mil']:.1f}mil（0.45mm），涉及 {len(g['nets'])} 个网络",
                via_diameter_mil=d, via_hole_mil=h, count=g["count"],
                nets=sorted(g["nets"])[:6], sample=g["sample"])
        if h and h < rr["via_hole_min_mil"] - 1e-6:
            add("via_hole_too_small", "fail",
                f"{g['count']} 个过孔内径 {h:g}mil < 工艺下限 {rr['via_hole_min_mil']:.1f}mil（0.2mm）",
                via_diameter_mil=d, via_hole_mil=h, count=g["count"], sample=g["sample"])

    # 8.2 过孔大于所在焊盘（非 HDI 禁止 via-in-pad：铜会外溢到焊盘两侧间隙）
    in_pad: list[dict] = []
    for v in vias:
        vx, vy = float(v.get("x") or 0.0), float(v.get("y") or 0.0)
        d = float(v.get("diameter_mil") or 0.0)
        if d <= 0:
            continue
        for p in all_pads:
            x0, y0, x1, y1 = p["bbox"]
            if x0 - 1e-6 <= vx <= x1 + 1e-6 and y0 - 1e-6 <= vy <= y1 + 1e-6:
                short = p.get("short_mil")
                if short is None:
                    short = min(x1 - x0, y1 - y0)
                if d > short + 1e-6:
                    in_pad.append({"owner": p.get("owner", "HOLE"), "num": p["num"],
                                   "via_diameter_mil": round(d, 2), "pad_short_mil": round(short, 2)})
                break
    for item in in_pad[:20]:
        add("via_in_pad", "fail",
            f"{item['owner']}.{item['num']} 焊盘短边 {item['pad_short_mil']:g}mil < 过孔外径 {item['via_diameter_mil']:g}mil（via-in-pad，铜会外溢）",
            **item)
    if len(in_pad) > 20:
        add("via_in_pad", "fail",
            f"另有 {len(in_pad) - 20} 个过孔大于所在焊盘（已省略明细）",
            count=len(in_pad) - 20)

    # 8.3 走线宽度下限（只查有网络的铜线，丝印线不带网络）
    thin: dict[float, dict] = {}
    for t in tracks:
        w = float(t.get("width_mil") or 0.0)
        if not t.get("net") or w <= 0:
            continue
        if w < rr["min_trace_width_mil"] - 1e-6:
            g = thin.setdefault(round(w, 2), {"count": 0, "layers": set(), "nets": set()})
            g["count"] += 1
            g["layers"].add(int(t.get("layer") or 0))
            g["nets"].add(t["net"])
    for w, g in sorted(thin.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
        add("track_too_thin", "fail",
            f"{g['count']} 段走线宽 {w:g}mil < 工艺下限 {rr['min_trace_width_mil']:g}mil（层 {sorted(g['layers'])}）",
            width_mil=w, segments=g["count"], layers=sorted(g["layers"]), nets=sorted(g["nets"])[:6])

    # 8.4 丝印文字：字高 / 线宽（低于下限会被印糊，按 warn 提示）
    tiny_text = [s for s in silk if float(s.get("font_size") or 0) < rr["silk_height_min_mil"] - 1e-6]
    if tiny_text:
        add("silk_text_too_small", "warn",
            f"{len(tiny_text)} 处丝印字高 < {rr['silk_height_min_mil']:.0f}mil（最小 {min(float(s.get('font_size') or 0) for s in tiny_text):g}mil），印刷可能糊字",
            count=len(tiny_text), texts=[s["text"] for s in tiny_text[:6]])
    thin_stroke = [s for s in silk
                   if 0 < float(s.get("stroke_width") or 0) < rr["silk_stroke_min_mil"] - 1e-6]
    if thin_stroke:
        add("silk_stroke_too_thin", "warn",
            f"{len(thin_stroke)} 处丝印笔画 < {rr['silk_stroke_min_mil']:.0f}mil，印刷可能断线",
            count=len(thin_stroke), texts=[s["text"] for s in thin_stroke[:6]])

    # 分组汇总
    check_defs = [
        ("L1", "外廓重叠", lambda f: f["code"] == "overlap"),
        ("L2", "邻件/返修间隙", lambda f: f["code"] in ("clearance", "rework_clearance")),
        ("L3", "板框包住旋转外廓", lambda f: f["code"] == "outside_board"),
        ("L4", "连接器贴边/开口", lambda f: f["code"] in ("connector_not_on_edge", "usb_opening_away", "usb_orientation_unknown")),
        ("L5", "丝印避让", lambda f: f["code"] in ("silk_outside", "silk_over_pad", "silk_text_overlap")),
        ("L6", "布线角度（45° 整数倍）", lambda f: f["code"] == "track_off_45"),
        ("L7", "转角（禁直角/回勾，软折提示）", lambda f: f["code"] in ("corner_right_angle", "corner_soft")),
        ("L8", "工艺下限（过孔/线宽/丝印）", lambda f: f["code"] in (
            "via_outer_too_small", "via_hole_too_small", "via_in_pad",
            "track_too_thin", "silk_text_too_small", "silk_stroke_too_thin")),
        ("L9", "走线穿器件", lambda f: f["code"] == "track_through_component"),
        ("L10", "T 型分叉", lambda f: f["code"] == "track_t_junction"),
        ("L11", "同网并行冗余", lambda f: f["code"] == "track_parallel_same_net"),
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
            "tracks": len(tracks),
            "vias": len(vias),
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