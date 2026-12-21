"""Generate and validate the public development corpus with Icarus Verilog.

Only input goes to a solver. A passing validation means the trace supports
the published label, including when the supplied checker reports failures.
"""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess

from .designs import DESIGNS


def _declare(kind, fields):
    return [f"{kind} " + (f"[{width-1}:0] " if width > 1 else "") + name
            for name, width in fields]


def _bits(fields, values):
    if len(fields) != len(values) or any(not 0 <= v < 2**w for (_, w), v in zip(fields, values)):
        raise ValueError(f"Invalid vector {values} for {fields}")
    return "".join(f"{v:0{width}b}" for (_, width), v in zip(fields, values))


def _sources(design, body, change_checker=False):
    inputs = (("rst", 1),) + design.inputs
    outputs = design.outputs
    ports = _declare("input wire", inputs) + _declare("output wire", outputs)
    rtl = "module dut(input wire clk,\n           " + ",\n           ".join(ports)
    rtl += ");\n" + body + "\nendmodule\n"
    signals = ";\n  ".join(_declare("reg", inputs) + _declare("wire", outputs))
    drive = ", ".join(name for name, _ in inputs)
    sample = ", ".join(name for name, _ in outputs)
    ni, no = sum(w for _, w in inputs), sum(w for _, w in outputs)
    calls = []
    for cycle, (stimulus, expected) in enumerate(design.model()):
        if change_checker and cycle == design.checker[0]:
            expected = design.checker[1]
        calls.append(f"    step({ni}'b{_bits(inputs, stimulus)}, {no}'b{_bits(outputs, expected)});")
    tb = f"""module tb;
  reg clk;
  {signals};
  dut u_dut(clk, {drive}, {sample});
  integer cycle, errors;
  wire [{no-1}:0] observed = {{{sample}}};
  task step(input [{ni-1}:0] stimulus, input [{no-1}:0] expected);
    begin
      {{{drive}}} = stimulus;
      #5 clk = 1;
      #1;
      $display("TRACE %0d %b %b %b", cycle, stimulus, observed, expected);
      if (observed !== expected) errors = errors + 1;
      cycle = cycle + 1;
      #4 clk = 0;
    end
  endtask
  initial begin
    clk = 0;
    errors = 0;
    cycle = 0;
""" + "\n".join(calls) + """
    $display("RESULT %0d %0d", cycle, errors);
    $finish;
  end
endmodule
"""
    return {"spec": "Active-high synchronous reset. Sample outputs after each rising edge. "
                    + design.spec, "rtl": rtl, "tb": tb}


def cases():
    """Return fresh, JSON-serializable cases in stable opaque ID order."""
    result = []
    for family, design in DESIGNS.items():
        original = _sources(design, design.body)

        def add(data, kind, cause="", line=0, name=""):
            bug = f"{family}.{name}" if name else ""
            token = hashlib.sha256(f"{family}/{name}".encode()).hexdigest()[:12]
            result.append({"id": f"dev-{token}", "family": family, "input": data,
                           "truth": dict(kind=kind, cause=cause, line=line, bug_id=bug)})

        add(original, "clean")
        for name, old, new, cause in design.edits:
            if design.body.count(old) != 1:
                raise ValueError(f"Ambiguous edit in {family}.{name}")
            mutated = _sources(design, design.body.replace(old, new))
            before, after = original["rtl"].splitlines(), mutated["rtl"].splitlines()
            line, = (i for i, (a, b) in enumerate(zip(before, after), 1) if a != b)
            add(mutated, "rtl", cause, line, name)
        add(_sources(design, design.body, True), "non_rtl", design.checker[2], name="checker")
    return sorted(result, key=lambda c: c["id"])


def _validate(case, output):
    design = DESIGNS[case["family"]]
    inputs = (("rst", 1),) + design.inputs
    vectors = list(design.model())
    trace = [line.split() for line in output.splitlines() if line.startswith("TRACE ")]
    if len(trace) != len(vectors):
        raise ValueError("Missing or truncated simulation trace")
    rtl_errors, tb_errors = [], []
    errors = 0
    for cycle, (row, (stimulus, expected)) in enumerate(zip(trace, vectors)):
        _, index, drive, actual, prediction = row
        if int(index) != cycle or drive != _bits(inputs, stimulus):
            raise ValueError(f"Incorrect stimulus or order at cycle {cycle}")
        reference = _bits(design.outputs, expected)
        if actual != reference:
            rtl_errors.append(cycle)
        if prediction != reference:
            tb_errors.append(cycle)
        errors += actual != prediction
    summaries = [line for line in output.splitlines() if line.startswith("RESULT ")]
    if summaries != [f"RESULT {len(trace)} {errors}"]:
        raise ValueError("Missing result or checker and trace disagree")
    if tb_errors and rtl_errors:
        raise ValueError("Both checker and DUT diverge from reference")
    observed = "rtl" if rtl_errors else "non_rtl" if tb_errors else "clean"
    detail = f"{observed} over {len(trace)} cycles, {errors} checker mismatches"
    if errors:
        detail += f", first at cycle {(rtl_errors or tb_errors)[0]}"
    # A detected fault alone cannot validate a swapped bug ID or source line.
    published = next((item for item in cases() if item["family"] == case["family"]
                      and item["input"] == case["input"]), None)
    valid = observed == case["truth"]["kind"] and published and published["truth"] == case["truth"]
    if not valid:
        detail += ", inconsistent fixture or label"
    return {"status": "pass" if valid else "fail", "observed": observed,
            "cycles": len(trace), "detail": detail}


def simulate(case, directory):
    """Run one trusted fixture in its own directory and retain source and trace."""
    compiler = shutil.which(os.environ.get("IVERILOG", "iverilog"))
    runtime = shutil.which(os.environ.get("VVP", "vvp"))
    if not compiler or not runtime:
        return {"status": "skip", "detail": "iverilog and vvp required for RTL simulation"}
    root = Path(directory)
    try:
        root.mkdir(parents=True, exist_ok=True)
        for key in ("rtl", "tb"):
            (root / f"{key}.v").write_text(case["input"][key], encoding="ascii")
        for stage, command in [
                ("compile", [str(Path(compiler).resolve()), "-g2012", "-s", "tb",
                             "-o", "sim.vvp", "rtl.v", "tb.v"]),
                ("trace", [str(Path(runtime).resolve()), "sim.vvp"])]:
            run = subprocess.run(command, cwd=root, capture_output=True, text=True,
                                 errors="replace", timeout=30)
            (root / f"{stage}.log").write_text(run.stdout + run.stderr, encoding="utf-8")
            if run.returncode:
                return {"status": "fail", "detail": f"{stage} failed: {run.stderr or run.stdout}"}
        return _validate(case, run.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return {"status": "fail", "detail": str(exc)}
