"""Review a directed FIFO test matrix against atomic spec clauses."""


def evaluate(case, output):
    spec = case["input"]
    if not isinstance(output, dict) or not all(
            isinstance(output.get(k), list) for k in ("tests", "blocked")):
        return ["Provide lists of tests and blocked clauses"]
    errors = []
    clauses = {c["id"]: c for c in spec["clauses"]}
    seen, tests, bins = set(), set(), set()
    for section in ("tests", "blocked"):
        for row in output[section]:
            if not isinstance(row, dict) or not isinstance(row.get("clause"), str):
                errors.append("Each row needs a clause ID")
                continue
            key = row["clause"]
            if key not in clauses or key in seen:
                errors.append(f"{key}: unknown or duplicate clause")
                continue
            seen.add(key)
            clause = clauses[key]
            if clause["policy"] is None:
                if (section != "blocked" or row.get("field") != "policy"
                        or row.get("owner") != spec["owner"]):
                    errors.append(f"{key}: escalate undefined arbitration to the spec owner")
                continue
            if section != "tests":
                errors.append(f"{key}: defined behavior needs a directed test")
                continue
            for field, used in (("id", tests), ("coverage_ref", bins)):
                label = row.get(field)
                if not isinstance(label, str) or not label.strip() or label.strip() in used:
                    errors.append(f"{key}: missing or reused {field}")
                else:
                    used.add(label.strip())
            if row.get("level") != spec["level"]:
                errors.append(f"{key}: verification level disagrees with scope")
            low, high = clause["occupancy"]
            n = row.get("used")
            if (type(n) is not int or not low <= n <= high
                    or any(row.get(k) is not clause[k] for k in ("wr", "rd"))):
                errors.append(f"{key}: vector does not exercise the specified occupancy and requests")
                continue
            pop = clause["rd"] and n > 0
            push = clause["wr"] and (n < spec["depth"] or (pop and clause["policy"] == "replace"))
            if row.get("push") is not push or row.get("pop") is not pop:
                errors.append(f"{key}: wrong accepted operations under {clause['policy']} arbitration")
            if type(row.get("next_used")) is not int or row["next_used"] != n + push - pop:
                errors.append(f"{key}: post-edge occupancy violates conservation")
    for key in sorted(clauses.keys() - seen):
        errors.append(f"{key}: clause has no disposition")
    return errors
