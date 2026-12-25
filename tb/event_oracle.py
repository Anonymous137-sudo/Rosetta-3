"""Independent real-address-mode interrupt expectations."""

from dataclasses import dataclass


FLAGS_WRITABLE = 0x7FD5
FLAGS_FIXED = 0x0002

IF = 0x0200
TF = 0x0100

MASK16 = 0xFFFF
MASK32 = 0xFFFFFFFF


class DeliveryError(Exception):
    pass


@dataclass(frozen=True)
class State:
    cs: int
    ip: int
    sp: int
    flags: int

    ss_base: int = 0
    ss_limit: int = 0xFFFF
    cs_limit: int = 0xFFFF


@dataclass(frozen=True)
class Entry:
    state: State
    hidden_cs_base: int
    saved_ip: int
    frame: tuple
    vector_address: int


def normalize_flags(value):
    return (value & FLAGS_WRITABLE) | FLAGS_FIXED


def vector_address(vector, base=0, limit=0x03FF):
    if not 0 <= vector <= 255:
        raise ValueError("Invalid vector")

    offset = vector * 4

    if offset + 3 > limit:
        raise DeliveryError("IVT limit")

    address = base + offset

    if address < 0 or address + 3 > MASK32:
        raise DeliveryError("IVT physical overflow")

    return address


def stack_address(state, offset):
    offset &= MASK16

    if offset + 1 > state.ss_limit:
        raise DeliveryError("Stack limit")

    address = state.ss_base + offset

    if address < 0 or address + 1 > MASK32:
        raise DeliveryError("Stack physical overflow")

    return address


def return_ip(state, kind, length=0):
    if kind in ("fault", "irq", "nmi"):
        return state.ip & MASK16

    if kind in ("software", "trap"):
        return (state.ip + length) & MASK16

    raise ValueError("Unknown event class")


def enter(
    state,
    vector,
    handler_cs,
    handler_ip,
    kind,
    length=0,
    idtr_base=0,
    idtr_limit=0x03FF,
):
    address = vector_address(
        vector,
        idtr_base,
        idtr_limit,
    )

    if not 0 <= handler_ip <= state.cs_limit:
        raise DeliveryError("Handler target")

    if not 0 <= handler_cs <= MASK16:
        raise DeliveryError("Handler selector")

    saved = return_ip(state, kind, length)

    frame = (
        (
            stack_address(state, state.sp - 2),
            normalize_flags(state.flags),
        ),
        (
            stack_address(state, state.sp - 4),
            state.cs & MASK16,
        ),
        (
            stack_address(state, state.sp - 6),
            saved,
        ),
    )

    next_state = State(
        cs=handler_cs,
        ip=handler_ip,
        sp=(state.sp - 6) & MASK16,
        flags=normalize_flags(state.flags) & ~(IF | TF),
        ss_base=state.ss_base,
        ss_limit=state.ss_limit,
        cs_limit=state.cs_limit,
    )

    return Entry(
        state=next_state,
        hidden_cs_base=handler_cs << 4,
        saved_ip=saved,
        frame=frame,
        vector_address=address,
    )


def iret(state, ip, cs, flags):
    for offset in (0, 2, 4):
        stack_address(state, state.sp + offset)

    if not 0 <= ip <= state.cs_limit:
        raise DeliveryError("Return target")

    if not 0 <= cs <= MASK16:
        raise DeliveryError("Return selector")

    restored = State(
        cs=cs,
        ip=ip,
        sp=(state.sp + 6) & MASK16,
        flags=normalize_flags(flags),
        ss_base=state.ss_base,
        ss_limit=state.ss_limit,
        cs_limit=state.cs_limit,
    )

    return restored, cs << 4


def frame_bytes(frame):
    result = {}

    for address, value in frame:
        result[address] = value & 0xFF
        result[address + 1] = (value >> 8) & 0xFF

    return result


