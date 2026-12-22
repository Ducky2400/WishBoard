"""文档卫生测试：Skill / 知识库只留通用规范，不回流示范板调试过程数据。"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_FORBIDDEN = {
    "临时 home 编号": r"\bhome\d+\b",
    "运行产物临时路径": r"(?<!\.wishboard/)\bruns[/\\]",
    "成串坐标赋值": r"(?<![A-Za-z0-9_])(?:x|y)\s*=\s*-?\d",
    "成对坐标元组": r"\(\s*-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?\s*\)",
    "历史调试指标": r"\b(?:5161\.66|6380\.35|3770\.54|5531\.15)\b",
    "旧版/试错痕迹": r"旧版|作废|反面数据|试错",
}


def _doc_files():
    return sorted(Path(ROOT / "skill").rglob("*.md")) + [ROOT / "kb" / "registry.json"]


def test_skill_and_kb_have_no_temporary_debug_residue():
    offenders = []
    for path in _doc_files():
        text = path.read_text(encoding="utf-8")
        for label, pat in _FORBIDDEN.items():
            for m in re.finditer(pat, text):
                line = text[:m.start()].count("\n") + 1
                snippet = text[max(0, m.start() - 25):m.end() + 25].replace("\n", " ")
                offenders.append(f"{path.relative_to(ROOT)}:{line} [{label}] …{snippet}…")
    assert not offenders, "Skill/registry 中残留调试数据或试错痕迹：\n" + "\n".join(offenders)


def test_registry_layout_ref_is_concise():
    data = json.loads((ROOT / "kb" / "registry.json").read_text(encoding="utf-8"))
    block = next(b for b in data["blocks"] if b["id"] == "layout_usb_c_edge")
    ref = block["provenance"]["ref"]
    assert len(ref) <= 180, f"layout_usb_c_edge provenance.ref 过长（{len(ref)} 字），应只留来源与验证说明"
    assert "C165948" not in ref and "24mil" not in ref and "mil" not in ref
    assert "examples/usb_c_3v3_breakout" in ref


def test_lceda_api_notes_cover_4_1_128_pitfalls():
    notes = (ROOT / "skill" / "references" / "lceda-api-notes.md").read_text(encoding="utf-8")
    assert "引脚坐标处补折线顶点/端点" in notes
    assert "CHECKFLOATPIN" in notes
    assert "pcb_PrimitiveString" in notes
    assert "CENTER_MIDDLE" in notes
    assert "layout-check" in notes


def test_skill_documents_layout_check_entry():
    for rel in ("skill/SKILL.md", "skill/references/pcb-playbook.md", "skill/references/checklists.md"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "layout-check" in text, f"{rel} 未提及 layout-check"
    notes = (ROOT / "skill" / "references" / "lceda-api-notes.md").read_text(encoding="utf-8")
    assert "CHECKFLOATPIN" in notes and "pcb_PrimitiveString" in notes