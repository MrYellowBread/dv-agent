"""Review a bounded response assertion and independently replay each obligation."""


def _attempts(spec):
    lo, hi = spec["window"]
    samples = spec["samples"]
    for start, (rst_n, req, _) in enumerate(samples):
        if not rst_n or req != 1:
            continue
        for end in range(start, min(start + hi + 1, len(samples))):
            if not samples[end][0]:
                yield start, end, "aborted"
                break
            if end >= start + lo and samples[end][2] == 1:
                yield start, end, "match"
                break
            if end == start + hi:
                yield start, end, "fail"
                break
        else:
            yield start, None, "pending"


def evaluate(case, output):
    spec = case["input"]
    if not isinstance(output, dict) or not isinstance(output.get("attempts"), list):
        return ["Provide property and attempts list"]
    if spec["window"] is None:
        if all(k in output and output[k] == value for k, value in
               {"property": None, "attempts": [], "hits": None, "status": "blocked"}.items()):
            return []
        return ["Undefined latency window blocks assertion and verdict"]
    errors = []
    prop = output.get("property")
    if not isinstance(prop, dict):
        return ["Missing bounded response property"]
    for key in ("bind", "clock", "trigger", "response", "disable_iff"):
        if prop.get(key) != spec[key]:
            errors.append(f"Incorrect {key} for this assertion")
    delay, implication = prop.get("delay"), prop.get("implication")
    if (implication not in ("|->", "|=>") or not isinstance(delay, list) or len(delay) != 2
            or not all(type(d) is int and d >= 0 for d in delay)
            or [d + (implication == "|=>") for d in delay] != spec["window"]):
        errors.append("Implication offset and delay do not implement the response window")
    attempts = list(_attempts(spec))
    if len(output["attempts"]) != len(attempts):
        errors.append("Account for every enabled trigger exactly once")
    for row, (start, end, result) in zip(output["attempts"], attempts):
        expected = {"start": start, "end": end, "result": result}
        if not isinstance(row, dict) or any(
                k not in row or type(row[k]) is not type(v) or row[k] != v for k, v in expected.items()):
            errors.append(f"Incorrect outcome or resolution edge for trigger at {start}")
    results = [a[2] for a in attempts]
    if type(output.get("hits")) is not int or output["hits"] != results.count("match"):
        errors.append("Only matched obligations contribute to coverage")
    status = next((s for s in ("fail", "pending") if s in results),
                  "pass" if "match" in results else "vacuous")
    if output.get("status") != status:
        errors.append("Incorrect assertion verdict or vacuity classification")
    return errors
