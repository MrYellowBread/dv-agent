"""Check a smoke gate and reproducible retry without starting the simulator."""


def evaluate(case, output):
    if not isinstance(output, dict):
        return ["Expected a JSON object"]
    data = case["input"]
    run, log = data["run"], data["log"]
    test, seed = run["test"], run["seed"]
    status, blocker = "pass", None
    required = ("seed", "exit_code", "uvm_error", "uvm_fatal", "report_complete", "comparisons")
    if not log or any(log.get(key) is None for key in required):
        status, blocker = "insufficient", "missing_log_data"
    elif log["seed"] != seed:
        status, blocker = "fail", "seed_mismatch"
    elif log["exit_code"]:
        status, blocker = "fail", "simulator_exit"
    elif log["uvm_error"] or log["uvm_fatal"]:
        status, blocker = "fail", "uvm_failure"
    elif not log["report_complete"]:
        status, blocker = "insufficient", "incomplete_report"
    elif log["comparisons"] <= 0:
        status, blocker = "fail", "idle_scoreboard"

    expected = {
        "status": status, "blocker": blocker, "seed": seed,
        "log_path": f"logs/{test}__seed{seed}.log",
        "next_stage": "directed" if status == "pass" else "smoke",
        "rerun": None if status == "pass" else (
            f"cd {run['workdir']} && make {run['target']} TEST={test} SEED={seed}"
        ),
    }
    errors = []
    for key, value in expected.items():
        if key not in output:
            errors.append(f"Missing {key}")
        elif type(output[key]) is not type(value) or output[key] != value:
            errors.append(f"{key} must be {value!r}")
    return errors
