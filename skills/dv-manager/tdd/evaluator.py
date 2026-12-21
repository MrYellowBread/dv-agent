"""Score a status snapshot using the project SPI and slack bands."""


def evaluate(case, output):
    if not isinstance(output, dict):
        return ["Expected a JSON object"]
    data = case["input"]
    rows = data["primary_status"]
    total = data["manifest_count"]
    progress = 100 * len(rows) / total if rows is not None and total else None
    passed = 100 * rows.count("PASS") / len(rows) if rows else None
    due = sum(end <= data["as_of"] for end in data["scheduled_ends"])
    completed = sum(s in ("passing", "implemented") for s in data["task_status"])
    spi = completed / due if due else None
    slack = min(data["slack_days"]) if data["slack_days"] else None

    policy = data["policy"]
    bands = {}
    if spi is not None and spi < policy["green_spi"]:
        bands["spi"] = "red" if spi < policy["amber_spi"] else "amber"
    if slack is not None and slack < 0:
        bands["slack"] = "red" if -slack > policy["amber_slack_days"] else "amber"
    health = "unknown"
    if spi is not None:
        health = "red" if "red" in bands.values() else "amber" if bands else "green"
    metrics = {"progress_pct": progress, "pass_pct": passed, "spi": spi, "min_slack": slack}
    expected = {k: round(v, 2) if v is not None else None for k, v in metrics.items()}
    expected.update(health=health, triggers=list(bands),
                    missing=[k for k, v in metrics.items() if v is None])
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
