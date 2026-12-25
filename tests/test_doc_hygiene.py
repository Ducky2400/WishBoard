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


def test_skill_has_45_degree_routing_and_no_arbitrary_schematic_limits():
    pcb = (ROOT / "skill" / "references" / "pcb-playbook.md").read_text(encoding="utf-8")
    assert "45° 的整数倍" in pcb and "L6" in pcb
    sch = (ROOT / "skill" / "references" / "schematic-playbook.md").read_text(encoding="utf-8")
    checklist = (ROOT / "skill" / "references" / "checklists.md").read_text(encoding="utf-8")
    ref = (ROOT / "docs" / "reference-candis-s31.md").read_text(encoding="utf-8")
    for text in (sch, checklist):
        assert "2–4 块" not in text
        assert "> 50 个" not in text and "> 3 块" not in text
        assert "不设块数上限" in text or "不设固定数量上限" in text
    assert "多页" in sch and "按功能" in sch
    assert "自适应贴合" in sch and "穿插" in sch and "自适应贴合" in checklist
    # 块框必须按渲染可见外廓贴边：导线端点/网络标签全文/像素级复检/整体对齐都要写进规范
    for text in (sch, checklist):
        assert "可见外廓" in text
        assert "整体对齐" in text
        assert "像素级" in text
    assert "竖排" in sch
    assert "每页用 A4 图框" not in sch  # 图幅可按内容合理选择，不把 A4 写死
    assert "A4 图框与标题栏完整" not in checklist
    assert "A4 图纸与标题栏" not in sch
    assert "2–4 块" not in ref and "超过约 50 个" not in ref
    assert "页面密度阈值" not in ref