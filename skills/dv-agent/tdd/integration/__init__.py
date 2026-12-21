"""L2 offline controller exercises using synthetic reports in temporary projects.

These tests exercise scheduling, evidence checks and the persisted regression
history. They launch no agents, simulators or external ticket services.
"""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
try:
    import orchestrate
finally:
    sys.path.pop(0)


def _check(condition, message):
    if not condition:
        raise AssertionError(message)


class _Project:
    def __init__(self, directory):
        self.root = Path(directory) / "fifo"
        self.root.mkdir()
        self.write("spec.md", "# 3\nAccept writes on full exchange. Ignore reads while empty.")
        self.write("observation.log", "offline synthetic observation")
        self.call("project", "init", mode="auto", goal="offline FIFO exercise",
                  data_dir=str(Path(directory) / "state"))

    def write(self, name, text):
        (self.root / name).write_text(text, encoding="utf-8")

    def call(self, group, action, **fields):
        return orchestrate.run(self.root, group, action, fields)

    def source(self):
        self.call("memory", "source", kind="local", id="fifo", location="spec.md",
                  version="1", sections=["3"])

    def add(self, key, skill="dv-debug", **fields):
        self.call("task", "add", id=key, goal="offline " + key, skill=skill, **fields)

    def dispatch(self, **fields):
        return self.call("task", "next", **fields)["dispatch"]

    def report(self, job, **fields):
        data = dict(actor="offline-worker", summary="offline " + job["spec"]["id"],
                    evidence=["observation.log:1"])
        data.update(fields)
        return self.call("task", "report", id=job["spec"]["id"], lease=job["lease"], **data)


def _handoff(p):
    p.source()
    p.call("project", "plan", id="fifo", module="fifo", source_ids=["fifo"])
    for expected in ({"dv-spec-plan", "dv-debug"}, {"dv-checker", "dv-stimulus"}, {"dv-report"}):
        jobs = p.dispatch(host_slots=2)
        _check({j["spec"]["skill"] for j in jobs} == expected, f"expected skills {sorted(expected)}")
        for job in jobs:
            upstream = job["upstream"]
            _check({u["id"] for u in upstream} == set(job["spec"]["deps"]), "missing dependency")
            for item in upstream:
                _check(item["evidence"] == ["observation.log:1"], "upstream evidence lost")
                if job["spec"]["independent"]:
                    _check("summary" not in item, "conclusion passed to independent checker")
                else:
                    _check(item["summary"] == "offline " + item["id"], "handoff summary lost")
            if job["spec"]["skill"] == "dv-report":
                _check(len(upstream) == 2 and job["spec"]["static_only"], "incomplete static report")
            _check(p.report(job)["state"] == "done", "report rejected")
    summary = p.call("report", "summary")
    _check(summary["tasks"]["done"] == 5 and not summary["verification"], "unexpected verification")
    return "five skills exchanged dependency evidence and preserved independent review"


def _budget(p):
    p.call("budget", "set", max_usd=3, reserve_usd=2)
    p.add("first", priority=0)
    p.add("second", priority=1)
    result = p.call("task", "next")
    job, = result["dispatch"]
    _check(result["waiting"]["second"] == "insufficient reserve", "overcommitted budget")
    _check(result["budget"]["usage"]["reserved_usd"] == 2, "missing reservation")
    stop = p.report(job, cost_usd=3)["budget"]
    _check(stop["stop"] == "max_usd" and not p.dispatch(), "cost ceiling ignored")
    p.call("project", "resume", new_round=True)
    pending, = p.dispatch()
    _check(pending["spec"]["id"] == "second", "deferred work lost")
    p.report(pending)
    return "reservation prevented overspend and deferred work resumed in a new round"


def _simulation_report(p, job, **fields):
    key = job["spec"]["id"]
    p.call("error", "snapshot", run_id=key, environment=dict(
        artifact="offline-a", runtime_artifact="offline-a", rtl="a", built_rtl="a"))
    return p.report(job, run_id=key, compiled=True, smoke_passed=True, build_id="offline-a",
                    runtime_build_id="offline-a", triggered=True, checker_executed=True,
                    assertions_nonvacuous=True, outcome="PASS", **fields)


def _slot(p):
    p.call("budget", "set", agents=3, simulations=1)
    for i, key in enumerate(("first", "second")):
        p.add(key, "dv-sim-regression", testpoint=key, priority=i)
    p.add("static", priority=2)
    result = p.call("task", "next", host_slots=3)
    first, other = result["dispatch"]
    _check(result["waiting"]["second"] == "simulations" and other["spec"]["id"] == "static",
           "slot restriction or backfill missing")
    p.report(other)
    _check(not p.dispatch(), "second simulation launched before slot release")
    _check(_simulation_report(p, first)["state"] == "done", "first report rejected")
    second, = p.dispatch()
    _check(second["spec"]["id"] == "second", "slot was not reused")
    _check(_simulation_report(p, second)["state"] == "done", "second report rejected")
    return "one simulation slot serialized two jobs while static work continued"


def _conflict(p):
    target = ".dv-agent/reports/plan.md"
    p.add("writer", "dv-report", writes=[target], priority=0)
    p.add("reader", reads=[target], priority=1)
    result = p.call("task", "next")
    writer, = result["dispatch"]
    _check(result["waiting"]["reader"] == "file reservation", "concurrent reader was allowed")
    Path(writer["paths"]["staged"][target]).write_text("published", encoding="utf-8")
    _check(p.report(writer)["state"] == "done", "publication failed")
    reader, = p.dispatch()
    snapshot = Path(reader["paths"]["inputs"][target])
    _check(snapshot.read_text(encoding="utf-8") == "published", "reader saw stale input")
    p.add("replacement", "dv-report", writes=[target])
    other = p.call("task", "next")
    _check(not other["dispatch"] and other["waiting"]["replacement"] == "file reservation",
           "writer bypassed a reader")
    p.report(reader)
    replacement, = p.dispatch()
    _check(p.report(replacement)["state"] == "done", "reader did not release reservation")
    return "read and write reservations excluded conflicting access in both directions"


