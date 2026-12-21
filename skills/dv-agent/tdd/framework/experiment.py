"""Bounded paired trials. The host launches workers and attests isolation and actual costs."""
import json
from pathlib import Path
import random
import time

from . import evaluation_store as store, evaluator, metrics, runner
from .evaluation_store import AGENTS, SKILLS, check, digest, encode, uid
from benchmark import corpus


def history():
    """Closed six-round development sequence. The B arm sees only earlier reviewed advice."""
    items = [c for c in corpus.cases() if c["family"] == "fifo"]
    base = next(c for c in items if c["truth"]["bug_id"] == "fifo.exchange")
    other = next(c for c in items if c["truth"]["bug_id"] == "fifo.empty_read")
    clean = next(c for c in items if c["truth"]["kind"] == "clean")
    for i, (case, revision, build, decision) in enumerate([
            (base, "a", "a", "investigate"), (base, "a", "a", "unchanged"),
            (clean, "b", "a", "old_artifact"), (base, "c", "c", "reanalyze"),
            (other, "d", "d", "new_candidate"), (clean, "e", "e", "verified")], 1):
        inputs = dict(case["input"], revision=revision, runtime_build=build, round=i,
                      scenario="empty read" if i == 5 else "full simultaneous read/write",
                      signature="FIFO_DATA", seed=1007)
        if i == 3:
            inputs["run_log"] = "runtime a fails full exchange; source b built but not launched"
        if i == 4:
            inputs["rtl"] = inputs["rtl"].replace("wr && !full", "wr && (!full || (rd && empty))")
        truth = dict(case["truth"], decision=decision)
        if i == 3:
            truth.update(kind="non_rtl", cause="stale runtime", bug_id="old_build")
        yield dict(id=f"round-{i}", family="fifo", input=inputs, truth=truth)


def dataset(cfg):
    if cfg.get("agent"):
        base = SKILLS / cfg["agent"] / "tdd"
        shape = runner.read(base / "rubric.json")["output"]
        items = [dict(id=c["id"], family=cfg["agent"], input=dict(task_input=c["input"],
                      output_contract=shape), truth=dict(kind="role"))
                 for c in runner.cases(base)]
    elif cfg.get("dataset"):
        path = Path(cfg["dataset"]).resolve(strict=True)
        check(SKILLS not in path.parents, "keep the holdout outside the skills package")
        items = json.loads(path.read_text(encoding="utf-8-sig"))
        check(isinstance(items, list) and items, "expected a nonempty case list")
        seen = set()
        published = corpus.cases()
        for case in items:
            t, inputs = case["truth"], case["input"]
            for k in ("id", "family"):
                evaluator.text(case[k], k)
            for k in ("spec", "rtl"):
                evaluator.text(inputs[k], k)
            check(inputs.keys() <= {"spec", "rtl", "tb", "run_log", "scenario", "signature",
                                    "revision", "runtime_build", "round", "seed"}
                  and all(type(v) in (str, int) for v in inputs.values()), "unexpected input fields")
            check(t["kind"] in ("rtl", "clean", "non_rtl") and type(t["line"]) is int, "bad truth")
            if t["kind"] == "rtl":
                check(0 < t["line"] <= len(inputs["rtl"].splitlines()), "bad target line")
                evaluator.text(t["cause"], "cause")
                evaluator.text(t["bug_id"], "bug ID")
                check(t["bug_id"] not in seen, "duplicate defect in independent dataset")
                seen.add(t["bug_id"])
            else:
                check(t["line"] == 0, "non-RTL target cannot specify an RTL line")
            check(not any(case["family"] == c["family"] or inputs["rtl"] == c["input"]["rtl"]
                          or (t.get("bug_id") and t["bug_id"] == c["truth"]["bug_id"])
                          for c in published), "overlap with public development corpus")
    elif cfg["compare"] == "memory":
        items = list(history())
    else:
        items = corpus.cases()
    if cfg.get("case_ids"):
        wanted = set(cfg["case_ids"])
        items = [c for c in items if c["id"] in wanted]
        check(wanted == {c["id"] for c in items}, "unknown case")
    check(items and len(items) == len({c["id"] for c in items}), "missing or duplicate cases")
    if "dataset_hash" in cfg:
        check(digest(items) == cfg["dataset_hash"], "dataset changed since planning")
    return items


