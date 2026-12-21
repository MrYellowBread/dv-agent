"""Offline profiles and recorded artifacts. No model calls or worker self-scoring."""
import json
import os
from pathlib import Path
import runpy
import time

from . import evaluation_store as store
from .evaluation_store import check, encode, digest, SKILLS, AGENTS
from . import metrics

KINDS = {"normal", "boundary", "abnormal", "insufficient", "wrong_conclusion"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def cases(base):
    rubric = read(base / "rubric.json")
    check(rubric["agent"] == base.parent.name and rubric["metrics"] and rubric["output"], "bad rubric")
    items = []
    for path in sorted((base / "cases").glob("*.json")):
        case = read(path)
        check(case["id"] == path.stem and case["input"], "case ID or input missing")
        items.append(case)
    check(KINDS <= {case["kind"] for case in items}, "missing scenario category")
    return items


def replay(base, case_id, output):
    case = next((c for c in cases(base) if c["id"] == case_id), None)
    check(case, "unknown case")
    evaluate = runpy.run_path(str(base / "evaluator.py"))["evaluate"]
    problems = evaluate(case, output)
    return dict(agent=base.parent.name, case_id=case_id, kind=case["kind"],
                passed=not problems, detail=" | ".join(problems), artifact_hash=digest(output),
                case_hash=digest(case))


def profile(base):
    evaluate = runpy.run_path(str(base / "evaluator.py"))["evaluate"]
    results = []
    for case in cases(base):
        pair = read(base / "fixtures" / (case["id"] + ".json"))
        positive = evaluate(case, pair["good"])
        negative = evaluate(case, pair["bad"])
        check(isinstance(positive, list) and isinstance(negative, list), "invalid evaluator contract")
        passed = not positive and bool(negative)
        detail = positive + ([] if negative else ["T1: accepted the counterexample"])
        results.append(dict(agent=base.parent.name, case_id=case["id"], kind=case["kind"],
                            case_hash=digest([case, pair]), passed=passed,
                            bad_rejected=bool(negative), detail=" | ".join(detail)))
    return results


def offline(agents=AGENTS):
    check(set(agents) <= set(AGENTS), "unknown agent")
    return [row for name in agents for row in profile(SKILLS / name / "tdd")]


def integration():
    from integration import run
    prior = os.environ.get("DV_AGENT_EVAL_DISABLED")
    os.environ["DV_AGENT_EVAL_DISABLED"] = "1"
    try:
        return run()
    finally:
        if prior is None:
            del os.environ["DV_AGENT_EVAL_DISABLED"]
        else:
            os.environ["DV_AGENT_EVAL_DISABLED"] = prior


def simulate(root):
    from benchmark import corpus
    dest = store.location(root) / "simulation" / store.uid()
    rows = []
    for case in corpus.cases():
        start = time.monotonic()
        directory = dest / case["id"]
        outcome = corpus.simulate(case, directory)
        refs = [str(p.relative_to(Path(root).resolve())) for p in directory.glob("*.log")]
        rows.append(dict(agent="dv-sim-regression", case_id=case["id"], case_hash=digest(case),
                         family=case["family"], kind=case["truth"]["kind"],
                         passed=outcome["status"] == "pass", skipped=outcome["status"] == "skip",
                         detail=outcome["detail"], seconds=time.monotonic()-start,
                         evidence=refs, simulations=int((directory / "trace.log").is_file())))
    return rows


def record(db, mode, rows):
    check(rows and mode in ("offline", "integration", "corpus", "replay"), "invalid test set")
    key, rev = store.uid(), store.revision()
    participants = {r["agent"] for r in rows}
    if mode in ("integration", "corpus"):
        participants.add("dv-agent")
    versions = {a: store.version(db, a, rev) for a in sorted(participants)}
    db.execute("INSERT INTO experiments VALUES(?,?,?,?,?)",
               (key, time.time(), mode, encode(dict(revision=rev, versions=versions)), "complete"))
    for row in rows:
        agent = row["agent"]
        case = dict(id=row["case_id"], fingerprint=row.get("case_hash"))
        run = store.register(db, key, agent, versions[agent], case, mode)
        store.save(db, run, row)
        if not row["passed"] and not row.get("skipped"):
            db.execute("INSERT INTO feedback VALUES(?,?,?,?,?)",
                       (store.uid(), "test:" + run, "regression", "candidate", encode(row)))
    metrics.persist(db, key)
    return key
