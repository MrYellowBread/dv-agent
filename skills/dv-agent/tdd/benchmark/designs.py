"""Small synchronous designs and independent, directed reference models.

Each model yields (inputs including rst, outputs after the clock edge).
No model uses a DUT observation to decide what should happen next.
"""
from collections import deque
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Design:
    spec: str
    inputs: tuple
    outputs: tuple
    body: str
    model: Callable
    # Each edit has a stable bug name, a single source match, replacement and cause.
    edits: tuple
    # A single mistaken expectation in the supplied checker, indexed from zero.
    checker: tuple


def fifo():
    queue = deque()
    yield (1, 0, 0, 0), (0, 1, 0)
    for wr, rd, value in [(0, 1, 0), (1, 1, 11), (1, 0, 22), (1, 0, 33),
                          (1, 0, 44), (1, 0, 55), (1, 1, 66), (0, 1, 0),
                          (0, 1, 0), (0, 1, 0), (0, 1, 0), (1, 0, 77)]:
        if rd and queue:
            queue.popleft()
        if wr and len(queue) < 4:
            queue.append(value)
        yield (0, wr, rd, value), (len(queue) == 4, not queue, queue[0] if queue else 0)


FIFO = Design(
    "Four-entry FIFO. Reset empties it. dout shows the oldest byte or zero when empty. "
    "Read removes an existing byte before write appends if space permits. Ignore underflow "
    "and overflow. At full accept a simultaneous read and write. At empty keep that write.",
    (("wr", 1), ("rd", 1), ("din", 8)), (("full", 1), ("empty", 1), ("dout", 8)),
    """  reg [7:0] mem [0:3];
  reg [1:0] head, tail;
  reg [2:0] count;
  assign full = (count == 4);
  assign empty = (count == 0);
  assign dout = empty ? 0 : mem[head];
  wire pop = rd && !empty;
  wire push = wr && (!full || pop);
  always @(posedge clk) begin
    if (rst) begin
      count <= 0;
      head <= 0;
      tail <= 0;
    end else begin
      if (pop) head <= head + 1'b1;
      if (push) begin
        mem[tail] <= din;
        tail <= tail + 1'b1;
      end
      case ({push, pop})
        2'b10: count <= count + 1'b1;
        2'b01: count <= count - 1'b1;
        default: count <= count;
      endcase
    end
  end""", fifo,
    (("exchange", "(!full || pop)", "!full", "Full FIFO drops the concurrent replacement write."),
     ("wrap", "head + 1'b1", "(head == 3) ? 1 : head + 1'b1",
      "The read pointer skips slot zero on wrap."),
     ("empty_read", "rd && !empty", "rd", "An empty read decrements occupancy below zero.")),
    (2, (0, 1, 0), "The checker assumes empty read/write bypasses storage."))


def timer():
    # Use a deadline in enabled ticks, independent of the hardware down-counter.
    ticks = deadline = 0
    yield (1, 0, 0, 0), (0, 0)
    for load, enable, value in [(1, 1, 3), (0, 1, 0), (0, 0, 0), (0, 1, 0),
                                (0, 1, 0), (0, 1, 0), (1, 0, 1), (1, 1, 2),
                                (0, 1, 0), (0, 1, 0), (1, 1, 0), (0, 1, 0)]:
        if load:
            deadline = ticks + value
        elif enable:
            ticks += 1
        expired = not load and enable and ticks == deadline
        yield (0, load, enable, value), (max(0, deadline - ticks), expired)


