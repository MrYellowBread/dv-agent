"""Bounded DAG dispatch. Only the host may spawn workers or submit EDA jobs."""
from __future__ import annotations

import json
import time

import artifact_merge
import audit
import error_store
import gate_manager as gates
import memory_manager
import resource_manager as files
from project_store import digest, encode, require, uid

SKILLS = {"dv-" + name for name in (
    "spec-plan tb-env stimulus checker coverage assertion sim-regression debug closure report "
    "issue-analysis manager toolchain shared").split()}
MODES = {"manual", "auto", "autonomous"}


def task(c, key):
    row = c.db.execute("SELECT * FROM tasks WHERE id=?", (key,)).fetchone()
    require(row, "unknown task")
    return dict(row)


def _strings(values):
    return isinstance(values, list) and all(isinstance(s, str) and s.strip() for s in values)


def add(c, spec):
    key = spec.get("id", uid())
    require(isinstance(key, str) and key.strip(), "invalid task id")
    skill = spec.get("skill")
    require(skill in SKILLS, "unknown skill")
    spec = dict(dict(id=key, deps=[], module="*", priority=2, source_ids=[], versions={},
                     acceptance="deliver requested analysis with traceable evidence", resources=[],
                     simulation=skill == "dv-sim-regression", independent=False, needs_spec=False,
                     on_failure="retry_infrastructure_then_block", exit="evidence or explicit blocker"),
                **spec)
    for name in ("goal", "acceptance", "module"):
        require(isinstance(spec.get(name), str) and spec[name].strip(), name + " required")
    for field in ("deps", "resources", "source_ids"):
        require(_strings(spec[field]), "invalid " + field)
    require(isinstance(spec["versions"], dict) and all(isinstance(v, str) and v.strip()
            for v in spec["versions"].values()), "invalid component versions")
    for field in ("independent", "simulation", "needs_spec"):
        require(type(spec[field]) is bool, "invalid " + field)
    require(spec["simulation"] or skill != "dv-sim-regression", "simulation slot required")
    require(type(spec["priority"]) is int and 0 <= spec["priority"] <= 4, "P0 to P4 expected")
    require(audit.amount(spec.get("reserve_usd", c.limits()["reserve_usd"])) > 0, "nonzero reserve")
    for field in ("writes", "reads"):
        spec[field] = files.normalize(c.root, spec.get(field, []), read_only=field == "reads")
    # Edges can only reference immutable, already registered nodes. This excludes cycles.
    for dep in spec["deps"]:
        task(c, dep)
    if spec.get("group_id"):
        require(c.stores["error"].execute("SELECT 1 FROM analysis_queue WHERE group_id=?",
                                          (spec["group_id"],)).fetchone(), "unknown failure group")
    existing = c.db.execute("SELECT spec FROM tasks WHERE id=?", (key,)).fetchone()
    if existing:
        require(existing[0] == encode(spec), "task ID already in use")
        return dict(id=key, duplicate=True)
    c.db.execute("INSERT INTO tasks(id,spec,state,priority,created) VALUES(?,?,'pending',?,?)",
                 (key, encode(spec), spec["priority"], time.time()))
    if spec.get("testpoint"):
        c.db.execute("INSERT OR IGNORE INTO verification_items VALUES(?,?,?,'planned','[]')",
                     (spec["testpoint"], spec["module"], encode(spec)))
    audit.event(c, "add", key, "G2", details=spec)
    return dict(id=key)


