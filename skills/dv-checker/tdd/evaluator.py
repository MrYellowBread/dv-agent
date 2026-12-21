"""Replay a tagged monitor trace against a specification-derived model."""
from collections import defaultdict, deque


def _replay(trace):
    queued = defaultdict(deque)
    checks = []
    flushed = 0
    for cycle, kind, tag, data in trace["events"]:
        if kind == "reset":
            flushed += sum(map(len, queued.values()))
            queued.clear()
        elif kind == "req":
            rule = trace["rule"]
            expected = (data + rule["add"]) % (1 << rule["width"])
            queued[tag].append((cycle, expected))
        else:
            expected = queued[tag].popleft()[1] if queued[tag] else None
            result = "unexpected" if expected is None else "match" if data == expected else "mismatch"
            checks.append((cycle, tag, expected, data, result))
    pending = sorted((cycle, tag, data) for tag, queue in queued.items() for cycle, data in queue)
    for _, tag, expected in pending:
        checks.append((trace["end_cycle"], tag, expected, None, "missing"))
    return checks, flushed


def evaluate(case, output):
    trace = case["input"]
    if not isinstance(output, dict) or not isinstance(output.get("checks"), list):
        return ["Provide checks as a list"]
    source = trace["rule"] and trace["rule"]["ref"]
    checks, flushed = _replay(trace) if source else ([], 0)
    blocked = "rule" if not source else "comparisons" if not checks else None
    failed = any(check[-1] != "match" for check in checks)
    verdict = "blocked" if blocked else "fail" if failed else "pass"
    errors = []
    if "source" not in output or output["source"] != source:
        errors.append("Wrong independent specification source")
    if "blocked" not in output or output["blocked"] != blocked:
        errors.append("Incorrect missing rule or empty-comparison disposition")
    if type(output.get("flushed")) is not int or output["flushed"] != flushed:
        errors.append("Reset flush count disagrees with outstanding predictions")
    if output.get("verdict") != verdict:
        errors.append("Verdict inconsistent with scoreboard results")
    if len(output["checks"]) != len(checks):
        errors.append("Missing or extra comparison records")
    fields = ("cycle", "tag", "expected", "actual", "result")
    for row, check in zip(output["checks"], checks):
        for key, value in zip(fields, check):
            if (not isinstance(row, dict) or key not in row
                    or type(row[key]) is not type(value) or row[key] != value):
                errors.append(f"Cycle {check[0]}, tag {check[1]}: incorrect {key}")
    return errors
