import pytest

from wishboard.spec import (
    A_FIELDS,
    apply_answers,
    apply_defaults,
    check_conflicts,
    completeness,
    decision_card,
    new_spec,
    set_field,
    validate_structured,
)


def _complete_answers():
    answers = {}
    for f in A_FIELDS:
        if f["type"] == "text":
            answers[f["field"]] = "40x30"
        else:
            rec = next(o["value"] for o in f["options"] if o.get("recommended"))
            answers[f["field"]] = rec
    return answers


def test_fresh_spec_asks_all_a_fields_without_cap():
    card = decision_card(new_spec("做个提醒我浇花的装置"))
    assert len(A_FIELDS) == 10
    assert len(card["questions"]) == 10  # 不设题数上限
    assert all(q["required"] for q in card["questions"])
    assert card["completeness"]["complete"] is False
    assert card["ready_to_generate"] is False


def test_partial_answers_not_ready():
    spec = new_spec("x")
    apply_answers(spec, {"power.input": "usb_c_5v", "mcu": "esp32_c3_mini"})
    card = decision_card(spec)
    assert card["completeness"]["resolved"] == 2
    assert len(card["questions"]) == 8
    assert not card["ready_to_generate"]


def test_full_answers_ready_to_generate():
    spec = new_spec("x")
    apply_answers(spec, _complete_answers())
    card = decision_card(spec)
    assert card["completeness"]["complete"] is True
    assert card["questions"] == []
    assert card["conflicts"] == []
    assert card["ready_to_generate"] is True


def test_defaults_are_traceable():
    spec = new_spec("x")
    set_field(spec, "mechanical.size_max_mm", "40x30")
    apply_defaults(spec)
    assert spec["answers"]["mcu"] == {"value": "esp32_c3_mini", "source": "default"}
    assert spec["answers"]["mechanical.size_max_mm"]["source"] == "user"
    assert completeness(spec)["complete"] is True


def test_conflict_blocks_generation():
    answers = _complete_answers()
    answers["power.input"] = "li_ion_battery"
    answers["interfaces"] = ["uart_debug"]  # 没有 usb_power 充电口
    spec = new_spec("x")
    apply_answers(spec, answers)
    hits = check_conflicts(spec)
    assert [h["id"] for h in hits] == ["C2"]
    assert decision_card(spec)["ready_to_generate"] is False


def test_invalid_enum_detected():
    spec = new_spec("x")
    apply_answers(spec, {"mcu": "esp9999"})
    errs = validate_structured(spec)
    assert errs and "mcu" in errs[0]


def test_unknown_field_rejected():
    with pytest.raises(KeyError):
        set_field(new_spec("x"), "not.a.field", 1)