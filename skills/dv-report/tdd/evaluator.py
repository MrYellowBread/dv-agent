"""Reconcile a report extract against its cited primary run and upstream decision."""


def evaluate(case, output):
    if not isinstance(output, dict):
        return ["Expected a JSON object"]
    data = case["input"]
    primary = data["primary_status"]
    executed = len(primary) if primary is not None else None
    passed = primary.count("PASS") if primary is not None else None
    closure = data["closure"] or {}
    expected = {
        "round": data["round"],
        "executed": executed,
        "passed": passed,
        "pass_pct": round(100 * passed / executed, 2) if executed else None,
        "status_source": data["summary_path"] + "#status" if primary is not None else None,
        "closure": closure.get("recommendation"),
        "closure_ref": closure.get("ref"),
        "open_owners": {i["id"]: i["owner"] for i in data["open_items"] if i["status"] == "open"},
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
