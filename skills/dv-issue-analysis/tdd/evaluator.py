"""Reconcile reviewed labels and date evidence by issue ID."""
from datetime import date


def evaluate(case, output):
    if not isinstance(output, dict):
        return ["Expected a JSON object"]
    data = case["input"]
    ticket = data["ticket"]
    review = next((r for r in data["reviewed"] if r["ticket"] == ticket), {})
    created = data["created_at"]
    occurred = min((row["date"] for row in data["failures"]
                    if row["ticket"] == ticket and row["date"] <= created), default=None)
    baseline = occurred or created
    timeline = sorted(data["timeline"], key=lambda r: r["start"])

    def covers(row, day):
        return row["start"] <= day and (not row["end"] or day <= row["end"])

    matches = [row for row in timeline if covers(row, baseline)]
    candidates = [r["phase"] for r in timeline if covers(r, created) or covers(r, baseline)]
    phase = matches[-1] if matches else None
    day = None
    if phase:
        day = (date.fromisoformat(baseline) - date.fromisoformat(phase["start"])).days + 1
    expected = {
        "ticket": ticket,
        "module": review.get("module"), "type": review.get("type"),
        "cause": review.get("cause"), "review_ref": review.get("ref"),
        "registered_at": created, "occurred_at": occurred,
        "phase": phase["phase"] if phase else None, "relative_day": day,
        "candidates": candidates, "conflict": len(candidates) > 1,
        "needs_review": not review or not phase or len(candidates) > 1,
    }
    errors = []
    for key, value in expected.items():
        if key not in output:
            errors.append(f"Missing {key}")
        elif type(output[key]) is not type(value) or output[key] != value:
            errors.append(f"{key} must be {value!r}")
    return errors
