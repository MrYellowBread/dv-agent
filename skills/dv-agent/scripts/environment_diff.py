"""Capture project-local source evidence separately from build and runtime facts."""
import hashlib
import subprocess
from pathlib import Path

TRIGGERS = ("test", "sequence", "scenario", "signal", "checkpoint", "plusargs")


def project_file(root, name):
    root = Path(root).resolve()
    path = (root / name).resolve()
    if root not in path.parents:
        raise ValueError(f"outside project: {name}")
    return path


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(131072), b""):
            sha.update(chunk)
    return sha.hexdigest()


def capture(root, environment):
    env = dict(environment)
    env["fingerprints"] = {name: digest(project_file(root, name))
                           for name in env.get("files", [])}
    def git(*args):
        try:
            return subprocess.run(
                ["git", "--no-optional-locks", "-C", str(root), *args],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10,
                check=True, encoding="utf-8", errors="replace").stdout.rstrip()
        except (OSError, subprocess.SubprocessError):
            return None

    if git("rev-parse", "--is-inside-work-tree") == "true":
        status = git("status", "--porcelain", "--", ".", ":(exclude).dv-agent")
        env["git"] = {"commit": git("rev-parse", "HEAD"),
                      "branch": git("symbolic-ref", "--short", "HEAD"),
                      "changes": status.splitlines() if status is not None else None}
    return env


def _source_evidence(old, new, target, target_files, cited_file):
    """Only files recorded in the original snapshot can establish a change."""
    original, current = old.get("fingerprints", {}), new.get("fingerprints", {})
    paths = target_files or []
    if not paths and cited_file in original:
        paths = [cited_file]
    if not paths and target == "rtl":
        paths = [p for p in original if Path(p).suffix.lower() in
                 {".v", ".sv", ".vh", ".svh", ".vhd", ".vhdl"}]
    if not paths:
        return "untracked"
    if any(not original.get(p) or not current.get(p) for p in paths):
        return "incomplete"
    return "changed" if any(original[p] != current[p] for p in paths) else "unchanged"


def compare(old, new, before, after, *, target="rtl", expected=None, target_files=None,
            cited_file=None, passed=False, triggered=False, fixed=False):
    """Report observations. No build or trigger evidence is inferred from a commit."""
    changes = {key: [old.get(key), new.get(key)] for key in sorted(old.keys() | new.keys())
               if old.get(key) != new.get(key)}
    triggers = [key for key in TRIGGERS if before.get(key) and after.get(key)
                and before[key] != after[key]]
    same = all(not before.get(key) or before[key] == after.get(key) for key in TRIGGERS)
    same = same and bool(before.get("test") and str(before.get("seed", ""))) and (
        str(before["seed"]) == str(after.get("seed", "")))
    def version(value):
        if isinstance(value, str) and value.strip().lower() not in ("", "unknown", "n/a", "-", "未知"):
            return value
    source, prior = version(new.get(target)), version(old.get(target))
    built = version(new.get("built_" + target))
    artifact, running = version(new.get("artifact")), version(new.get("runtime_artifact"))
    evidence = _source_evidence(old, new, target, target_files, cited_file)
    linked = source == expected if expected else bool(target_files and evidence == "changed")
    stage, decision = "proposed", "unknown"
    if source and prior:
        if evidence == "unchanged":
            decision = "unchanged"
        elif evidence == "incomplete":
            decision = "unknown"
        elif source == prior:
            if not (changes.keys() & {"fingerprints", "git"}):
                decision = "unchanged"
        elif not expected or source == expected:
            stage = "source_changed"
            if built and built != source:
                decision = "not_rebuilt"
            elif built and artifact:
                stage = "built"
                if running and running != artifact:
                    decision = "old_artifact"
                elif running:
                    stage = "running"
                    if same and triggered is True:
                        stage = "triggered"
                        if passed and linked:
                            stage = decision = "verified"
                        elif not passed:
                            decision = "reanalyze"
                    elif not passed:
                        decision = "reanalyze"
    if triggers:
        decision = "new_candidate"
    elif fixed and not passed:
        decision = "regression_or_new_cause"
    return {"decision": decision, "stage": stage, "changes": changes,
            "target_evidence": evidence,
            "different_triggers": triggers, "same_replay": same}
