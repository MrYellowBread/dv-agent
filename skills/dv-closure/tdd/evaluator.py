"""Apply project gates before rounding. Never infer assertion passes from zero failures."""


def percent(count, total):
    return 100 * count / total if total else None


def rounded(value):
    return round(value, 2) if value is not None else None


def evaluate(case, output):
    if not isinstance(output, dict):
        return ["Expected a JSON object"]
    data = case["input"]
    policy = data["policy"]
    cov, props = data["coverage"], data["assertions"]
    window = data["regression"][-policy["rounds"]:]
    coverage = percent(cov["hit"], cov["total"] - cov["reviewed_ignore"]) if cov else None
    assertions = percent(props["pass"], sum(props.values())) if props else None
    flaky = None
    if len(window) == policy["rounds"]:
        flaky = percent(sum(r["flaky"] for r in window), sum(r["executed"] for r in window))

    blockers = []
    if coverage is None or coverage < policy["functional_min_pct"]:
        blockers.append("coverage")
    if (flaky is None or flaky > policy["flaky_max_pct"]
            or any(r["new_open"] for r in window)):
        blockers.append("stability")
    if assertions is None or assertions < policy["assertion_min_pct"]:
        blockers.append("assertions")
    expected = {
        "functional_pct": rounded(coverage),
        "round_ids": [r["id"] for r in window],
        "flaky_pct": rounded(flaky),
        "assertion_pct": rounded(assertions),
        "blockers": blockers,
        "recommendation": "hold" if blockers else "ready",
        "policy_ref": policy["source"],
    }
    errors = []
    for key, value in expected.items():
        if key not in output:
            errors.append(f"Missing {key}")
            continue
        actual = output[key]
        if isinstance(value, float):
            valid = type(actual) in (int, float) and actual == value
        else:
            valid = type(actual) is type(value) and actual == value
        if not valid:
            errors.append(f"{key} must be {value!r}")
    return errors
