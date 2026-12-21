"""BoardSpec：需求规格与 A 类必答字段（充分性门 + 决策卡）。

规则（与 AGENTS.md / docs/architecture.md 一致）：
- 不设题数上限，设充分性门：影响电路正确、可制造、结构兼容、成本的未知项（A 类）必须问到明确；
- 用户选择或明确接受推荐默认值后，字段记为 resolved；
- 必答项全部解决且无阻塞冲突，才允许进入 A 级生成。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any


def _opt(value: str, label: str, tradeoff: str, recommended: bool = False) -> dict:
    return {"value": value, "label": label, "tradeoff": tradeoff, "recommended": recommended}


# --------------------------------------------------------------------------- A 类必答字段表
A_FIELDS: list[dict[str, Any]] = [
    {
        "field": "power.input",
        "title": "供电方式",
        "question": "这块板子怎么供电？",
        "why": "决定输入保护、充电管理与稳压链路。",
        "type": "single",
        "options": [
            _opt("usb_c_5v", "USB Type-C 5V 供电", "最通用、成本低；需要 5V 电源适配器或电脑口", True),
            _opt("li_ion_battery", "锂电池供电（带充电）", "便携；需要充电管理与电池保护，体积更大"),
            _opt("dc_12v", "12V 直流输入", "适合驱动类负载；需降压，注意散热"),
            _opt("other", "其他（请补充说明）", "例如太阳能、纽扣电池、PoE"),
        ],
    },
    {
        "field": "power.load_current_ma",
        "title": "最大负载电流",
        "question": "整板最大工作电流大概多少？",
        "why": "决定用 LDO 还是开关电源（Buck），以及走线宽度与连接器选型。",
        "type": "single",
        "options": [
            _opt("under_300", "300mA 以内", "LDO 足够，最简单、最安静", True),
            _opt("300_1000", "0.3A – 1A", "视压差决定 LDO 或 Buck，需要核算发热"),
            _opt("1000_2000", "1A – 2A", "建议 Buck；LDO 压差大时会严重发热"),
            _opt("above_2000", "2A 以上", "需要开关电源与大电流连接器，可能要外置驱动"),
        ],
    },
    {
        "field": "mcu",
        "title": "主控方案",
        "question": "用哪类主控？",
        "why": "决定原理图核心、调试接口、引脚预算与程序烧录方式。",
        "type": "single",
        "options": [
            _opt("esp32_c3_mini", "ESP32-C3-MINI 模组", "带 Wi-Fi/BLE，模组化免射频设计，成本低", True),
            _opt("esp32_s3", "ESP32-S3 模组", "性能更强、接口更多，成本与功耗更高"),
            _opt("stm32f103", "STM32F103C8T6 最小系统", "经典 MCU，无无线，适合纯控制"),
            _opt("none", "不需要主控", "纯电源/模拟/逻辑电路"),
            _opt("other", "其他（请补充说明）", "例如 CH32V003、RP2040"),
        ],
    },
    {
        "field": "peripherals",
        "title": "功能外设",
        "question": "板子上需要哪些功能模块？（可多选）",
        "why": "决定要拼装哪些电路积木、总线占用与引脚分配。",
        "type": "multi",
        "options": [
            _opt("sht3x_temp_humidity", "温湿度传感器（SHT3x 系 I2C）", "环境监测常用，需 I2C 上拉", True),
            _opt("oled_i2c", "0.96 寸 I2C OLED 显示", "直观显示数据，占 I2C 与少量空间"),
            _opt("buttons_led", "按键 + 指示灯", "最基础的人机交互，成本极低", True),
            _opt("buzzer", "蜂鸣器", "声音提醒，注意驱动电流"),
            _opt("ws2812_rgb", "WS2812 RGB 灯", "炫酷指示，功耗与电源去耦需注意"),
            _opt("light_sensor", "光照传感器（BH1750 等）", "环境光检测"),
            _opt("gpio_header", "GPIO 排针引出", "方便扩展与调试"),
            _opt("other", "其他（请补充说明）", "在补充说明中写清楚型号与数量"),
        ],
    },
    {
        "field": "interfaces",
        "title": "对外接口与调试",
        "question": "需要哪些对外接口或调试口？（可多选）",
        "why": "决定连接器选型、ESD/保护与板边布局。",
        "type": "multi",
        "options": [
            _opt("usb_power", "USB Type-C 供电口", "与供电方式对应", True),
            _opt("uart_debug", "UART 调试排针", "下载/日志，最省事的调试手段", True),
            _opt("swd_header", "SWD 烧录调试口", "STM32 等 MCU 常用"),
            _opt("i2c_header", "I2C 扩展排座", "外接传感器或模块"),
            _opt("gpio_header", "GPIO 排针", "通用扩展"),
            _opt("none", "不需要额外接口", "仅板载功能"),
        ],
    },
    {
        "field": "mechanical.size_max_mm",
        "title": "外形尺寸上限",
        "question": "板子最大外形尺寸是多少毫米？（例如 40x30）",
        "why": "决定能否放下所选积木、连接器是否冲突以及是否需要缩小选型。",
        "type": "text",
        "placeholder": "长x宽，单位 mm，例如 40x30",
        "options": [],
    },
    {
        "field": "mechanical.mounting",
        "title": "安装方式",
        "question": "板子怎么固定？",
        "why": "决定安装孔数量/位置与是否占用布局空间。",
        "type": "single",
        "options": [
            _opt("2x_m2.5", "2 个 M2.5 安装孔", "够用、省空间", True),
            _opt("4x_m2.5", "4 个 M2.5 安装孔", "固定更稳，占用四角空间"),
            _opt("4x_m3", "4 个 M3 安装孔", "适合较大板或外壳柱"),
            _opt("no_holes", "不打安装孔", "依赖外壳卡槽或胶固定"),
        ],
    },
    {
        "field": "mechanical.enclosure",
        "title": "外壳条件",
        "question": "板子会装进什么样的外壳？",
        "why": "影响连接器朝向、板边净空与限高（尤其带屏或模组天线时）。",
        "type": "single",
        "options": [
            _opt("open_board", "裸板使用，无外壳", "最自由", True),
            _opt("standard_box", "标准公模外壳", "需按外壳尺寸与开孔定位接口"),
            _opt("custom_enclosure", "已有/定制外壳", "请在补充说明中给出内腔尺寸与开孔位置"),
        ],
    },
    {
        "field": "budget_cny",
        "title": "单板 BOM 成本上限",
        "question": "单板物料成本希望控制在多少？",
        "why": "决定器件档位、是否选用扩展库料号与是否上 SMT 贴片。",
        "type": "single",
        "options": [
            _opt("under_20", "20 元以内", "极致成本，选料受限"),
            _opt("20_50", "20 – 50 元", "常见物联网小板的合理区间", True),
            _opt("50_100", "50 – 100 元", "可用更好的模组/传感器"),
            _opt("100_plus", "100 元以上 / 不设上限", "性能优先"),
        ],
    },
    {
        "field": "environment",
        "title": "使用环境",
        "question": "板子主要在什么环境下使用？",
        "why": "决定防护、ESD、温湿度范围与是否需要防水/防反接。",
        "type": "single",
        "options": [
            _opt("indoor", "室内常压常温", "常规设计即可", True),
            _opt("portable", "便携/电池供电场景", "注意低功耗与充电安全"),
            _opt("outdoor", "户外/潮湿环境", "需考虑防护、凝露与温度范围"),
            _opt("industrial", "工业/强干扰环境", "需加强 ESD/浪涌防护与隔离"),
        ],
    },
]

A_FIELD_MAP: dict[str, dict[str, Any]] = {f["field"]: f for f in A_FIELDS}

# 阻塞性冲突规则（示例级，可扩展）
CONFLICT_RULES = [
    {
        "id": "C1",
        "desc": "USB-C 5V 供电带 2A 以上负载：5V 输入需大电流开关电源且超出普通 USB 口能力",
        "when": {"power.input": {"usb_c_5v"}, "power.load_current_ma": {"above_2000"}},
        "fix": "改用 12V 输入 + Buck，或把大电流负载放到外置驱动模块上",
    },
    {
        "id": "C2",
        "desc": "锂电池供电却未提供充电/电源输入方式（USB-C）",
        "when": {"power.input": {"li_ion_battery"}},
        "needs_any": {"interfaces": {"usb_power"}},
        "fix": "增加 USB Type-C 充电口，或在补充说明中给出其他充电方式",
    },
]


def new_spec(wish: str) -> dict[str, Any]:
    return {
        "version": 1,
        "wish": wish,
        "fields": {},
        "answers": {},  # field -> {"value": ..., "source": "user"|"default"}
        "notes": "",
        "locked": [],
    }


def get_field(spec: dict, path: str) -> Any:
    return spec.get("fields", {}).get(path)


def set_field(spec: dict, path: str, value: Any, source: str = "user") -> dict:
    if path not in A_FIELD_MAP and not path.startswith("custom."):
        raise KeyError(f"未知字段：{path}")
    spec.setdefault("fields", {})[path] = value
    spec.setdefault("answers", {})[path] = {"value": value, "source": source}
    return spec


def _missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and not value.strip():
        return True
    if isinstance(value, (list, tuple)) and len(value) == 0:
        return True
    return False


def completeness(spec: dict) -> dict:
    fields = spec.get("fields", {})
    missing: list[str] = []
    for f in A_FIELDS:
        if _missing(fields.get(f["field"])):
            missing.append(f["field"])
    resolved = len(A_FIELDS) - len(missing)
    return {
        "total": len(A_FIELDS),
        "resolved": resolved,
        "ratio": round(resolved / len(A_FIELDS), 3),
        "missing": missing,
        "complete": not missing,
    }


def check_conflicts(spec: dict) -> list[dict]:
    """返回命中的冲突列表；空列表表示无阻塞冲突。"""
    fields = spec.get("fields", {})
    hits: list[dict] = []
    for rule in CONFLICT_RULES:
        when = rule.get("when", {})
        matched = True
        for key, allowed in when.items():
            val = fields.get(key)
            if isinstance(val, list):
                if not (set(val) & set(allowed)):
                    matched = False
                    break
            elif val not in allowed:
                matched = False
                break
        if not matched:
            continue
        needs_any = rule.get("needs_any")
        if needs_any:
            for key, allowed in needs_any.items():
                val = fields.get(key)
                ok = bool(set(val) & set(allowed)) if isinstance(val, list) else (val in allowed)
                if not ok:
                    hits.append({"id": rule["id"], "desc": rule["desc"], "fix": rule["fix"]})
                    break
        else:
            hits.append({"id": rule["id"], "desc": rule["desc"], "fix": rule["fix"]})
    return hits


def decision_card(spec: dict) -> dict:
    """根据缺失的 A 类字段生成决策卡（不截断、不设题数上限）。"""
    comp = completeness(spec)
    questions: list[dict] = []
    for path in comp["missing"]:
        meta = A_FIELD_MAP[path]
        if meta["type"] == "multi":
            recommended = [o["value"] for o in meta.get("options", []) if o.get("recommended")]
        else:
            recommended = next((o["value"] for o in meta.get("options", []) if o.get("recommended")), None)
        questions.append({
            "field": meta["field"],
            "title": meta["title"],
            "question": meta["question"],
            "why": meta["why"],
            "type": meta["type"],
            "options": meta.get("options", []),
            "placeholder": meta.get("placeholder"),
            "recommended": recommended,
            "required": True,
        })
    return {
        "wish": spec.get("wish", ""),
        "completeness": comp,
        "questions": questions,
        "conflicts": check_conflicts(spec),
        "ready_to_generate": comp["complete"] and not check_conflicts(spec),
    }


def apply_answers(spec: dict, answers: dict[str, Any]) -> dict:
    for path, value in answers.items():
        set_field(spec, path, value, source="user")
    return spec


def apply_defaults(spec: dict) -> dict:
    """对尚未回答的 A 类字段采用推荐默认值（source=default，可在报告中追溯）。"""
    for f in A_FIELDS:
        if _missing(spec.get("fields", {}).get(f["field"])):
            if f["type"] == "multi":
                recs = [o["value"] for o in f.get("options", []) if o.get("recommended")]
                if recs:
                    set_field(spec, f["field"], recs, source="default")
                continue
            rec = next((o["value"] for o in f.get("options", []) if o.get("recommended")), None)
            if rec is not None:
                set_field(spec, f["field"], rec, source="default")
    return spec


# --------------------------------------------------------------------------- 文件读写
def load_spec(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_spec(spec: dict, path: str | Path) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")


def validate_structured(spec: dict) -> list[str]:
    """检查已填值是否在枚举范围内。返回错误信息列表。"""
    errors: list[str] = []
    fields = spec.get("fields", {})
    for f in A_FIELDS:
        val = fields.get(f["field"])
        if _missing(val):
            continue
        if f["type"] == "single" and f.get("options"):
            allowed = {o["value"] for o in f["options"]}
            if val not in allowed:
                errors.append(f"{f['field']}: 值 {val!r} 不在允许枚举内 {sorted(allowed)}")
        if f["type"] == "multi" and f.get("options"):
            allowed = {o["value"] for o in f["options"]}
            bad = [v for v in val if v not in allowed] if isinstance(val, list) else [val]
            if bad:
                errors.append(f"{f['field']}: 含非法值 {bad}")
    return errors


def clone(spec: dict) -> dict:
    return copy.deepcopy(spec)