def eligible(
    *,
    reset=False,
    delivery_busy=False,
    terminal=False,
    boundary=True,
    fault=False,
    software=False,
    returning=False,
    nmi=False,
    nmi_blocked=False,
    irq=False,
    irq_consumed=False,
    interrupt_flag=False,
    shadow=False,
):
    if reset:
        return "reset"

    if terminal:
        return "terminal"

    if delivery_busy:
        return "continue"

    if fault:
        return "fault"

    if software:
        return "software"

    if returning:
        return "iret"

    if not boundary:
        return "ordinary"

    if nmi and not nmi_blocked:
        return "nmi"

    if (
        irq
        and not irq_consumed
        and interrupt_flag
        and not shadow
    ):
        return "irq"

    return "ordinary"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def self_test():
    for vector in range(256):
        require(
            vector_address(vector) == vector * 4,
            f"Incorrect vector {vector}",
        )

    require(
        vector_address(255) == 0x03FC,
        "Final vector address",
    )

    try:
        vector_address(255, limit=0x03FE)
    except DeliveryError:
        pass
    else:
        raise RuntimeError("Partial vector accepted")

    original = State(
        cs=0x1000,
        ip=0x0100,
        sp=0x8000,
        flags=0x0303,
        ss_base=0x20000,
    )

    entry = enter(
        original,
        vector=0x21,
        handler_cs=0x1234,
        handler_ip=0x5678,
        kind="software",
        length=2,
    )

    require(
        entry.frame == (
            (0x27FFE, 0x0303),
            (0x27FFC, 0x1000),
            (0x27FFA, 0x0102),
        ),
        "Frame construction",
    )

    require(
        entry.state.flags == 0x0003,
        "IF/TF clearing",
    )

    require(
        entry.hidden_cs_base == 0x12340,
        "Handler CS base",
    )

    restored, base = iret(
        entry.state,
        0x0102,
        0x1000,
        0x0303,
    )

    require(restored.sp == 0x8000, "IRET SP")
    require(restored.ip == 0x0102, "IRET IP")
    require(restored.flags == 0x0303, "IRET FLAGS")
    require(base == 0x10000, "IRET CS base")

    require(
        return_ip(original, "fault", 2) == 0x0100,
        "Fault IP",
    )

    require(
        return_ip(original, "trap", 1) == 0x0101,
        "Trap IP",
    )

    require(
        eligible(
            nmi=True,
            irq=True,
            interrupt_flag=True,
        ) == "nmi",
        "NMI priority",
    )

    require(
        eligible(
            irq=True,
            interrupt_flag=True,
            shadow=True,
        ) == "ordinary",
        "STI shadow",
    )

    require(
        eligible(
            irq=True,
            interrupt_flag=False,
        ) == "ordinary",
        "Masked IRQ",
    )

    require(
        eligible(
            fault=True,
            nmi=True,
            irq=True,
            interrupt_flag=True,
        ) == "fault",
        "Synchronous priority",
    )

    require(
        normalize_flags(0xFFFF) == 0x7FD7,
        "Reserved FLAGS policy",
    )

    require(
        normalize_flags(0) == 0x0002,
        "Fixed FLAGS bit",
    )

    print("R3-015 EVENT ORACLE SELF-TEST PASS")



