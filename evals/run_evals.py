"""End-to-end eval: break the lab, run the agent, check the report, record pass/fail and cost.

Needs Docker and ANTHROPIC_API_KEY, and it costs money (about one agent run per scenario).
Usage: python evals/run_evals.py [scenario ...]     Results are appended to evals/results.jsonl.
Exit code 1 if any scenario fails. CI runs this on a schedule (.github/workflows/evals.yml).
"""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCENARIOS_FILE = Path(__file__).with_name("scenarios.json")
RESULTS_FILE = Path(__file__).with_name("results.jsonl")


def load_scenarios() -> dict:
    return json.loads(SCENARIOS_FILE.read_text(encoding="utf-8"))


def root_cause_section(report: str) -> str:
    match = re.search(r"^##\s+Root cause\b.*?$(.*?)(?=^##\s|\Z)", report, flags=re.M | re.S | re.I)
    return match.group(1) if match else ""


def score(report: str, skills: list[str], spec: dict) -> dict:
    """Pass if every term group is hit in the Root cause section and the first skill is acceptable."""
    text = root_cause_section(report).lower()
    missing = [group for group in spec["root_cause_any_of_each"] if not any(t.lower() in text for t in group)]
    first_skill = skills[0] if skills else None
    skill_ok = first_skill in spec["first_skill_in"]
    return {
        "cause_ok": not missing and bool(text),
        "missing_terms": missing,
        "skill_ok": skill_ok,
        "first_skill": first_skill,
        "passed": not missing and bool(text) and skill_ok,
    }


def break_lab(name: str) -> str:
    out = subprocess.run([str(ROOT / "lab" / "break.sh"), name], capture_output=True, text=True, check=True).stdout
    return out.split("Give the agent this symptom:")[1].strip()


async def run_one(name: str, spec: dict) -> dict:
    import agent

    symptom = break_lab(name)
    result = await agent.investigate(symptom, progress=None)
    row = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "scenario": name,
        "model": agent.MODEL,
        "subtype": result.subtype,
        "turns": result.turns,
        "cost_usd": result.cost_usd,
        "skills": result.skills,
        "report": result.report_path,
        **score(result.report, result.skills, spec),
    }
    with RESULTS_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    return row


async def main(names: list[str]) -> int:
    scenarios = load_scenarios()
    names = names or list(scenarios)
    unknown = [n for n in names if n not in scenarios]
    if unknown:
        print(f"Unknown scenario(s): {unknown}. Known: {list(scenarios)}", file=sys.stderr)
        return 2
    rows = [await run_one(n, scenarios[n]) for n in names]
    total = sum(r["cost_usd"] or 0 for r in rows)
    for r in rows:
        print(f"{'PASS' if r['passed'] else 'FAIL'}  {r['scenario']:<18} cause={r['cause_ok']} "
              f"skill={r['first_skill']} turns={r['turns']} cost=${r['cost_usd'] or 0:.4f}")
    print(f"{sum(r['passed'] for r in rows)}/{len(rows)} passed, total cost ${total:.4f}")
    return 0 if all(r["passed"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