TIMER = Design(
    "Reset clears remaining and done. Load copies value with priority over enable. Otherwise "
    "each enabled tick decrements remaining down to zero. Pulse done only on the 1 to 0 tick.",
    (("load", 1), ("enable", 1), ("value", 4)), (("remaining", 4), ("done", 1)),
    """  reg [3:0] count;
  reg pulse;
  assign remaining = count;
  assign done = pulse;
  always @(posedge clk) begin
    pulse <= 0;
    if (rst) count <= 0;
    else if (load) count <= value;
    else if (enable && count != 0) begin
      count <= count - 1'b1;
      pulse <= (count == 1);
    end
  end""", timer,
    (("early", "count == 1", "count == 2", "Done fires one enabled tick early."),
     ("pause", "enable && count != 0", "count != 0", "The timer counts through disabled cycles."),
     ("reload", "if (load)", "if (load && !enable)", "Enable suppresses a simultaneous load.")),
    (5, (0, 0), "The checker misses the expiry pulse on the final decrement."))


def arbiter():
    order = deque([1, 2, 4])
    yield (1, 0), (0,)
    for req in (7, 7, 7, 7, 0, 7, 1, 4, 6, 5, 2, 3, 0, 6, 1, 1):
        winner = next((bit for bit in order if bit & req), 0)
        if winner:
            while order[0] != winner:
                order.rotate(-1)
            order.rotate(-1)
        yield (0, req), (winner,)


ARBITER = Design(
    "Three-way round-robin. Reset clears the registered grant and starts priority at bit 0. "
    "On each edge grant the first requesting bit in cyclic ascending order, then start after "
    "the winner next time. Idle grants zero and preserves priority.",
    (("req", 3),), (("grant", 3),),
    """  reg [1:0] first;
  reg [2:0] pick, winner;
  assign grant = winner;
  always @* begin
    case (first)
      0: pick = req[0] ? 1 : req[1] ? 2 : req & 4;
      1: pick = req[1] ? 2 : req[2] ? 4 : req & 1;
      default: pick = req[2] ? 4 : req[0] ? 1 : req & 2;
    endcase
  end
  always @(posedge clk) begin
    if (rst) begin
      first <= 0;
      winner <= 0;
    end else begin
      winner <= pick;
      case (pick)
        1: first <= 1;
        2: first <= 2;
        4: first <= 0;
        default: first <= first;
      endcase
    end
  end""", arbiter,
    (("starvation", "1: first <= 1", "1: first <= 0", "A grant to bit zero leaves it first."),
     ("idle", "default: first <= first", "default: first <= 0", "Idle loses the priority pointer."),
     ("fallback", "req & 1", "req & 2", "The bit-one priority path drops a lone bit-zero request.")),
    (6, (1,), "The checker restarts arbitration at bit zero after an idle cycle."))


def fsm():
    history = ""
    yield (1, 0), (0,)
    for symbol in "1010110100010101":
        history += symbol
        yield (0, int(symbol)), (history.endswith("101"),)


FSM = Design(
    "Serial 101 detector. Reset clears all history and hit. Sample one bit per edge and "
    "register hit high exactly on the last bit of each 101, including overlapping matches.",
    (("din", 1),), (("hit", 1),),
    """  localparam IDLE = 0, ONE = 1, TEN = 2;
  reg [1:0] state;
  reg found;
  assign hit = found;
  always @(posedge clk) begin
    if (rst) begin
      state <= IDLE;
      found <= 0;
    end else begin
      found <= (state == TEN && din);
      case (state)
        IDLE: state <= din ? ONE : IDLE;
        ONE:  state <= din ? ONE : TEN;
        TEN:  state <= din ? ONE : IDLE;
      endcase
    end
  end""", fsm,
    (("overlap", "TEN:  state <= din ? ONE : IDLE", "TEN:  state <= IDLE",
      "A match discards the trailing one needed for overlap."),
     ("prefix", "ONE:  state <= din ? ONE : TEN", "ONE:  state <= din ? IDLE : TEN",
      "Consecutive ones discard the newest prefix."),
     ("polarity", "state == TEN && din", "state == TEN && !din", "The detector recognizes 100.")),
    (5, (0,), "The checker ignores the second hit in an overlapping 10101 sequence."))