def _bad_evidence(p):
    p.add("missing", "dv-sim-regression", testpoint="full")
    job, = p.dispatch()
    result = _simulation_report(p, job, evidence=["missing.log:1"])
    _check(result["state"] == "review" and "G5" in result["reason"], "missing evidence accepted")
    _check(p.call("report", "summary")["verification"] == {"planned": 1}, "false pass recorded")
    return "G5 rejected a synthetic PASS with missing evidence and kept the testpoint open"


def _environment(p, version, runtime=None):
    logic = {"a": "!full", "b": "!full || (rd && empty)", "c": "!full || (rd && !empty)"}
    p.write("fifo.sv", f"assign push = wr && ({logic[version]});\nassign pop = rd;\n")
    return dict(rtl=version, built_rtl=version, artifact="sim-" + version,
                runtime_artifact="sim-" + (runtime or version), tb="t1", files=["fifo.sv"])


def _confirm(p, oid, cause, line, advice):
    group = p.call("error", "search", occurrence_id=oid)["group_id"]
    for independent, actor in ((False, "analyst"), (True, "reviewer")):
        p.add(f"line{line}-{actor}", group_id=group, independent=independent, source_ids=["fifo"])
    jobs = p.dispatch()
    _check(len(jobs) == 2, "incomplete review pair")
    refs = [f"fifo.sv:{line}", f"failure{line}.log:1"]
    for job in jobs:
        spec = job["spec"]
        _check(job["context"]["occurrence_id"] == oid, "wrong occurrence")
        _check(("matches" in job["context"]) != spec["independent"], "review isolation failed")
        result = p.report(job, actor=spec["id"], evidence=refs, root_cause=cause)
        _check(result["state"] == "done", "review rejected")
    result = p.call("error", "investigate", occurrence_id=oid, confirmed=True,
                    task_id=f"line{line}-analyst", review_task_id=f"line{line}-reviewer",
                    root_cause=cause, recommendation=advice, target_files=["fifo.sv"],
                    evidence=refs, rtl=refs[0], spec_ref="fifo#3", history_checked=True,
                    environment_checked=True, tb_excluded=True, reproduced=True, triggered=True,
                    checker_executed=True, assertions_nonvacuous=True)
    _check(result["status"] == "confirmed", "two reports failed to establish a case")
    return result["case_id"]


def _history(p):
    p.source()
    cause = "full exchange suppresses push"
    event = dict(test="fifo", seed=1007, module="fifo", signature="FIFO_DATA",
                 scenario="full", first_error="exchange dropped byte", triggered=True)
    p.write("failure1.log", "offline full=1 rd=1 wr=1 push=0")
    first = p.call("error", "ingest", run_id="r1", environment=_environment(p, "a"), events=[event])
    cid = _confirm(p, first["occurrence_id"], cause, 1, "allow push on a successful pop")
    decisions = ["confirmed"]

    def failed(run_id, env, failure, expected):
        row = p.call("error", "ingest", run_id=run_id, environment=env, events=[failure])
        checks, = row["change_checks"].values()
        decision = checks[0]["decision"]
        _check(decision == expected, f"{run_id} expected {expected}, got {decision}")
        decisions.append(decision)
        return row["occurrence_id"]

    failed("r2", _environment(p, "a"), event, "unchanged")
    failed("r3", _environment(p, "b", runtime="a"), event, "old_artifact")
    failed("r4", _environment(p, "b"), event, "reanalyze")
    p.write("pass.log", "offline full=1 rd=1 wr=1 push=1 checker PASS seed=1007")
    retest = p.call("error", "retest", case_id=cid, run_id="r5", result="PASS",
                    environment=_environment(p, "c"), test="fifo", scenario="full", seed=1007,
                    independent_review=cause, evidence=["pass.log:1"], triggered=True,
                    checker_executed=True, assertions_nonvacuous=True)
    _check(retest["verified"] and retest["decision"] == "verified", "G10 failed original scenario")
    decisions.append(retest["decision"])
    p.write("failure2.log", "offline empty=1 rd=1 wr=0 pop=1")
    other = failed("r6", _environment(p, "c"),
                   dict(event, scenario="empty", first_error="empty read underflow"), "new_candidate")
    second = _confirm(p, other, "read pops an empty FIFO", 2, "suppress pop when empty")
    original = p.call("error", "trace", case_id=cid)
    _check(second != cid and original["case"]["status"] == "verified", "distinct causes merged")
    _check({c["run_id"] for c in original["change_checks"]} == {"r2", "r3", "r4", "r5", "r6"},
           "incomplete persisted history")
    return "six FIFO rounds recorded " + ", ".join(decisions) + " and confirmed a separate empty-read cause"


def run():
    """Return independent L2 results. A failed scenario cannot hide later checks."""
    rows = []
    for key, exercise in (("multi-skill-handoff", _handoff), ("budget-reservation", _budget),
                          ("simulation-slot", _slot), ("read-write-conflict", _conflict),
                          ("bad-evidence", _bad_evidence), ("six-round-history", _history)):
        try:
            with TemporaryDirectory(prefix="dv-l2-") as directory:
                detail = exercise(_Project(directory))
            passed = True
        except Exception as exc:
            passed, detail = False, f"{type(exc).__name__} {exc}"
        rows.append(dict(agent="dv-agent", case_id=key, passed=passed,
                         detail="offline synthetic reports, " + detail))
    return rows
