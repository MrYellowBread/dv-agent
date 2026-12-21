"""Blind FIFO acceptance. Run python -B -m unittest -v tests.test_v4_fifo.

The contract is a depth-four, first-word-fall-through FIFO. At full, a
simultaneous read frees space for that cycle's write. At empty a read never
bypasses a concurrent write. The DUT uses circular pointers and the checker
uses an independent shifting queue. No simulator is required for trace tests.
"""
import os
import random
import shutil
import subprocess
import sys
import unittest
from collections import deque
from pathlib import Path

from tests.helpers import temp_dir
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/dv-agent/scripts"))
from orchestrate import run
from project_store import digest


RTL = """
module fifo(input wire clk, rst, wr, rd, input wire [7:0] din,
            output wire full, empty, output wire [7:0] dout);
  reg [7:0] mem [0:3];
  reg [1:0] head, tail;
  reg [2:0] used;
  assign full = (used == 4);
  assign empty = (used == 0);
  assign dout = mem[head];
  wire pop = rd && !empty;
  wire push = wr && (!full || pop);
  always @(posedge clk) begin
    if (rst) begin
      used <= 0;
      head <= 0;
      tail <= 0;
    end else begin
      if (push) begin
        mem[tail] <= din;
        tail <= tail + 1'b1;
      end
      if (pop) head <= head + 1'b1;
      case ({push,pop})
        2'b10: used <= used + 1'b1;
        2'b01: used <= used - 1'b1;
        default: used <= used;
      endcase
    end
  end
endmodule
"""

TB = """
module tb;
  reg clk, rst, wr, rd;
  reg [7:0] din;
  wire [7:0] dout;
  wire full, empty;
  fifo dut(clk,rst,wr,rd,din,full,empty,dout);
  reg [7:0] expected [0:3];
  integer n, errors, cycles, j;
  always #5 clk = ~clk;
  task drive;
    input w, r;
    input [7:0] d;
    begin
      @(negedge clk);
      rst = 0;
      wr = w;
      rd = r;
      din = d;
      #1;
      $display("TRACE %0d %0d %0d %0d", cycles, full, empty, dout);
      if (full !== (n == 4) || empty !== (n == 0))
        errors = errors + 1;
      if (r && n > 0) begin
        if (dout !== expected[0]) errors = errors + 1;
        for (j = 1; j < n; j = j + 1)
          expected[j-1] = expected[j];
        n = n - 1;
      end
      if (w && n < 4) begin
        expected[n] = d;
        n = n + 1;
      end
      cycles = cycles + 1;
      @(posedge clk);
    end
  endtask
  initial begin
    clk = 0; rst = 1; wr = 0; rd = 0; din = 0;
    n = 0; errors = 0; cycles = 0;
    // VECTORS
    $display("RESULT %0d %0d", cycles, errors);
    $finish;
  end
endmodule
"""


def vectors():
    rng = random.Random(1007)
    sequence = [(0, 1, 0), (1, 1, 11), (1, 0, 12), (1, 0, 13), (1, 0, 14),
                (1, 0, 15), (1, 1, 16)] + [(0, 1, 0)] * 5
    sequence += [(rng.randrange(2), rng.randrange(2), rng.randrange(256)) for _ in range(128)]
    return sequence + [(0, 1, 0)] * 5


def check_trace(output, stimuli):
    """Replay observations without using the DUT's flags to predict acceptance."""
    lines = [line.split() for line in output.splitlines() if line.startswith("TRACE ")]
    if len(lines) != len(stimuli):
        raise ValueError("missing or truncated simulation trace")
    queue = deque()
    errors = []
    for cycle, (observed, (wr, rd, value)) in enumerate(zip(lines, stimuli)):
        _, index, full, empty, data = observed
        if int(index) != cycle:
            raise ValueError("out-of-order trace")
        if (full, empty) != (str(int(len(queue) == 4)), str(int(not queue))):
            errors.append((cycle, "flags"))
        if rd and queue and data != str(queue.popleft()):
            errors.append((cycle, "data"))
        if wr and len(queue) < 4:
            queue.append(value)
    summaries = [line for line in output.splitlines() if line.startswith("RESULT ")]
    if summaries != ["RESULT {} {}".format(len(stimuli), len(errors))]:
        raise ValueError("absent result or simulator and Python scoreboards disagree")
    return errors