def create(db, root, options):
    cfg = dict(repeat=3, agents=3, simulations=1, reserve_usd=1, compare="generic",
               isolated=False, seed=1007, model="host-default", tools="project-default")
    cfg.update(options)
    check(cfg["compare"] in ("generic", "version", "memory", "replace"), "unknown comparison")
    if cfg.get("agent"):
        check(cfg["agent"] in AGENTS and not cfg.get("dataset") and cfg["compare"] in ("generic", "version"),
              "a role trial uses the public skill cases with generic or version comparison")
    for k in ("repeat", "agents", "simulations"):
        check(0 < evaluator.amount(cfg[k], k, True) <= 100, "invalid " + k)
    for k in ("max_usd", "reserve_usd"):
        check(evaluator.amount(cfg.get(k), k) > 0, "positive budget required")
    for k in ("model", "tools"):
        evaluator.text(cfg[k], k)
    if cfg["compare"] == "replace":
        check(cfg.get("replace") in AGENTS[1:], "specify a specialist to replace")
    if cfg["compare"] == "version" and cfg.get("baseline_dir"):
        previous = Path(cfg.pop("baseline_dir")).resolve(strict=True) / "skills"
        check(previous != SKILLS, "provide a separate distribution")
        versions = {a: store.version(db, a, "external", previous) for a in AGENTS}
        cfg["previous"] = dict(revision="external-" + digest(versions)[:16], versions=versions)
    elif cfg["compare"] == "version":
        baseline = db.execute("SELECT experiment FROM baselines WHERE name=?", (cfg.get("baseline"),)).fetchone()
        check(baseline, "freeze a version baseline first")
        prior = store.experiment(db, baseline[0])["config"]
        check(set(prior["versions"]) == set(AGENTS), "baseline needs the full agent set")
        cfg["previous"] = {k: prior[k] for k in ("revision", "versions")}
    cfg["private"] = bool(cfg.get("dataset"))
    if cfg["private"]:
        check(cfg["isolated"] is True, "private benchmark needs verified host isolation")
        check(not cfg.get("case_ids"), "do not expose per-case scores for private holdouts")
        cfg["dataset"] = str(Path(cfg["dataset"]).resolve(strict=True))
        check(Path(root).resolve() not in Path(cfg["dataset"]).parents, "holdout must be outside project")
        check(cfg["model"] != "host-default" and cfg["tools"] != "project-default",
              "pin model and tool versions for private trials")
    cases = dataset(cfg)
    key, rev = uid(), store.revision()
    versions = {a: store.version(db, a, rev) for a in AGENTS}
    cfg.update(revision=rev, versions=versions, dataset_hash=digest(cases))
    db.execute("INSERT INTO experiments VALUES(?,?,?,?,?)",
               (key, time.time(), "benchmark", encode(cfg), "active"))
    rng = random.Random(cfg["seed"])
    for repeat in range(cfg["repeat"]):
        if cfg["compare"] != "memory":
            rng.shuffle(cases)
        for case in cases:
            for arm in rng.sample(["A", "B"], 2):
                source = cfg["previous"]["versions"] if arm == "A" and cfg.get("previous") else versions
                agent = cfg.get("agent") or "dv-agent"
                store.register(db, key, agent, source[agent] if cfg.get("agent") else digest(source), case,
                               "private" if cfg["private"] else "development", arm, repeat)
    return status(db, key)


def status(db, key):
    exp = store.experiment(db, key)
    check(exp["mode"] == "benchmark", "not a benchmark")
    cfg = exp["config"]
    running = [dict(r) for r in db.execute(
        "SELECT id,lease,reserved,started FROM evaluation_runs WHERE experiment=? AND state='running'", (key,))]
    pending = db.execute("SELECT COUNT(*) FROM evaluation_runs WHERE experiment=? AND state='pending'",
                         (key,)).fetchone()[0]
    spent = sum(r["cost_usd"] for r in store.results(db, key))
    reserved = sum(r["reserved"] for r in running)
    return dict(id=key, state=exp["state"], pending=pending, running=running, spent_usd=round(spent, 8),
                reserved_usd=round(reserved, 8), max_usd=cfg["max_usd"],
                available_usd=round(cfg["max_usd"] - spent - reserved, 8),
                warning=spent+reserved >= cfg["max_usd"]*.8,
                private=cfg["private"], isolated=cfg["isolated"], compare=cfg["compare"])


def policy(cfg, job):
    mode, first = cfg["compare"], job["arm"] == "A"
    version = cfg["previous"] if mode == "version" and first else cfg
    generic = first and mode == "generic"
    included = {job["agent"]: version["versions"][job["agent"]]} if cfg.get("agent") else dict(version["versions"])
    if first and mode == "replace":
        included.pop(cfg["replace"])
    return dict(dv_agent=not generic, replace=cfg["replace"] if first and mode == "replace" else None,
                memory=not first and mode == "memory", seed=cfg["seed"] + job["repeat"],
                revision=None if generic else version["revision"], skills={} if generic else included,
                model=cfg["model"], tools=cfg["tools"], max_usd=cfg["reserve_usd"],
                isolated=cfg["isolated"], new_context=True, simulation_slots=int(
                    not cfg.get("agent") or cfg["agent"] == "dv-sim-regression"))


def workspace(root, run):
    base = store.location(root)
    path = base / "work" / run
    check(path.resolve() == path and base in path.parents, "invalid workspace")
    return path


