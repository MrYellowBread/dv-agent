"""Check traceability of a DV observation and provenance of its supporting excerpts."""


def evaluate(case, output):
    if not isinstance(output, dict):
        return ["Expected a JSON object"]
    data = case["input"]
    samples = [
        row for row in data["observations"]
        if row["signal"] == data["signal"] and row["time_ns"] == data["time_ns"]
    ]
    levels = {r["value"] for r in samples}
    if not levels:
        status = "unverified"
    elif len(levels) > 1:
        status = "conflict"
    elif any(r["source"] == "wave" for r in samples):
        status = "wave_confirmed"
    else:
        status = "log_only"

    folder = f".dv-agent/evidence/{data['case_name']}/"
    filename = {"wave": "wave.txt", "log": "log_slice.txt"}
    expected = {
        "status": status,
        "value": samples[0]["value"] if len(levels) == 1 else None,
        "refs": [r["ref"] for r in samples],
        "paths": [folder + filename[r["source"]] for r in samples],
        "followup": None if status == "wave_confirmed" else "wave.value",
    }
    errors = []
    for key, value in expected.items():
        if key not in output:
            errors.append(f"Missing {key}")
        elif type(output[key]) is not type(value) or output[key] != value:
            errors.append(f"{key} must be {value!r}")
    return errors
