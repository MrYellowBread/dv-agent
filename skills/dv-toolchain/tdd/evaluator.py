"""Resolve only the simulated inventory. No subprocesses or system probes."""


def invocation(data):
    action, paths = data["action"], data["paths"]
    target = data["make_targets"].get(action)
    if target and data["makefile"]:
        command = "make " + target
        if action == "sim.run":
            command += " TEST={test} SEED={seed}".format(**paths)
        return "project", "project", command, None

    simulation = action.startswith("sim.")
    backend = data["simulator" if simulation else "waveform"]
    commands = {
        ("sim.run", "iverilog"): ("cli", "vvp {simv} +UVM_TESTNAME={test} +ntb_random_seed={seed}"),
        ("wave.value", "wave-mcp"): (
            "mcp", "mcp:wave-mcp.wave_value(signal={sig}, time={time}, session={sess})"
        ),
        ("wave.value", "xwave"): ("cli", "tools/xwave-env value {sig} {time} -s {sess}"),
    }
    if backend not in data["available"] or (action, backend) not in commands:
        return backend, "unavailable", None, "read_log" if simulation else "read_wave_export"
    kind, template = commands[action, backend]
    return backend, kind, template.format(**paths), None


def evaluate(case, output):
    if not isinstance(output, dict):
        return ["Expected a JSON object"]
    data = case["input"]
    backend, kind, command, fallback = invocation(data)
    expected = {
        "action": data["action"], "backend": backend, "kind": kind,
        "available": command is not None, "command": command, "fallback": fallback,
    }
    errors = []
    for key, value in expected.items():
        if key not in output:
            errors.append(f"Missing {key}")
        elif type(output[key]) is not type(value) or output[key] != value:
            errors.append(f"{key} must be {value!r}")
    return errors
