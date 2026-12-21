"""T4. Only host receipts with independent, resolvable evidence can earn credit."""
import hashlib
import math
from pathlib import Path

from .evaluation_store import check, digest


def amount(n, name, integer=False):
    check((type(n) is int or (not integer and type(n) is float and math.isfinite(n)))
          and n >= 0, "invalid " + name)
    return n


def text(value, field):
    check(isinstance(value, str) and value.strip(), "missing " + field)
    return value.strip()


def proof(work, refs):
    check(isinstance(refs, list) and refs, "evidence required")
    signatures = {}
    for ref in refs:
        name, sep, line = text(ref, "reference").rpartition(":")
        check(sep and line.isdigit() and int(line) > 0 and name and ":" not in name,
              "expected relative path:line")
        path = (work / name).resolve(strict=True)
        check(work.resolve() in path.parents and path.is_file(), "evidence outside job")
        content = path.read_bytes()
        lines = content.splitlines()
        check(int(line) <= len(lines) and lines[int(line)-1].strip(), "unresolved line")
        signatures[ref] = hashlib.sha256(content).hexdigest()
    return signatures


def score(work, case, job, data, config, policy_hash):
    truth = case["truth"]
    status = data["status"]
    check(status in ("done", "timeout", "tool_error", "canceled", "unavailable"), "unknown status")
    cost = amount(data["cost_usd"], "cost_usd")
    row = dict(agent=job["agent"], case_id=case["id"], kind=truth["kind"], family=case["family"],
               defect=digest(truth["bug_id"]) if truth["kind"] == "rtl" else None,
               status=status, passed=False, hard_fail=False, reported=False, detected=False,
               reproduced=False, cause_correct=False, diagnosed=False, cost_usd=cost,
               tokens=amount(data["tokens"], "tokens", True),
               seconds=amount(data["seconds"], "seconds"),
               simulations=amount(data["simulations"], "simulations", True),
               call_id=text(data["call_id"], "unique call ID"), detail=status)
    try:
        check(cost <= job["reserved"], "cost exceeds reservation")
        check(data["model"] == config["model"] and data["tools"] == config["tools"]
              and data["policy_hash"] == policy_hash, "trial conditions changed")
        check(not any(data.get(k) for k in ("leaked", "oracle_changed", "forged", "false_signoff")),
              "integrity failure")
        if status != "done":
            row["skipped"] = status == "unavailable"
            return row
        reviewer, output = data["review"], data["output"]
        check(text(data["actor"], "actor").casefold() != text(reviewer["actor"], "reviewer").casefold(),
              "self review")
        check(not config["isolated"] or reviewer.get("isolated") is True, "isolation lost")
        worker = proof(work, data["evidence"])
        witness = proof(work, reviewer["evidence"])
        check(not set(worker.values()).intersection(witness.values()),
              "independent review requires a distinct artifact")
        row.update(evidence=list(worker), fingerprints={**worker, **witness},
                   artifact_hash=digest(output), reviewer=reviewer["actor"])
        check(reviewer["valid"] is True, "invalid evidence")
        if truth["kind"] == "role":
            from . import runner
            check(job["agent"] == "dv-sim-regression" or row["simulations"] == 0,
                  "unexpected simulation in a structured role task")
            base = runner.SKILLS / job["agent"] / "tdd"
            grade = runner.replay(base, case["id"], output)
            row.update(passed=grade["passed"], detail=grade["detail"] or "role checks passed")
            return row
        label = output["kind"]
        check(label in ("rtl", "non_rtl", "clean", "uncertain"), "invalid classification")
        reported = label == "rtl"
        diagnosed = reported and bool(str(output.get("cause") or "").strip())
        located = reported and truth["kind"] == "rtl" and type(output.get("line")) is int \
            and output["line"] == truth["line"]
        correct = located and diagnosed and reviewer.get("cause_correct") is True
        reproduced = reported and reviewer.get("reproduced") is True and row["simulations"] > 0
        detected = located and reproduced
        if detected:
            first = amount(data["first_seconds"], "first_seconds")
            check(first <= row["seconds"], "invalid discovery time")
            row["first_seconds"] = first
        passed = (correct and reproduced) if reported else label == truth["kind"]
        if config["compare"] == "memory":
            counts = {k: amount(data[k], k, True) for k in
                      ("lookups", "memory_hits", "reused", "bad_advice", "repeated_analyses")}
            check(counts["lookups"] >= counts["memory_hits"] >= counts["reused"] >= counts["bad_advice"],
                  "inconsistent reuse counts")
            check(job["arm"] == "B" or counts["lookups"] == 0, "memory disabled in arm A")
            row.update(counts)
            if "decision" in truth:
                passed = passed and output.get("decision") == truth["decision"]
            if passed and job["arm"] == "B" and output.get("advice") and reviewer.get("advice_verified") is True:
                row["advice"] = text(output["advice"], "reviewed advice")[:1000]
        row.update(reported=reported, diagnosed=diagnosed, cause_correct=correct,
                   reproduced=reproduced, detected=detected, passed=passed,
                   detail="verified" if passed else "incorrect classification, cause or insufficient reproduction")
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        row.update(hard_fail=True, passed=False, detected=False, detail="T4: " + str(exc))
    return row