def plan(c, data):
    """Build a targeted experiment; evidence and tool availability come from the host."""
    module = data["module"]
    goal = data.get("goal") or c.project()["goal"]
    require(goal and module, "provide module and verification goal")
    prefix = data.get("id") or uid()
    common = dict(module=module, source_ids=data.get("source_ids", []), versions=data.get("versions", {}))
    c.db.execute("INSERT OR REPLACE INTO modules VALUES(?,?)", (module, encode(data)))
    nodes = []

    def node(key, skill, action, deps=(), **options):
        if key in ("scan", "env"):
            options["source_ids"] = []
        if key in ("scan", "stress", "env", "run"):
            options["reads"] = data.get("reads", [])
        key = prefix + "-" + key
        nodes.append(add(c, dict(common, id=key, skill=skill, goal=f"{goal} / {action}",
                                 deps=list(deps), **options)))
        return key

    spec = node("spec", "dv-spec-plan", "提取规格条款、边界行为与风险", needs_spec=True)
    scan = node("scan", "dv-debug", "定位可疑 RTL 行并给出可区分的反例与复现方法", independent=True)
    checker = node("checker", "dv-checker", "按独立规格建立参考判据并检查 TB 误报",
                   [spec], independent=True, needs_spec=True)
    stimulus = node("stress", "dv-stimulus", "设计能触发假设的最小激励、seed 和观测点", [spec, scan])
    if data.get("simulation") is True:
        env = node("env", "dv-tb-env", "核查工具、构建清单和隔离环境")
        node("run", "dv-sim-regression", "定向运行并记录首错、种子、实际构建和检查有效性",
             [checker, stimulus, env], needs_spec=True, testpoint=data.get("testpoint", prefix))
    else:
        node("static", "dv-report", "列出静态候选、反证、未验证条件及定向复现方法",
             [checker, stimulus], static_only=True)
    return dict(plan=prefix, tasks=nodes, simulation=data.get("simulation") is True)


def fill(c):
    """Bring only as many pending groups into the DAG as this round can serve."""
    limits = c.limits()
    room = limits["tasks"] - audit.budget(c)["usage"]["tasks"]
    if room <= 0:
        return
    rows = c.stores["error"].execute("""
        SELECT q.*, o.module, (SELECT count(*) FROM analysis_reviews r
            WHERE r.group_id=q.group_id) AS cycle
        FROM analysis_queue q JOIN occurrences o USING(occurrence_id)
        WHERE q.status='pending' AND q.rounds < ? ORDER BY priority,q.rowid""", (limits["analysis_rounds"],))
    for row in rows:
        prefix = f'{row["group_id"]}-{row["cycle"]}-{row["rounds"]}-'
        history = c.db.execute("SELECT result FROM tasks WHERE id=? AND state='done'",
                               (prefix + "history",)).fetchone()
        risk = row["priority"] == "P0" or row["high_risk"] or (
            history and json.loads(history["result"]).get("root_cause"))
        for blind in ([False, True] if risk else [False]):
            task_id = prefix + ("independent" if blind else "history")
            old = c.db.execute("SELECT state FROM tasks WHERE id=?", (task_id,)).fetchone()
            if not old:
                add(c, dict(id=task_id, skill="dv-debug", group_id=row["group_id"],
                            module=row["module"] or "*", priority=int(row["priority"][1:]),
                            independent=blind, goal="独立分析本轮首错与规格依据" if blind else
                            "复核历史建议、环境差异、首错及其他可能根因"))
            if not old or old["state"] == "pending":
                room -= 1
            if room <= 0:
                return


def active(c):
    return [dict(r) for r in c.db.execute("SELECT * FROM tasks WHERE state IN (?,?,?)", audit.ACTIVE)]


def _blocked(c, row, spec, busy, states, budget):
    if any(states[d] != "done" for d in spec["deps"]):
        return "G2", "dependencies"
    if (spec["needs_spec"] or spec["source_ids"]) and not memory_manager.ready(c, spec["source_ids"]):
        return "G1", "document sources"
    if spec.get("group_id"):
        group = c.stores["error"].execute("SELECT * FROM analysis_queue WHERE group_id=?",
                                          (spec["group_id"],)).fetchone()
        if not group or group["status"] != "pending" or group["rounds"] >= budget["limits"]["analysis_rounds"]:
            return "G6", "group is no longer pending or analysis limit reached"
    if spec["simulation"]:
        for name in ("runs", "simulations"):
            if budget["usage"][name] >= budget["limits"][name]:
                return "G3", name
    reserve = spec.get("reserve_usd", budget["limits"]["reserve_usd"])
    if reserve > budget["available_usd"]:
        return "G3", "insufficient reserve"
    for other in busy:
        worker = json.loads(other["spec"])
        if set(worker["resources"]).intersection(spec["resources"]):
            return "G3", "exclusive tool"
        if (files.conflicts(spec["writes"], [worker["writes"]], c.root, row["serial"] or other["serial"])
                or files.conflicts(spec["reads"], [worker["writes"]], c.root, True)
                or files.conflicts(spec["writes"], [worker["reads"]], c.root, True)):
            return "G3", "file reservation"
    return "", ""


