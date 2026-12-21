"""Named baselines are immutable. Offline baselines only pin code and fixture contracts."""
import time

from . import evaluation_store as store, metrics
from .evaluation_store import check, encode, uid
from .evaluator import text


def freeze(db, key, name):
    name = text(name, "baseline name")
    exp = store.experiment(db, key)
    check(exp["mode"] in ("offline", "benchmark"), "expected full offline or reviewed benchmark")
    check(set(exp["config"].get("versions", {})) == set(store.AGENTS), "need all 15 agent versions")
    result = metrics.persist(db, key)
    check(result["gate"] == "PASS", "cannot promote failed, preliminary or incomplete results")
    if exp["mode"] == "offline":
        check(all(r.get("bad_rejected") for r in store.results(db, key)), "missing negative control")
    db.execute("INSERT INTO baselines VALUES(?,?,?)", (name, key, time.time()))
    return dict(name=name, id=key, scope=exp["mode"], gate=result["gate"])


def checkpoint(db, offline, integration, corpus_id, benchmark=None):
    """Check compatible layers. Never infer a live result from offline passes."""
    from benchmark import corpus
    from . import runner
    rev = store.revision()
    current = {a: store.version(db, a, rev) for a in store.AGENTS}
    statuses = dict(T0="PASS", T1="FAIL", T2="FAIL", T3="INCOMPLETE", T4="NOT_RUN",
                    T5="NOT_RUN", T6="PENDING")
    def layer(key, mode):
        exp = store.experiment(db, key)
        check(exp["mode"] == mode, "expected " + mode)
        versions = exp["config"]["versions"]
        if any(current[a] != v for a, v in versions.items()):
            statuses["T0"] = "STALE"
        return store.results(db, key), metrics.summary(db, key)

    rows, quality = layer(offline, "offline")
    required = {(a, c["id"]) for a in store.AGENTS
                for c in runner.cases(store.SKILLS / a / "tdd")}
    if {(r["agent"], r["case_id"]) for r in rows} == required:
        statuses["T1"] = "PASS" if all(r.get("bad_rejected") for r in rows) else "FAIL"
        statuses["T2"] = quality["gate"]
    if integration:
        handoffs, result = layer(integration, "integration")
        expected = {"multi-skill-handoff", "budget-reservation", "simulation-slot",
                    "read-write-conflict", "bad-evidence", "six-round-history"}
        if expected <= {r["case_id"] for r in handoffs} and result["gate"] == "PASS" and corpus_id:
            simulations, sim = layer(corpus_id, "corpus")
            if {r["case_id"] for r in simulations} == {c["id"] for c in corpus.cases()}:
                statuses["T3"] = sim["gate"]
        elif result["gate"] == "FAIL":
            statuses["T3"] = "FAIL"
    if benchmark:
        layer(benchmark, "benchmark")
        result = metrics.compare(db, benchmark)
        statuses["T5"] = result["gate"]
        statuses["T4"] = "PASS" if result["gate"] in ("PASS", "REVIEW") else result["gate"]
    offline_ok = all(statuses[k] == "PASS" for k in ("T0", "T1", "T2", "T3"))
    return dict(gates=statuses, gate="PASS" if offline_ok else "FAIL", release_ready=False,
                offline=offline, integration=integration, corpus=corpus_id, benchmark=benchmark,
                model_evaluated=bool(benchmark))


def improvement(db, data):
    before, after = (store.experiment(db, data[k]) for k in ("before", "after"))
    check(before["id"] != after["id"] and before["mode"] == after["mode"], "need two comparable runs")
    check(before["created"] <= after["created"], "reversed experiment order")
    fields = ("model", "tools", "dataset_hash", "compare", "seed", "repeat", "replace", "reserve_usd")
    check(all(before["config"].get(k) == after["config"].get(k) for k in fields),
          "incompatible experiment conditions")
    def scope(exp):
        return {(r["agent"], r["case_id"]) for r in store.results(db, exp["id"])}
    check(scope(before) == scope(after) and before["state"] == after["state"] == "complete",
          "different or incomplete test sets")
    key = uid()
    info = dict(change=text(data["change"], "change"), test=text(data["test"], "test"),
                actor=text(data["actor"], "actor"), before=metrics.persist(db, before["id"]),
                after=metrics.persist(db, after["id"]), recorded=time.time())
    db.execute("INSERT INTO improvements VALUES(?,?,?,?,?)",
               (key, data["feedback"], before["id"], after["id"], encode(info)))
    return dict(id=key, **info)
