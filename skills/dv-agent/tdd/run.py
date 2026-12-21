#!/usr/bin/env python3
"""Local DV test and evaluation controller. Planning an experiment never starts a model."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

from framework import runner, experiment, metrics, gates, report
from framework import evaluation_store as store
from framework.evaluation_store import AGENTS, SKILLS, check, encode


def parser():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=".", help="project directory, defaults to current directory")
    subs = ap.add_subparsers(dest="cmd")
    def cmd(name):
        p = subs.add_parser(name)
        p.add_argument("--root", default=argparse.SUPPRESS)
        return p

    run = cmd("test")
    scope = run.add_mutually_exclusive_group()
    scope.add_argument("--all", action="store_true")
    scope.add_argument("--agent", choices=AGENTS)
    cmd("integration")
    cmd("corpus")
    cmd("inputs").add_argument("--agent", required=True, choices=AGENTS)
    replay = cmd("replay")
    replay.add_argument("--agent", required=True, choices=AGENTS)
    replay.add_argument("--case", required=True)
    replay.add_argument("--data", required=True)
    plan = cmd("benchmark")
    choice = plan.add_mutually_exclusive_group()
    choice.add_argument("--compare", choices=["generic", "memory", "version"], default="generic")
    choice.add_argument("--replace", choices=AGENTS[1:])
    reference = plan.add_mutually_exclusive_group()
    reference.add_argument("--baseline")
    reference.add_argument("--baseline-dir", help="frozen distribution root containing skills/")
    plan.add_argument("--agent", choices=AGENTS, help="compare one skill on its structured deliverables")
    plan.add_argument("--dataset", help="external private holdout JSON")
    plan.add_argument("--case", dest="case_ids", action="append")
    plan.add_argument("--isolated", action="store_true", help="host guarantees fresh, isolated workspaces")
    plan.add_argument("--model", default="host-default")
    plan.add_argument("--tools", default="project-default")
    plan.add_argument("--max-usd", type=float)
    plan.add_argument("--reserve-usd", type=float, default=1)
    for field, default in (("repeat", 3), ("agents", 3), ("simulations", 1), ("seed", 1007)):
        plan.add_argument("--" + field, type=int, default=default)
    for name in ("next", "status", "pause", "resume", "submit", "freeze", "score", "trace"):
        p = cmd(name)
        p.add_argument("id")
        if name == "resume":
            p.add_argument("--max-usd", type=float)
        if name == "submit":
            p.add_argument("--data", required=True)
        if name == "freeze":
            p.add_argument("--name", required=True)
    rep = cmd("report")
    rep.add_argument("--history", action="store_true")
    rep.add_argument("--id")
    feedback = cmd("feedback")
    feedback.add_argument("action", choices=["list", "propose", "review"])
    feedback.add_argument("--data", default="{}")
    cmd("improvement").add_argument("--data", required=True)
    cmd("backup")
    accept = cmd("accept")
    for field in ("offline", "integration", "corpus", "benchmark"):
        accept.add_argument("--" + field, required=field != "benchmark")
    cmd("restore").add_argument("snapshot")
    return ap


def read_data(raw):
    if raw == "-":
        raw = sys.stdin.read()
    elif raw.startswith("@"):
        raw = Path(raw[1:]).read_text(encoding="utf-8-sig")
    obj = json.loads(raw)
    check(isinstance(obj, dict), "expected JSON object")
    encode(obj)
    return obj


def run(args):
    root = Path(args.root).resolve(strict=True)
    command = args.cmd or "test"
    key = getattr(args, "id", None)
    if command == "inputs":
        base = SKILLS / args.agent / "tdd"
        return dict(agent=args.agent, output=runner.read(base / "rubric.json")["output"],
                    cases=[dict(id=c["id"], input=c["input"]) for c in runner.cases(base)])
    if command in ("test", "integration", "corpus", "replay"):
        if command == "test":
            selection = getattr(args, "agent", None)
            rows = runner.offline([selection] if selection else AGENTS)
        elif command == "integration":
            rows = runner.integration()
        elif command == "corpus":
            rows = runner.simulate(root)
        else:
            rows = [runner.replay(SKILLS / args.agent / "tdd", args.case, read_data(args.data))]
        with store.open_store(root) as db:
            mode = "offline" if command == "test" else command
            key = runner.record(db, mode, rows)
            return dict(metrics.summary(db, key), id=key, mode=mode, model_evaluated=False,
                        issues=[r for r in rows if not r["passed"]])
    if command == "backup":
        return dict(snapshot=store.backup(root))
    if command == "accept":
        with store.open_store(root) as db:
            result = gates.checkpoint(db, args.offline, args.integration, args.corpus, args.benchmark)
        result["snapshot"] = store.backup(root)
        result["gates"]["T6"] = "PASS"
        result["release_ready"] = all(v == "PASS" for v in result["gates"].values())
        if not args.benchmark and result["gate"] == "PASS":
            result["gate"] = "OFFLINE_PASS"
        if args.benchmark and not result["release_ready"]:
            result["gate"] = "FAIL" if "FAIL" in result["gates"].values() else "REVIEW"
        return result
    if command == "restore":
        return dict(restored=store.restore(root, args.snapshot))
    if command == "feedback":
        from framework import feedback
        return feedback.action(root, args.action, read_data(args.data))
    with store.open_store(root) as db:
        if command == "benchmark":
            options = {k: v for k, v in vars(args).items() if k not in ("cmd", "root") and v is not None}
            if args.replace:
                options["compare"] = "replace"
            return experiment.create(db, root, options)
        if command == "next":
            return experiment.dispatch(db, root, key)
        if command == "submit":
            return experiment.submit(db, root, key, read_data(args.data))
        if command == "status":
            return experiment.status(db, key)
        if command in ("pause", "resume"):
            return experiment.control(db, key, command, getattr(args, "max_usd", None))
        if command == "report":
            return report.write(db, root, history=args.history, key=key)
        if command == "score":
            return metrics.persist(db, key)
        if command == "trace":
            exp = store.experiment(db, key)
            check(not exp["config"].get("private"), "private results are aggregate only")
            return dict(id=key, runs=store.results(db, key))
        if command == "freeze":
            return gates.freeze(db, key, args.name)
        if command == "improvement":
            return gates.improvement(db, read_data(args.data))
    raise ValueError("unknown command")


def main():
    try:
        result = run(parser().parse_args())
        print(encode(result))
        return int(result.get("gate") in ("FAIL", "INCOMPLETE") or result.get("state") == "failed")
    except (KeyError, ValueError, TypeError, AttributeError, sqlite3.Error, OSError) as exc:
        print(encode(dict(error=str(exc))), file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