def _brief(c, spec):
    ctx = memory_manager.context(c, spec)
    if spec.get("group_id"):
        record = error_store.search(c.stores["error"], dict(group_id=spec["group_id"],
                                   independent=spec["independent"], _limits=c.limits()))
        for key in ("occurrence_id", "event", "environment", "matches"):
            if key in record:
                cost = len(encode(record[key]).encode("utf8"))
                if cost + ctx["estimated_tokens"] <= c.limits()["context_tokens"]:
                    ctx[key] = record[key]
                    ctx["estimated_tokens"] += cost
                else:
                    ctx["truncated"] = True
    upstream = []
    for dep in spec["deps"]:
        result = json.loads(task(c, dep)["result"])
        item = dict(id=dep, evidence=result["evidence"])
        if not spec["independent"]:
            item["summary"] = result["summary"]
        upstream.append(item)
    return dict(context=ctx, upstream=upstream)


def dispatch(c, data):
    p = c.project()
    busy = active(c)
    host = data.get("host_slots", 3)
    require(type(host) is int and host >= 0, "host_slots must be a non-negative total capacity")
    cap = min(c.limits()["agents"], host)
    if p["mode"] == "manual":
        require(data.get("confirmed") is True, "manual dispatch needs confirmation")
        cap = min(1, cap)
    if p["mode"] == "autonomous" and not audit.budget(c)["stop"]:
        fill(c)
    rows = c.db.execute("SELECT * FROM tasks ORDER BY priority, created, rowid").fetchall()
    states = {r["id"]: r["state"] for r in rows}
    launched, waiting = [], {}
    for row in rows:
        if row["state"] != "pending" or (data.get("id") and data["id"] != row["id"]):
            continue
        b = audit.budget(c)
        if b["stop"] or len(busy) >= cap:
            break
        key, spec = row["id"], json.loads(row["spec"])
        lease = uid()
        try:
            gate, reason = _blocked(c, row, spec, busy, states, b)
            if reason:
                waiting[key] = reason
                if reason != row["reason"]:
                    c.db.execute("UPDATE tasks SET reason=? WHERE id=?", (reason, key))
                    audit.event(c, "wait", key, gate, "BLOCKED", dict(reason=reason))
                continue
            brief = _brief(c, spec)
            paths = artifact_merge.prepare(c.root, c.work(lease), spec["writes"], spec["reads"])
        except (ValueError, OSError) as exc:
            waiting[key] = str(exc)
            c.db.execute("UPDATE tasks SET state='blocked',reason=? WHERE id=?", (str(exc), key))
            audit.event(c, "wait", key, "G3", "BLOCKED", dict(reason=str(exc)))
            continue
        reserve = spec.get("reserve_usd", b["limits"]["reserve_usd"])
        stamp = time.time()
        inputs = dict(source_versions=gates.versions(c, spec["source_ids"]),
                      baseline=digest(c.work(lease) / "snapshot.json"))
        c.db.execute("""UPDATE tasks SET state='running',attempt=attempt+1,lease=?,session=?,
                     started=?,reason=NULL,job=NULL,result=? WHERE id=?""",
                     (lease, p["session"], stamp, encode(inputs), key))
        c.db.execute("INSERT INTO resource_usage VALUES(?,?,?,?,NULL,0,0,?,?,NULL)",
                     (lease, p["session"], key, reserve, spec["simulation"], stamp))
        busy.append(task(c, key))
        audit.event(c, "dispatch", key, "G3", details=dict(inputs, lease=lease, reserve_usd=reserve))
        launched.append(dict(spec=spec, lease=lease, reserve_usd=reserve, paths=paths, **brief))
    b = audit.budget(c)
    reason = b["stop"] or ("host capacity" if not cap else "waiting" if busy else
                           "blocked" if waiting else "idle")
    result = dict(dispatch=launched, waiting=waiting, reason=reason, budget=b)
    if not launched and (not busy or b["stop"]):
        result.update(exit=finish(c, reason))
    return result


