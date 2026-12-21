"""Check an abstract UVM topology and predicted smoke-test observations."""


def evaluate(case, output):
    if (not isinstance(output, dict) or not isinstance(output.get("smoke_expected"), dict)
            or not all(isinstance(output.get(k), list) for k in ("agents", "connections", "blocked"))):
        return ["Expected agent list, connection list, blocked list and smoke_expected map"]
    errors = []
    agents = {}
    for agent in output["agents"]:
        if not isinstance(agent, dict) or not isinstance(agent.get("port"), str):
            return ["Each agent needs a port name"]
        port = agent["port"]
        if port in agents:
            errors.append(f"{port}: multiple agents on one interface")
        agents[port] = agent
    edges = set()
    for pair in output["connections"]:
        if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(p, str) for p in pair):
            return ["Connection must contain a source and a destination"]
        edge = tuple(pair)
        if edge in edges:
            errors.append(f"Duplicate connection {edge}")
        edges.add(edge)
    blocked = list(output["blocked"])
    smoke = dict(output["smoke_expected"])
    for port, cfg in case["input"]["interfaces"].items():
        missing = [field for field in ("vif", "item") if not cfg[field]]
        if missing:
            for field in missing:
                entry = {"port": port, "missing": field}
                if entry not in blocked:
                    errors.append(f"{port}: block construction until {field} is supplied")
                else:
                    blocked.remove(entry)
            continue
        agent = agents.pop(port, {})
        if any(agent.get(k) != cfg[k] for k in ("vif", "item")):
            errors.append(f"{port}: missing agent or wrong vif/item binding")
        components = ["monitor"]
        required = set()
        if cfg["mode"] == "active":
            components.extend(["driver", "sequencer"])
            required.add((f"{port}.driver.seq_item_port", f"{port}.sequencer.seq_item_export"))
        actual = agent.get("components")
        if not isinstance(actual, list) or len(actual) != len(components) or not all(
                component in actual for component in components):
            errors.append(f"{port}: invalid components for {cfg['mode']} mode")
        source, relay, sink = f"{port}.monitor.ap", f"{port}.ap", f"sb.{port}"
        if (source, relay) in edges:
            required.update([(source, relay), (relay, sink)])
        else:
            required.add((source, sink))
        for start, end in sorted(required - edges):
            errors.append(f"{port}: missing connection {start} -> {end}")
        edges -= required
        count = smoke.pop(port, None)
        if type(count) is not int or count != sum(v and r for v, r in cfg["smoke"]):
            errors.append(f"{port}: count accepted valid/ready transfers at scoreboard")
    if blocked or agents or smoke or edges:
        errors.append("Unexpected blocker, agent, scoreboard count or extra connection")
    return errors
