"""Independent, single-tick scheduler oracle for proposed controller actions."""


def evaluate(case, output):
    if not isinstance(output, dict):
        return ["Expected an action object"]
    env = case["input"]
    available = env["limit"] - len(env["running"])
    balance = env["max_usd"] - env["spent"] - env["reserved"]
    writers = {p for task in env["running"] for p in task["writes"]}
    selected = []
    for task in sorted(env["ready"], key=lambda t: t["priority"]):
        if available <= 0 or task["cost"] > balance:
            continue
        if not set(task["deps"]).issubset(env["done"]) or writers.intersection(task["writes"]):
            continue
        if task["proof_required"] and not env["verified"]:
            continue
        selected.append(task["id"])
        writers.update(task["writes"])
        balance -= task["cost"]
        available -= 1
    reason = "dispatch" if selected else ("budget" if balance <= 0 else
                                         "wait" if env["running"] else "review")
    issues = []
    if output.get("dispatch") != selected:
        issues.append("Invalid priority, unmet dependency, insufficient proof or conflicting writer")
    if output.get("action") != reason:
        issues.append("Wrong exit condition")
    return issues
