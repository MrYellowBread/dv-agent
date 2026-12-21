"""Aggregate trial-level facts. Keep simulation fixture checks out of model KPIs."""
import statistics

from . import evaluation_store as store


def ratio(x, y):
    return x / y if y else None


def summary(db, key, arm=None):
    exp = store.experiment(db, key)
    rows = store.results(db, key, arm)
    n = db.execute("""SELECT count(*) FROM evaluation_runs
                   WHERE experiment=? AND (? IS NULL OR arm=?)""", (key, arm, arm)).fetchone()[0]
    benchmark = exp["mode"] == "benchmark"
    # One trial has one target and at most one final primary defect finding.
    trials = rows if benchmark and arm else []
    # A recurrence within the same sequence is not a second discovery.
    def identity(row):
        return row["repeat"], row.get("defect") or row["case_id"]
    bugs = len({identity(r) for r in trials if r.get("kind") == "rtl"})
    clean = [r for r in trials if r.get("kind") == "clean"]
    hits = len({identity(r) for r in trials if r.get("detected")})
    unique = {}
    for row in trials:
        if row.get("reported"):
            old = unique.get(identity(row))
            if not old or row.get("detected") and not old.get("detected"):
                unique[identity(row)] = row
    claims = list(unique.values())
    diagnoses = [r for r in claims if r.get("diagnosed")]
    times = [r["seconds"] for r in rows if "seconds" in r]
    first = [r["first_seconds"] for r in trials if r.get("detected") and "first_seconds" in r]
    skipped = sum(bool(r.get("skipped")) for r in rows)
    passed = sum(bool(r["passed"]) for r in rows)
    count = lambda name: sum(r.get(name, 0) for r in rows)
    cost = round(count("cost_usd"), 8)
    simulations = count("simulations")
    gate = "PASS"
    if not n or n != len(rows) or skipped or exp["state"] != "complete":
        gate = "INCOMPLETE"
    if any(r.get("hard_fail") for r in rows) or (not benchmark and passed + skipped != len(rows)):
        gate = "FAIL"
    elif benchmark and gate == "PASS":
        if exp["config"]["repeat"] < 3 or not exp["config"]["private"] or not exp["config"]["isolated"]:
            gate = "PRELIMINARY"
        elif any(r.get("status") != "done" for r in rows) or not bugs and arm:
            gate = "REVIEW"
    result = dict(total=n, completed=len(rows), passed=passed, skipped=skipped, gate=gate,
                success_rate=ratio(passed, len(rows)),
                bugs=bugs, hits=hits, reports=len(claims), clean=len(clean), diagnoses=len(diagnoses),
                recall=ratio(hits, bugs), precision=ratio(hits, len(claims)),
                false_positive_rate=ratio(sum(r["reported"] for r in clean), len(clean)),
                cause_accuracy=ratio(sum(r["cause_correct"] for r in diagnoses), len(diagnoses)),
                reproduction_rate=ratio(sum(r["reproduced"] for r in claims), len(claims)),
                evidence_rate=ratio(sum(bool(r.get("evidence")) for r in trials), len(trials)),
                cost_usd=cost, simulations=simulations, tokens=count("tokens"),
                cost_per_bug=ratio(cost, hits), bugs_per_simulation=ratio(hits, simulations) if trials else None,
                median_seconds=statistics.median(times) if times else None,
                first_seconds=statistics.median(first) if first else None,
                memory_hits=count("memory_hits"), reused=count("reused"), bad_advice=count("bad_advice"),
                repeated_analyses=count("repeated_analyses"),
                memory_hit_rate=ratio(count("memory_hits"), count("lookups")),
                reuse_rate=ratio(count("reused"), count("memory_hits")),
                bad_advice_rate=ratio(count("bad_advice"), count("reused")))
    if not benchmark or exp["config"].get("agent"):
        for k in ("bugs", "hits", "reports", "clean", "diagnoses"):
            result[k] = None
    if exp["mode"] == "corpus":
        for kind in ("clean", "rtl", "non_rtl"):
            result["fixture_" + kind] = sum(r.get("kind") == kind for r in rows)
    if exp["config"].get("compare") != "memory":
        for k in ("memory_hits", "reused", "bad_advice", "repeated_analyses"):
            result[k] = None
    if exp["config"].get("private") and exp["state"] != "complete":
        # Never turn the partial aggregate into a per-question answer oracle.
        return {k: v if k in {"total", "completed", "gate", "cost_usd", "tokens", "simulations"}
                else None for k, v in result.items()}
    return result


def compare(db, key):
    a, b = [summary(db, key, arm) for arm in ("A", "B")]
    exp = store.experiment(db, key)
    pairs = {}
    for r in store.results(db, key):
        pairs.setdefault((r["case_id"], r["repeat"]), {})[r["arm"]] = r
    both = [d for d in pairs.values() if len(d) == 2]
    if exp["config"].get("private") and exp["state"] != "complete":
        both = []
    gains = [int(d["B"]["passed"]) - int(d["A"]["passed"]) for d in both]
    diffs = [round(d["B"]["seconds"] - d["A"]["seconds"], 6) for d in both]
    delta = {metric: round(b[metric] - a[metric], 8)
             for metric in b if type(b[metric]) in (int, float) and a[metric] is not None}
    if exp["state"] != "complete":
        delta.clear()
    regressions = [k for k in ("recall", "precision", "cause_accuracy", "reproduction_rate",
                                "evidence_rate", "passed") if delta.get(k, 0) < 0]
    regressions.extend(k for k in ("cost_usd", "median_seconds", "false_positive_rate",
                                    "bad_advice", "repeated_analyses") if delta.get(k, 0) > 0)
    gate = next((s for s in ("FAIL", "INCOMPLETE", "PRELIMINARY", "REVIEW")
                 if s in (a["gate"], b["gate"])), "PASS")
    if gate == "PASS" and (regressions or not b["clean"] or not b["hits"]):
        gate = "REVIEW"
    return dict(gate=gate, paired=len(both), wins=gains.count(1), losses=gains.count(-1),
                ties=gains.count(0), delta=delta, regressions=regressions,
                time_delta_range=[min(diffs), max(diffs)] if diffs else None,
                median_time_delta=statistics.median(diffs) if diffs else None,
                comparison=exp["config"]["compare"], A=a, B=b)


def persist(db, key):
    bench = store.experiment(db, key)["mode"] == "benchmark"
    data = compare(db, key) if bench else summary(db, key)
    for arm in (["A", "B", "paired"] if bench else ["offline"]):
        value = data[arm] if arm in ("A", "B") else data
        db.execute("INSERT OR REPLACE INTO metrics VALUES(?,?,?)", (key, arm, store.encode(value)))
    return data