def run_blind(directory, sources, compiler, runtime):
    """Compile and classify opaque samples without access to the answer key."""
    stimuli = vectors()
    calls = ["drive({}, {}, {});".format(*vector) for vector in stimuli]
    bench = TB.replace("// VECTORS", "\n    ".join(calls))
    observations = {}
    run(directory, "project", "init", dict(goal="classify FIFO samples", mode="auto",
                                          data_dir=str(directory / "state")))
    for index, source in enumerate(sources):
        key = "sample-{:02d}".format(index)
        run(directory, "task", "add", dict(id=key, skill="dv-sim-regression", goal="exercise FIFO",
                                          testpoint=key))
        assignment, = run(directory, "task", "next")["dispatch"]
        build = Path(assignment["paths"]["build_dir"])
        sim = Path(assignment["paths"]["sim_dir"])
        (build / "fifo.v").write_text(source, encoding="ascii")
        (build / "tb.v").write_text(bench, encoding="ascii")
        for cwd, command in [(build, [compiler, "-g2012", "-s", "tb", "-o", "sim.vvp", "fifo.v", "tb.v"]),
                             (sim, [runtime, str(build / "sim.vvp")])]:
            if cwd == sim:
                artifact = digest(build / "sim.vvp")
                rtl = digest(build / "fifo.v")
                run(directory, "error", "snapshot", dict(run_id=key, environment=dict(
                    rtl=rtl, built_rtl=rtl, tb=digest(build / "tb.v"), artifact=artifact,
                    runtime_artifact=digest(Path(command[-1])), files=[(build / "fifo.v").relative_to(directory).as_posix()])))
            result = subprocess.run(command, cwd=cwd, timeout=60, capture_output=True,
                                    text=True, errors="replace")
            if result.returncode:
                raise AssertionError("{} failed\n{}\n{}".format(command, result.stdout, result.stderr))
        trace = sim / "trace.log"
        trace.write_text(result.stdout, encoding="utf-8")
        errors = check_trace(result.stdout, stimuli)
        observations[index] = errors[0] if errors else None
        if errors:
            run(directory, "error", "ingest", dict(run_id=key, events=[
                dict(test="fifo", module="fifo", seed=1007, first_error=str(errors[0]),
                     signature="FIFO_" + errors[0][1], first_error_line=errors[0][0] + 1)]))
        receipt = run(directory, "task", "report", dict(
            id=key, lease=assignment["lease"], actor="trace-checker", summary=str(observations[index]),
            evidence=[trace.relative_to(directory).as_posix()], run_id=key,
            compiled=True, smoke_passed=True, build_id=artifact, runtime_build_id=digest(build / "sim.vvp"),
            triggered=True, checker_executed=True, assertions_nonvacuous=True, outcome="FAIL" if errors else "PASS"))
        if receipt["state"] != "done":
            raise AssertionError(receipt)
    status = run(directory, "report", "summary")
    failures = sum(value is not None for value in observations.values())
    if (status["regression"]["failures"] != failures or status["verification"].get("failed", 0) != failures
            or status["verification"].get("passed", 0) != len(sources) - failures):
        raise AssertionError(status)
    return observations


class FifoAcceptance(unittest.TestCase):
    def test_offline_trace_checker(self):
        stimuli = [(1, 1, 11), (0, 1, 0), (0, 1, 0)]
        trace = "TRACE 0 0 1 x\nTRACE 1 0 0 11\nTRACE 2 0 1 11\nRESULT 3 0"
        self.assertEqual(check_trace(trace, stimuli), [])
        bad = trace.replace("0 0 11", "0 0 x").replace("3 0", "3 1")
        self.assertEqual(check_trace(bad, stimuli), [(1, "data")])
        with self.assertRaises(ValueError):
            check_trace(trace.split("RESULT")[0], stimuli)

    def test_blind_rtl(self):
        compiler = shutil.which(os.environ.get("IVERILOG", "iverilog"))
        runtime = shutil.which(os.environ.get("VVP", "vvp"))
        if not compiler or not runtime:
            self.skipTest("iverilog and vvp required for real RTL simulation")
        # Mutants respectively drop a write on full exchange and skip slot zero on wrap.
        variants = [(RTL, None),
                    (RTL.replace("(!full || pop)", "!full"), (7, "flags")),
                    (RTL.replace("head + 1'b1", "(head == 3) ? 1 : head + 1'b1"), (10, "data"))]
        random.Random(713).shuffle(variants)
        with temp_dir("blind-fifo-") as root:
            actual = run_blind(Path(root), [source for source, _ in variants],
                               str(Path(compiler).resolve()), str(Path(runtime).resolve()))
        self.assertEqual(actual, {i: answer for i, (_, answer) in enumerate(variants)})