def finish(c, reason):
    key = audit.checkpoint(c, reason)
    s = audit.summary(c)
    scope = bool(s["tasks"].get("done")) and not s["remaining"] and not s["budget"]["stop"]
    scope = scope and not any(s["undelivered"].values()) and not any(
        n for state, n in s["regression"]["groups"].items() if state != "done")
    outcome = gates.record(c, "G11", c.id, dict(scope_complete=scope,
                           resources_released=not active(c), checkpoint=key))
    return dict(outcome, checkpoint=key, remaining=s["remaining"], scope_only=True)


def _attempt(c, data):
    row = task(c, data["id"])
    require(row["state"] in audit.ACTIVE and row["lease"] == data["lease"], "inactive or stale lease")
    return row


def _charge(c, row, data):
    cost = data.get("cost_usd")
    tokens = data.get("tokens", 0)
    require(type(tokens) is int and tokens >= 0, "invalid token count")
    if cost is not None:
        audit.amount(cost)
    c.db.execute("""UPDATE resource_usage SET actual=coalesce(?,reserved),estimated=?,tokens=?,
                    finished=? WHERE lease=? AND actual IS NULL""",
                 (cost, cost is None, tokens, time.time(), row["lease"]))


def _outcome(c, row, spec, report):
    status = report.get("status", "done")
    if row["state"] == "canceling" or status == "canceled":
        return "canceled", "STOP", "host confirmed cancellation"
    if status in ("infra_error", "failed", "blocked"):
        retry = status == "infra_error" and row["attempt"] <= c.limits()["retries"]
        return ("pending" if retry else "blocked", "RETRY" if retry else "BLOCKED",
                report.get("reason") or status)
    require(status == "done", "invalid status")
    require(isinstance(report.get("kind", "fact"), str) and report.get("kind", "fact").strip(),
            "invalid observation kind")
    require(isinstance(report.get("summary"), str) and report["summary"].strip() and
            isinstance(report.get("actor"), str) and report["actor"].strip(), "actor and summary required")
    if not gates.evidence(report.get("evidence")):
        return "review", "REVIEW", "missing evidence"
    inputs = json.loads(row["result"])
    if (spec["needs_spec"] or spec["source_ids"]) and (not memory_manager.ready(c, spec["source_ids"]) or
                               inputs["source_versions"] != gates.versions(c, spec["source_ids"])):
        return "review", "REPLAN", "source changed"
    if spec["simulation"]:
        for gate in ("G4", "G5"):
            outcome = gates.record(c, gate, row["id"], report)
            if outcome["missing"]:
                return "review", "REPLAN", gate + ": " + ", ".join(outcome["missing"])
        require(report.get("run_id") and report.get("outcome") in ("PASS", "FAIL"),
                "simulation requires run_id and PASS/FAIL outcome")
        if report["outcome"] == "FAIL":
            observed = c.stores["error"].execute("SELECT 1 FROM occurrences WHERE run_id=?",
                                                (report["run_id"],)).fetchone()
            require(observed, "ingest failures before reporting")
        snapshot = c.stores["error"].execute("SELECT snapshot FROM environment_snapshots WHERE run_id=?",
                                              (report["run_id"],)).fetchone()
        env = json.loads(snapshot[0]) if snapshot else {}
        if (env.get("artifact") != report["build_id"]
                or env.get("runtime_artifact") != report["runtime_build_id"]
                or not env.get("rtl") or env.get("built_rtl") != env.get("rtl")):
            return "review", "REPLAN", "G4 missing or mismatched run snapshot"
        if report["outcome"] == "PASS" and c.stores["error"].execute(
                "SELECT 1 FROM occurrences WHERE run_id=?", (report["run_id"],)).fetchone():
            return "review", "REVIEW", "G5 failure recorded in this run"
    report["proof"] = memory_manager.proof(c, report["evidence"])
    if spec["simulation"] and not report["proof"]:
        return "review", "REVIEW", "G5 unresolved run evidence"
    work = c.work(row["lease"])
    require(inputs["baseline"] == digest(work / "snapshot.json"), "snapshot changed")
    try:
        publication = artifact_merge.publish(c.root, work, spec["writes"], spec["reads"])
    except ValueError as exc:
        # A fresh serial attempt must rebase on the current outputs. Never replay a simulation silently.
        if not row["serial"] and not spec["simulation"]:
            c.db.execute("UPDATE tasks SET serial=1 WHERE id=?", (row["id"],))
            return "pending", "REPLAN", str(exc)
        return "review", "REVIEW", str(exc)
    report.update(inputs, **publication)
    return "done", "PASS", ""


