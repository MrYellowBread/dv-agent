"""Calculate a functional cross from accepted monitor transactions."""
from itertools import product


def evaluate(case, output):
    spec = case["input"]
    if not isinstance(output, dict):
        return ["Provide a functional coverage report"]
    legal = {f"{op}/{size}" for op, size in product(spec["ops"], spec["sizes"])}
    legal -= set(spec["prohibited"])
    errors = []
    if type(output.get("total")) is not int or output["total"] != len(legal):
        errors.append("Denominator must include all and only legal cross bins")
    blocked = spec["monitor"] is None
    source = None if blocked else "monitor"
    if "sample_source" not in output or output["sample_source"] != source:
        errors.append("Monitor is the only valid sampling source")
    hits = {} if blocked else dict.fromkeys(legal, 0)
    illegal = []
    for cycle, reset, valid, ready, op, size in spec["monitor"] or []:
        if reset or not (valid and ready):
            continue
        key = f"{op}/{size}"
        if key in legal:
            hits[key] += 1
        else:
            illegal.append(cycle)
    holes = {k: "dv-stimulus" for k, n in hits.items() if n < spec["at_least"]}
    if (output.get("hits") != hits
            or any(type(n) is not int for n in output["hits"].values())):
        errors.append("Cross counts disagree with accepted monitor transfers")
    if (output.get("illegal_cycles") != illegal
            or any(type(n) is not int for n in output["illegal_cycles"])):
        errors.append("Prohibited transfer cycles missing or misclassified")
    if output.get("holes") != holes:
        errors.append("Route every below-threshold legal bin to dv-stimulus")
    count = None if blocked else len(legal) - len(holes)
    if "covered" not in output or type(output["covered"]) is not type(count) or output["covered"] != count:
        errors.append("Covered count must apply at_least per bin")
    status = "blocked" if blocked else "violation" if illegal else "gaps" if holes else "covered"
    if output.get("status") != status:
        errors.append("Functional status disagrees with monitor evidence")
    return errors
