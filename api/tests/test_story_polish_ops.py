"""story/polish/ops.py: the typed op models and the plan file."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from ai_video_editor.story.polish.ops import (
    ItemPop,
    Label,
    PolishError,
    PolishPlan,
    load_plan,
    save_plan,
)


def test_plan_round_trips(tmp_path):
    label = Label(text="CHEATER RECALL", at_s=354.9, until_s=358.0)
    plan = PolishPlan(stem="joined_x", ops=[label])
    save_plan(plan, tmp_path / "ops.json")
    assert load_plan(tmp_path / "ops.json") == plan


def test_reserved_op_is_refused_with_phase_note(tmp_path):
    (tmp_path / "ops.json").write_text(
        json.dumps({"stem": "s", "ops": [{"op": "duck", "at_s": 1, "until_s": 2}]})
    )
    with pytest.raises(PolishError, match=r"duck.*stems"):
        load_plan(tmp_path / "ops.json")


def test_until_must_follow_at():
    with pytest.raises(ValidationError):
        Label(text="x", at_s=5.0, until_s=5.0)


def test_item_pop_defaults_three_seconds():
    assert ItemPop(item="Cull", at_s=360.2).until_s == 363.2


def test_bad_json_names_the_file(tmp_path):
    (tmp_path / "ops.json").write_text("{not json")
    with pytest.raises(PolishError, match=r"ops\.json"):
        load_plan(tmp_path / "ops.json")
