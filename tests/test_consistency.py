"""Consistency checks for CLAUDE.md, lab/break.sh, the evals and the skills. No API key or Docker needed."""

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))

from run_evals import root_cause_section, score  # noqa: E402


def incident_rows() -> list[list[str]]:
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    section = text.split("## Incidents seen before", 1)[1]
    rows = [ln for ln in section.splitlines() if ln.startswith("|")][2:]  # skip header and separator
    return [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in rows]


def break_scenarios() -> set[str]:
    text = (ROOT / "lab" / "break.sh").read_text(encoding="utf-8")
    return set(re.findall(r"^  ([a-z][a-z-]+)\)\s*$", text, flags=re.M)) - {"reset"}


SCENARIOS = json.loads((ROOT / "evals" / "scenarios.json").read_text(encoding="utf-8"))


def test_every_incident_row_has_symptom_cause_and_evidence_command() -> None:
    rows = incident_rows()
    assert rows, "no incident rows found in CLAUDE.md"
    for row in rows:
        assert len(row) == 3 and all(row), f"incomplete row: {row}"
        assert re.search(r"`[^`]+`", row[2]), f"evidence has no command in backticks: {row}"


def test_break_sh_scenarios_match_eval_scenarios() -> None:
    assert break_scenarios() == set(SCENARIOS)


def test_each_scenario_has_exactly_one_incident_row_and_back() -> None:
    rows = incident_rows()
    for name, spec in SCENARIOS.items():
        hits = [r for r in rows if spec["table_row"].lower() in r[0].lower()]
        assert len(hits) == 1, f"scenario {name}: {len(hits)} table rows match {spec['table_row']!r}"
    assert len(rows) == len(SCENARIOS), "CLAUDE.md table and scenarios differ in size"


def test_skill_descriptions_are_one_line_use_when() -> None:
    descriptions = {}
    for path in (ROOT / ".claude" / "skills").glob("*/SKILL.md"):
        front = path.read_text(encoding="utf-8").split("---")[1]
        desc = re.search(r"^description:\s*(.+)$", front, flags=re.M)
        assert desc, f"{path}: no one-line description"
        assert re.search(r"\bUse\b", desc.group(1)), f"{path}: description has no 'Use ...' boundary"
        descriptions[path.parent.name] = desc.group(1)
    assert len(set(descriptions.values())) == len(descriptions)
    for name in SCENARIOS.values():
        assert set(name["first_skill_in"]) <= set(descriptions)


def test_score_checks_root_cause_section_and_first_skill() -> None:
    spec = SCENARIOS["high-cpu"]
    good = "## Symptom\nslow\n## Root cause\nA shell busy loop uses all CPU.\n## Fix\nx"
    assert score(good, ["resource-troubleshooting"], spec)["passed"]
    assert not score(good, ["log-analysis"], spec)["passed"]
    # words that appear only in Evidence must not count
    evidence_only = "## Evidence\nbusy loop cpu\n## Root cause\nunknown\n## Fix\nx"
    assert not score(evidence_only, ["resource-troubleshooting"], spec)["passed"]
    assert root_cause_section("no sections") == ""
