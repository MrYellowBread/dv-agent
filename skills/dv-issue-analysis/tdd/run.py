"""Standalone offline smoke test for dv-issue-analysis. Full suite and reports use dv-agent."""
import json
from pathlib import Path
import sys

from evaluator import evaluate


def main():
    here = Path(__file__).resolve().parent
    cases = sorted((here / "cases").glob("*.json"))
    failed = []
    for path in cases:
        case = json.loads(path.read_text(encoding="utf8"))
        pair = json.loads((here / "fixtures" / path.name).read_text(encoding="utf8"))
        if evaluate(case, pair["good"]) or not evaluate(case, pair["bad"]):
            failed.append(case["id"])
    print(json.dumps(dict(agent="dv-issue-analysis", mode="offline", cases=len(cases), failed=failed)))
    return int(not cases or bool(failed))


if __name__ == "__main__":
    sys.exit(main())