def ready_valid():
    pending = deque()
    yield (1, 0, 0, 0), (1, 0, 0)
    for valid, ready, value in [(1, 0, 10), (1, 0, 20), (1, 1, 20), (0, 0, 30),
                                (0, 1, 0), (1, 1, 40), (1, 1, 50), (0, 1, 0)]:
        if pending and ready:
            pending.popleft()
        if valid and not pending:
            pending.append(value)
        yield (0, valid, ready, value), (not pending or ready, bool(pending), pending[0] if pending else 0)


READY_VALID = Design(
    "One-entry registered ready/valid stage. Reset empties it. in_ready is high when empty "
    "or out_ready is high. Accept valid input only when ready. Hold a stalled output stable. "
    "A departing byte can be replaced on the same edge. Drive zero data when invalid.",
    (("in_valid", 1), ("out_ready", 1), ("in_data", 8)),
    (("in_ready", 1), ("out_valid", 1), ("out_data", 8)),
    """  reg occupied;
  reg [7:0] payload;
  assign in_ready = !occupied || out_ready;
  assign out_valid = occupied;
  assign out_data = occupied ? payload : 0;
  always @(posedge clk) begin
    if (rst) occupied <= 0;
    else if (in_ready) begin
      occupied <= in_valid;
      if (in_valid) payload <= in_data;
    end
  end""", ready_valid,
    (("stall", "if (in_ready)", "if (in_ready || in_valid)", "Input overwrites stalled output."),
     ("bubble", "!occupied || out_ready", "!occupied", "Ready blocks same-cycle replacement."),
     ("drain", "occupied <= in_valid", "occupied <= in_valid || occupied",
      "Valid remains asserted after an unpaired dequeue.")),
    (1, (1, 1, 10), "The checker samples in_ready before the edge while checking post-edge outputs."))


def registers():
    low = high = flags = 0
    yield (1, 0, 0, 0, 0), (0, 0)
    for we, data, events, clear in [(3, 0x1234, 3, 0), (1, 0xABCD, 0, 1),
                                    (2, 0x5678, 4, 4), (0, 0xFFFF, 0, 2),
                                    (1, 0, 8, 0xF), (0, 0, 0, 0xF)]:
        if we & 1:
            low = data % 256
        if we & 2:
            high = data // 256
        for bit in (1, 2, 4, 8):
            if events & bit:
                flags |= bit
            elif clear & bit:
                flags &= ~bit
        yield (0, we, data, events, clear), (high * 256 + low, flags)


REGISTERS = Design(
    "Reset clears cfg and status. we[0] updates the low byte of cfg from wdata and we[1] "
    "updates the high byte. Other bytes hold. Each event sets its sticky status bit. Each "
    "one in clear clears its bit unless an event sets that bit on the same edge.",
    (("we", 2), ("wdata", 16), ("events", 4), ("clear", 4)), (("cfg", 16), ("status", 4)),
    """  reg [15:0] data;
  reg [3:0] flags;
  assign cfg = data;
  assign status = flags;
  always @(posedge clk) begin
    if (rst) begin
      data <= 0;
      flags <= 0;
    end else begin
      if (we[0]) data[7:0] <= wdata[7:0];
      if (we[1]) data[15:8] <= wdata[15:8];
      flags <= (flags & ~clear) | events;
    end
  end""", registers,
    (("lane", "if (we[1])", "if (we[0])", "Low-byte enable also controls the upper byte."),
     ("priority", "(flags & ~clear) | events", "(flags | events) & ~clear",
      "Clear overrides a simultaneous event."),
     ("sticky", "(flags & ~clear) | events", "events", "Status forgets events without a clear.")),
    (3, (0x56CD, 2), "The checker expects clear to win over the simultaneous event."))


DESIGNS = {"fifo": FIFO, "timer": TIMER, "arbiter": ARBITER, "fsm": FSM,
           "ready_valid": READY_VALID, "registers": REGISTERS}
