"""Validate directed incrementing burst programs without executing agent code."""


def evaluate(case, output):
    cfg = case["input"]
    if not isinstance(output, dict) or not isinstance(output.get("scenarios"), list):
        return ["Provide a scenario list"]
    missing = [key for key, value in cfg.items() if value is None]
    blocked = output.get("blocked")
    if (not isinstance(blocked, list) or len(blocked) != len(missing)
            or not all(key in blocked for key in missing)):
        return ["Identify missing burst constraints or sequencer configuration"]
    if missing:
        return ["Cannot generate bursts with incomplete configuration"] if output["scenarios"] else []

    width, page = cfg["beat_bytes"], cfg["page_bytes"]
    remaining = dict(cfg["testpoints"])
    names, programs = set(), set()
    errors = []
    for row in output["scenarios"]:
        if not isinstance(row, dict) or not isinstance(row.get("testpoint"), str):
            return ["Each scenario needs a testpoint identifier"]
        key = row["testpoint"]
        target = remaining.pop(key, None)
        if not target:
            errors.append(f"{key}: unknown or duplicate testpoint")
            continue
        name = row.get("sequence")
        if not isinstance(name, str) or not name.isidentifier() or name in names:
            errors.append(f"{key}: missing or duplicate sequence identifier")
        else:
            names.add(name)
        if (type(row.get("seed")) is not int
                or any(row.get(k) != cfg[k] for k in ("seed", "sequencer", "item"))):
            errors.append(f"{key}: replay seed, sequencer or item mismatch")
        bursts = row.get("bursts")
        inject = target == "misaligned"
        if not isinstance(bursts, list) or len(bursts) != (2 if inject else 1):
            errors.append(f"{key}: wrong burst count or missing recovery")
            continue
        program = []
        for i, burst in enumerate(bursts):
            if not isinstance(burst, dict) or any(type(burst.get(k)) is not int for k in ("addr", "beats")):
                return [f"{key}: each burst needs integer addr and beats"]
            addr, beats = burst["addr"], burst["beats"]
            program.append((addr, beats))
            last = addr + beats * width - 1
            if not (1 <= beats <= cfg["max_beats"] and cfg["base"] <= addr <= last <= cfg["limit"]):
                errors.append(f"{key}[{i}]: burst length or address out of range")
            if addr // page != last // page:
                errors.append(f"{key}[{i}]: burst crosses a page")
            if bool(addr % width) != (inject and i == 0):
                errors.append(f"{key}[{i}]: incorrect alignment or injection phase")
            if target == "max_length" and beats != cfg["max_beats"]:
                errors.append(f"{key}: did not exercise maximum length")
            if target == "page_end" and (last + 1) % page:
                errors.append(f"{key}: last byte must hit the page boundary")
            if target == "single" and beats != 1:
                errors.append(f"{key}: expected a single beat")
        if tuple(program) in programs:
            errors.append(f"{key}: sequence duplicates an existing directed program")
        programs.add(tuple(program))
    for key in sorted(remaining):
        errors.append(f"{key}: no scenario")
    return errors