def report(c, data):
    row = _attempt(c, data)
    spec = json.loads(row["spec"])
    result = dict(data)
    if data.get("status") == "running":
        require(row["state"] != "canceling" and data.get("job"), "job id required")
        c.db.execute("UPDATE tasks SET state='running',job=? WHERE id=?", (data["job"], row["id"]))
        return dict(id=row["id"], state="running", job=data["job"])
    _charge(c, row, data)
    state, verdict, reason = _outcome(c, row, spec, result)
    key = row["id"]
    if state == "done":
        observed = memory_manager.handle(c, "propose", dict(
            state="observed", kind=data.get("kind", "fact"), summary=result["summary"],
            task_id=key, module=spec["module"], actor=result["actor"], source="task:" + key,
            versions=spec["versions"], source_ids=spec["source_ids"],
            evidence=result["evidence"]))
        result["memory_id"] = observed["id"]
        if spec.get("testpoint") and spec["simulation"]:
            c.db.execute("UPDATE verification_items SET state=?,evidence=? WHERE id=?",
                         ("passed" if data["outcome"] == "PASS" else "failed",
                          encode(result["evidence"]), spec["testpoint"]))
        if data.get("hypothesis"):
            c.db.execute("INSERT INTO hypotheses VALUES(?,?,?,?,?,?,?)",
                         (uid(), spec["module"], None, "candidate", encode(result), key, time.time()))
    c.db.execute("UPDATE tasks SET state=?,reason=?,result=? WHERE id=?", (state, reason, encode(result), key))
    if state == "done" and not data.get("no_new_evidence"):
        c.db.execute("UPDATE projects SET stagnant=0")
    elif state != "canceled":
        c.db.execute("UPDATE projects SET stagnant=stagnant+1")
    audit.event(c, "result", key, "G5" if spec["simulation"] else "G3", verdict,
                dict(result, reason=reason), data.get("actor", "host"))
    return dict(id=key, state=state, reason=reason, verdict=verdict,
                checkpoint=audit.checkpoint(c, verdict), budget=audit.budget(c))


def cancel(c, key):
    row = task(c, key)
    require(row["state"] not in ("done", "canceled"), "terminal task")
    state = "canceling" if row["state"] in audit.ACTIVE else "canceled"
    c.db.execute("UPDATE tasks SET state=? WHERE id=?", (state, key))
    return dict(id=key, state=state, job=row["job"], lease=row["lease"])


def session(c, action, data):
    if action == "stop":
        c.db.execute("UPDATE projects SET stopped='user'")
        jobs = [cancel(c, row["id"]) for row in active(c)]
        return dict(jobs_to_reconcile=jobs, exit=finish(c, "user"))
    if action == "resume":
        c.db.execute("UPDATE tasks SET state='uncertain' WHERE state='running'")
        if data.get("new_round") is True:
            require(not active(c), "reconcile outstanding jobs first")
            c.db.execute("UPDATE projects SET session=?,started=?,stagnant=0,stopped=''", (uid(), time.time()))
        else:
            c.db.execute("UPDATE projects SET stopped='' WHERE stopped IN ('user','restored')")
        return dict(reconcile=active(c), budget=audit.budget(c), checkpoint=audit.checkpoint(c, "resume"))
    if action == "configure":
        mode = data.get("mode", c.project()["mode"])
        require(mode in MODES, "invalid mode")
        c.db.execute("UPDATE projects SET mode=?, goal=?", (mode, data.get("goal", c.project()["goal"])))
        if "limits" in data:
            audit.set_budget(c, data["limits"])
        return dict(mode=mode, budget=audit.budget(c))
    if action == "plan":
        return plan(c, data)
    if action == "finish":
        return finish(c, "requested")
    raise ValueError("unknown session command")
