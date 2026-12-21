"""Align log and waveform evidence and check the earliest divergent stage."""


def evaluate(case, output):
    spec = case["input"]
    if not isinstance(output, dict):
        return ["Provide a structured debug report"]
    first = min((e for e in spec["log"] if e["severity"] == "ERROR"),
                key=lambda e: (e["time_ns"], e["line"]))
    time_ps = first["time_ns"] * 1000
    sample = next((s for s in spec["wave"] if s["ps"] == time_ps), None)
    run = spec["run"]
    replay = spec["rerun"]
    reproduced = bool(replay and replay["seed"] == run["seed"]
                      and replay["signature"] == first["signature"])
    expected, owner = None, "unknown"
    if sample:
        expected = (sample["input"] + spec["add"]) % 256
        if sample["out"] != expected:
            owner = "RTL"
        elif first["observed"] != sample["out"]:
            owner = "TB"
        elif first["predicted"] != expected:
            owner = "model"
    if owner == "unknown":
        confidence = "insufficient"
        action = "inspect_log" if sample else "capture_wave"
    else:
        confidence = "confirmed" if reproduced else "suspected"
        action = "handoff" if reproduced else "replay_seed"

    errors = []
    if output.get("run") != run or type(output["run"]["seed"]) is not int:
        errors.append("Reproduction must preserve test, seed and revision")
    location = {"line": first["line"], "time_ns": first["time_ns"]}
    if output.get("first") != location or any(type(n) is not int for n in output["first"].values()):
        errors.append("First error must reference the earliest ERROR line and timestamp")
    facts = {
        "sample_ps": time_ps if sample else None,
        "expected": expected,
        "owner": owner,
        "source": spec["drivers"].get(owner),
        "confidence": confidence,
        "next_action": action,
    }
    for key, value in facts.items():
        if key not in output or type(output[key]) is not type(value) or output[key] != value:
            errors.append(f"{key} conflicts with aligned waveform, arithmetic rule or replay evidence")
    return errors