def audit_bus(rows, journal, rom, initial, snapshot, latency, failed_word=0):
    """Replay accepted byte lanes independently of the simulator's memory model."""
    ram = bytearray(initial)
    pending = None
    words = []
    actions = {}
    for line in journal.splitlines():
        edge, kind, *fields = line.split(",")
        cycle = int(edge) - 1
        require(0 <= cycle < len(rows) and cycle not in actions, f"Extra bus edge {edge}")
        actions[cycle] = kind, [int(x) for x in fields]
    accepted = completed = writes = cancelled = faults = ordinal = 0
    for cycle, row in enumerate(rows):
        kind, args = actions.get(cycle, ("-", []))
        require(bool(row["reset"]) == (kind in ("R", "X")), f"Reset mismatch {cycle}")
        if kind == "R":
            require(pending is None, "Lost cancellation")
        elif kind == "A":
            require(pending is None and len(args) == 4, "Duplicate request")
            pending = cycle, args
            accepted += 1
        elif kind in ("X", "C"):
            require(pending and pending[1] == args[:4], f"Orphan completion {cycle}")
            start, (address, write, be, data) = pending
            pending = None
            if kind == "X":
                cancelled += 1
            else:
                require(cycle - start == latency, f"Response latency {cycle}")
                fault, value = args[4:]
                require(be in (1, 3) and write in (0, 1), "Invalid transfer")
                size = 2 if be == 3 else 1
                if size == 2:
                    ordinal += 1
                    words.append((start, cycle, write, address, data if write else value))
                require(fault == (size == 2 and ordinal == failed_word), "Unexpected fault")
                if address >= 0xfffffff0:
                    require(not write and address + size <= 1 << 32, "Invalid ROM access")
                    source = rom[address - 0xfffffff0:address - 0xfffffff0 + size]
                else:
                    require(address + size <= len(ram), "Unmapped access")
                    source = ram[address:address + size]
                if fault:
                    faults += 1
                elif write:
                    ram[address:address + size] = data.to_bytes(size, "little")
                    writes += 1
                else:
                    require(value == int.from_bytes(source, "little"), f"Read mismatch {cycle}")
                completed += 1
        else:
            require(kind == "-", "Unknown bus action")
        expected = accepted, completed, writes, faults, cancelled, int(pending is not None)
        actual = tuple(row[k] for k in ("accepted", "completed", "writes", "faults", "cancelled", "pending"))
        require(actual == expected, f"Accounting at {cycle}: {actual} != {expected}")
    require(pending is None and snapshot == ram, "Pending transfer or RAM mismatch")
    return words


def audit_frames(rows, words, vectors, expected, stop_entry=False):
    """Check the pushed values and return frames against architectural boundaries."""
    stack, records, timings = [], [], []
    transfers = iter(words)
    count = 0
    for cycle, row in enumerate(rows):
        if not (row["entry_complete"] or row["iret_complete"]):
            continue
        before = rows[cycle - 1]
        if row["entry_complete"]:
            require(count < len(expected), "Extra entry")
            vec, kind, origin, length = expected[count]
            count += 1
            code = {"fault": 1, "trap": 2, "software": 3, "nmi": 4, "irq": 5}[kind]
            require((row["selected_vector"], row["event_kind"], row["origin_ip"]) ==
                    (vec, code, origin), f"Wrong entry at {cycle}")
            require(before["eip"] == origin, "Incorrect origin IP")
            prior = State(before["cs"], origin, before["rsp"] & MASK16, before["flags"])
            event = enter(prior, vec, 0x1000, vectors[vec], kind, length)
            require(row["saved_ip"] == event.saved_ip, "Saved IP mismatch")
            require(row["commit"] == (kind in ("software", "trap")), "Wrong retirement")
            require(not row["halted"], "Handler remained halted")
            for want in [(0, event.vector_address, vectors[vec]),
                         (0, event.vector_address + 2, 0x1000),
                         *((1, a, d) for a, d in event.frame)]:
                got = next(transfers, None)
                require(got and got[2:] == want, f"Frame/IVT mismatch {got} vs {want}")
            state, base = event.state, event.hidden_cs_base
            stack.append(event)
            start = cycle - 1
            while start > 0 and rows[start]["delivery_state"] != 1:
                start -= 1
            require(rows[start]["delivery_state"] == 1, "Missing accepted event")
            timings.append(dict(vector=vec, accepted=start, entered=cycle, cycles=cycle-start))
        else:
            require(stack and row["commit"], "Unpaired IRET")
            event = stack.pop()
            frame = list(reversed(event.frame))
            for a, d in frame:
                got = next(transfers, None)
                require(got and got[2:] == (0, a, d), "IRET read mismatch")
            state, base = iret(event.state, *(v for _, v in frame))
        got = tuple(row[k] for k in ("cs", "cs_base", "eip", "rsp", "flags"))
        require(got == (state.cs, base, state.ip, state.sp, state.flags),
                f"Transition {cycle}: {got} vs {state}")
        records.append((cycle, got))
    require(count == len(expected) and len(stack) == int(stop_entry), "Event count mismatch")
    require(next(transfers, None) is None, "Unexpected word transfer")
    return dict(transitions=records, delivery=timings)


if __name__ == "__main__":
    self_test()