def dispatch(db, root, key):
    state = status(db, key)
    cfg = store.experiment(db, key)["config"]
    if state["state"] != "active":
        return dict(state, dispatch=[])
    cases = {c["id"]: c for c in dataset(cfg)}
    limit = cfg["agents"] if cfg.get("agent") and cfg["agent"] != "dv-sim-regression" else min(
        cfg["agents"], cfg["simulations"])
    capacity = limit - len(state["running"])
    if cfg["compare"] == "memory":
        capacity = min(capacity, 1 - len(state["running"]))
    available, assignments = state["available_usd"], []
    for job in db.execute("""SELECT r.*,c.case_id FROM evaluation_runs r JOIN test_cases c
                        ON r.case_hash=c.fingerprint WHERE experiment=? AND state='pending'
                        ORDER BY r.rowid LIMIT ?""", (key, max(0, capacity))).fetchall():
        first = db.execute("""SELECT 1 FROM evaluation_runs WHERE experiment=? AND case_hash=?
                          AND repeat=? AND state!='pending'""", (key, job["case_hash"], job["repeat"])).fetchone()
        if round(available, 8) < cfg["reserve_usd"] * (1 if first else 2):
            if not assignments and not state["running"]:
                db.execute("UPDATE experiments SET state='budget' WHERE id=?", (key,))
            break
        lease = uid()
        directory = workspace(root, lease)
        directory.mkdir(parents=True, exist_ok=False)
        rules = policy(cfg, job)
        inputs = cases[job["case_id"]]["input"]
        if rules["memory"]:
            prior = [r["advice"] for r in store.results(db, key, "B")
                     if r["repeat"] == job["repeat"] and "advice" in r]
            inputs = dict(inputs, verified_history=prior[-5:])
        assignments.append(dict(job=job["id"], lease=lease, work=str(directory), input=inputs,
                                policy=rules, policy_hash=digest(rules)))
        db.execute("""UPDATE evaluation_runs SET state='running',lease=?,started=?,reserved=?
                      WHERE id=?""", (lease, time.time(), cfg["reserve_usd"], job["id"]))
        available -= cfg["reserve_usd"]
    return dict(status(db, key), dispatch=assignments)


def submit(db, root, key, data):
    cfg = store.experiment(db, key)["config"]
    job = db.execute("""SELECT r.*,c.case_id FROM evaluation_runs r JOIN test_cases c
                     ON r.case_hash=c.fingerprint WHERE experiment=? AND lease=? AND state='running'""",
                     (key, data["lease"])).fetchone()
    check(job, "stale or duplicate lease")
    check(not db.execute("SELECT 1 FROM evaluation_runs WHERE receipt=?",
                         (digest(evaluator.text(data["call_id"], "call_id")),)).fetchone(),
          "call already charged")
    if data.get("status") == "done":
        case = next(c for c in dataset(cfg) if c["id"] == job["case_id"])
    else:
        # Always reconcile spend after a tool failure, even when the holdout is unavailable.
        try:
            case = next(c for c in dataset(cfg) if c["id"] == job["case_id"])
        except (OSError, ValueError, KeyError, StopIteration):
            case = dict(id=job["case_id"], family="unavailable", truth=dict(kind="unavailable"))
    row = evaluator.score(workspace(root, job["lease"]), case, job, data, cfg, digest(policy(cfg, job)))
    if row["kind"] == "unavailable":
        row.update(hard_fail=True, detail="holdout unavailable during reconciliation")
    store.save(db, job["id"], row, digest(row["call_id"]))
    current = status(db, key)
    if row["hard_fail"] or current["state"] == "failed":
        state = "failed"
    elif not current["pending"] and not current["running"]:
        state = "complete"
    else:
        state = current["state"]
    db.execute("UPDATE experiments SET state=? WHERE id=?", (state, key))
    if state in ("complete", "failed"):
        metrics.persist(db, key)
    if not cfg["private"] and not row["passed"]:
        db.execute("INSERT INTO feedback VALUES(?,?,?,?,?)",
                   (uid(), "development:" + job["id"], "regression", "candidate", encode(row)))
    return status(db, key)


def control(db, key, action, maximum=None):
    info = status(db, key)
    check(info["state"] not in ("failed", "complete"), "closed experiment")
    cfg = store.experiment(db, key)["config"]
    if action == "resume":
        check(not info["running"], "reconcile all outstanding leases before resuming")
        check(info["state"] != "restored", "restored history is read only; start a fresh experiment")
        if maximum is not None:
            check(evaluator.amount(maximum, "max_usd") >= cfg["max_usd"], "cannot reduce historical ceiling")
            cfg["max_usd"] = maximum
        state = "active"
    else:
        check(action == "pause" and info["state"] != "restored", "cannot pause")
        state = "paused"
    db.execute("UPDATE experiments SET state=?,config=? WHERE id=?", (state, encode(cfg), key))
    return status(db, key)
