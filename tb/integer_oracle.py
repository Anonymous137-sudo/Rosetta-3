"""R3-014 independent integer validation oracle."""

import random
from pathlib import Path


MASK = 0xFFFF

CF = 0
PF = 2
AF = 4
ZF = 6
SF = 7
OF = 11

ADD = 0
OR = 1
ADC = 2
SBB = 3
AND = 4
SUB = 5
XOR = 6
CMP = 7

TEST = 8
INC = 9
DEC = 10
NOT = 11
NEG = 12

MUL = 13
IMUL = 14
DIV = 15
IDIV = 16

ROL = 20
ROR = 21
RCL = 22
RCR = 23
SHL = 24
SHR = 25
SAR = 27

NONE = 31

SEED = 0x5233014

BINARY = (
    ADD, OR, ADC, SBB,
    AND, SUB, XOR, CMP, TEST,
)

UNARY = (
    INC, DEC, NOT, NEG,
)

SHIFTS = (
    ROL, ROR, RCL, RCR,
    SHL, SHR, SAR,
)

PAIRS = (
    MUL, IMUL, DIV, IDIV,
)

EDGE_VALUES = (
    0x0000,
    0x0001,
    0x0002,
    0x000F,
    0x0010,
    0x007F,
    0x0080,
    0x00FF,
    0x0100,
    0x7FFE,
    0x7FFF,
    0x8000,
    0x8001,
    0xFFFE,
    0xFFFF,
)

SHIFT_COUNTS = (
    0, 1, 2, 7, 8,
    15, 16, 17, 18,
    30, 31, 32, 33,
    63, 127, 255,
)


def signed(value, width):
    limit = 1 << (width - 1)
    modulus = 1 << width

    value &= modulus - 1

    if value >= limit:
        return value - modulus

    return value


def put(flags, bit, state):
    if state:
        return flags | (1 << bit)

    return flags & ~(1 << bit)


def szp(flags, value):
    value &= MASK

    flags = put(flags, SF, value >= 0x8000)
    flags = put(flags, ZF, value == 0)

    parity = bin(value & 0xFF).count("1") % 2 == 0

    return put(flags, PF, parity)


def arithmetic(op, a, b, flags):
    carry = flags & 1

    preserve_cf = op in (INC, DEC)

    if op == INC:
        b = 1

    if op == DEC:
        b = 1

    if op == NEG:
        a, b = 0, a

    carry_in = carry if op in (ADC, SBB) else 0

    subtract = op in (
        SUB, SBB, CMP, DEC, NEG,
    )

    if subtract:
        mathematical = a - b - carry_in

        signed_math = (
            signed(a, 16)
            - signed(b, 16)
            - carry_in
        )

        carry_out = mathematical < 0

        auxiliary = (
            (a % 16) <
            (b % 16) + carry_in
        )

    else:
        mathematical = a + b + carry_in

        signed_math = (
            signed(a, 16)
            + signed(b, 16)
            + carry_in
        )

        carry_out = mathematical > MASK

        auxiliary = (
            (a % 16) +
            (b % 16) +
            carry_in
        ) >= 16

    result = mathematical & MASK

    overflow = not (
        -32768 <= signed_math <= 32767
    )

    updated = szp(flags, result)

    updated = put(updated, AF, auxiliary)
    updated = put(updated, OF, overflow)

    if not preserve_cf:
        updated = put(updated, CF, carry_out)

    return result, updated


def rotate_shift(op, value, raw_count, flags):
    count = raw_count % 32

    if count == 0:
        return value, flags

    old_value = value
    carry = flags & 1

    # Repeated single-bit operations provide a
    # reference independent of the RTL barrel shifts.

    for _ in range(count):

        if op == ROL:
            carry = (value >> 15) & 1
            value = ((value * 2) & MASK) | carry

        elif op == ROR:
            carry = value & 1
            value = (value // 2) | (carry << 15)

        elif op == RCL:
            next_carry = (value >> 15) & 1

            value = (
                ((value * 2) & MASK)
                | carry
            )

            carry = next_carry

        elif op == RCR:
            next_carry = value & 1

            value = (
                (value // 2)
                | (carry << 15)
            )

            carry = next_carry

        elif op == SHL:
            carry = (value >> 15) & 1
            value = (value * 2) & MASK

        elif op == SHR:
            carry = value & 1
            value //= 2

        elif op == SAR:
            carry = value & 1

            value = (
                signed(value, 16) // 2
            ) & MASK

        else:
            raise ValueError(op)

    updated = flags

    if op in (SHL, SHR, SAR):
        updated = szp(updated, value)

    # Deterministic undefined-CF policy.

    if not (
        op in (SHL, SHR)
        and count >= 16
    ):
        updated = put(updated, CF, carry)

    if count == 1:

        if op in (ROL, RCL, SHL):
            overflow = (
                ((value >> 15) & 1) ^ carry
            )

        elif op in (ROR, RCR):
            overflow = (
                ((value >> 15) & 1)
                ^ ((value >> 14) & 1)
            )

        elif op == SHR:
            overflow = old_value >= 0x8000

        else:
            overflow = False

        updated = put(updated, OF, overflow)

    return value, updated


def evaluate(
    op,
    lhs,
    rhs,
    ax,
    dx,
    flags,
    count,
    enable=True,
):
    lhs &= MASK
    rhs &= MASK
    ax &= MASK
    dx &= MASK
    flags &= MASK

    result = lhs
    high = dx
    updated = flags
    error = False

    if not enable:
        return result, high, updated, error

    if op in (
        ADD, ADC, SUB, SBB,
        CMP, INC, DEC, NEG,
    ):
        result, updated = arithmetic(
            op, lhs, rhs, flags
        )

    elif op in (AND, OR, XOR, TEST):

        if op == OR:
            result = lhs | rhs

        elif op == XOR:
            result = lhs ^ rhs

        else:
            result = lhs & rhs

        updated = szp(flags, result)
        updated = put(updated, CF, False)
        updated = put(updated, OF, False)

    elif op == NOT:
        result = MASK - lhs

    elif op in (MUL, IMUL):

        if op == MUL:
            product = ax * lhs
            overflow = product > MASK

        else:
            product = (
                signed(ax, 16)
                * signed(lhs, 16)
            )

            overflow = not (
                -32768 <= product <= 32767
            )

        result = product & MASK
        high = (product >> 16) & MASK

        updated = put(flags, CF, overflow)
        updated = put(updated, OF, overflow)

    elif op in (DIV, IDIV):

        result = ax
        high = dx

        dividend = (dx << 16) | ax

        if op == IDIV:
            dividend = signed(dividend, 32)
            divisor = signed(lhs, 16)
        else:
            divisor = lhs

        if divisor == 0:
            error = True

        else:
            magnitude = (
                abs(dividend) // abs(divisor)
            )

            if (dividend < 0) != (divisor < 0):
                quotient = -magnitude
            else:
                quotient = magnitude

            remainder = (
                dividend - quotient * divisor
            )

            if op == DIV:
                valid = 0 <= quotient <= MASK
            else:
                valid = (
                    -32768 <= quotient <= 32767
                )

            if not valid:
                error = True

            else:
                result = quotient & MASK
                high = remainder & MASK

    elif op in SHIFTS:
        result, updated = rotate_shift(
            op, lhs, count, flags
        )

    elif op != NONE:
        raise ValueError(op)

    return (
        result & MASK,
        high & MASK,
        updated & MASK,
        error,
    )


def self_check():
    cases = [

        # op, lhs, rhs, ax, dx, flags, count,
        # expected result, high, flags, error

        (
            ADD, 0x7FFF, 1, 0, 0, 2, 0,
            0x8000, 0, 0x0896, False,
        ),

        (
            ADC, 0xFFFF, 0, 0, 0, 3, 0,
            0, 0, 0x0057, False,
        ),

        (
            SBB, 0, 0, 0, 0, 3, 0,
            0xFFFF, 0, 0x0097, False,
        ),

        (
            INC, 0xFFFF, 0, 0, 0, 3, 0,
            0, 0, 0x0057, False,
        ),

        (
            NEG, 0x8000, 0, 0, 0, 2, 0,
            0x8000, 0, 0x0887, False,
        ),

        (
            NOT, 0xAAAA, 0, 0, 0, 0x0ED7, 0,
            0x5555, 0, 0x0ED7, False,
        ),

        (
            MUL, 0xFFFF, 0, 2, 0, 2, 0,
            0xFFFE, 1, 0x0803, False,
        ),

        (
            IMUL, 3, 0, 0xFFFE, 0, 2, 0,
            0xFFFA, 0xFFFF, 2, False,
        ),

        (
            DIV, 3, 0, 7, 0, 2, 0,
            2, 1, 2, False,
        ),

        (
            IDIV, 3, 0, 0xFFF9, 0xFFFF, 2, 0,
            0xFFFE, 0xFFFF, 2, False,
        ),

        (
            IDIV, 0xFFFF, 0, 0, 0x8000, 2, 0,
            0, 0x8000, 2, True,
        ),

        (
            DIV, 0, 0, 0x1234, 0x5678, 2, 0,
            0x1234, 0x5678, 2, True,
        ),

        (
            ROL, 0x8001, 0, 0, 0, 2, 16,
            0x8001, 0, 3, False,
        ),

        (
            RCL, 0x8000, 0, 0, 0, 3, 1,
            1, 0, 0x0803, False,
        ),

        (
            SAR, 0x8000, 0, 0, 0, 2, 1,
            0xC000, 0, 0x0086, False,
        ),
    ]

    for case in cases:

        actual = evaluate(*case[:7])
        expected = case[7:]

        if actual != expected:
            raise RuntimeError(
                f"Oracle self-check failed\n"
                f"Inputs: {case[:7]}\n"
                f"Expected: {expected}\n"
                f"Actual: {actual}"
            )

    return len(cases)


def generate(path):
    path = Path(path)

    rng = random.Random(SEED)

    totals = {
        "seed": SEED,
        "self_checks": self_check(),
        "vectors": 0,
        "unary": 0,
        "binary": 0,
        "shift": 0,
        "multiply_divide": 0,
        "disabled": 0,
        "divide_errors": 0,
    }

    with path.open("w") as stream:

        def emit(
            category,
            op,
            lhs,
            rhs=0,
            ax=0,
            dx=0,
            flags=2,
            count=0,
            enable=True,
        ):
            expected = evaluate(
                op, lhs, rhs, ax, dx,
                flags, count, enable,
            )

            fields = (
                int(enable),
                op,
                lhs,
                rhs,
                ax,
                dx,
                flags,
                count,
                expected[0],
                expected[1],
                expected[2],
                int(expected[3]),
            )

            stream.write(
                " ".join(
                    f"{value:x}"
                    for value in fields
                ) + "\n"
            )

            totals["vectors"] += 1
            totals[category] += 1

            if expected[3]:
                totals["divide_errors"] += 1

        # Exhaustive 16-bit unary coverage under two
        # different initial architectural FLAGS patterns.

        for op in UNARY:
            for flags in (0x0002, 0x0ED7):
                for value in range(65536):
                    emit(
                        "unary",
                        op,
                        value,
                        flags=flags,
                    )

        # Directed boundary combinations.

        for op in BINARY:
            for a in EDGE_VALUES:
                for b in EDGE_VALUES:
                    for flags in (0x0002, 0x0ED7):
                        emit(
                            "binary",
                            op,
                            a,
                            b,
                            flags=flags,
                        )

        # Deterministic randomized arithmetic.

        for op in BINARY:
            for _ in range(8192):
                emit(
                    "binary",
                    op,
                    rng.getrandbits(16),
                    rng.getrandbits(16),
                    flags=rng.getrandbits(16),
                )

        # All possible 8-bit count values on selected
        # operands with both incoming carry values.

        for op in SHIFTS:
            for value in EDGE_VALUES:
                for flags in (0x0002, 0x0ED7):
                    for count in range(256):
                        emit(
                            "shift",
                            op,
                            value,
                            flags=flags,
                            count=count,
                        )

        for op in SHIFTS:
            for _ in range(4096):
                emit(
                    "shift",
                    op,
                    rng.getrandbits(16),
                    flags=rng.getrandbits(16),
                    count=rng.getrandbits(8),
                )

        # Directed multiplication and division.

        for op in PAIRS:

            for value in EDGE_VALUES:
                for ax in EDGE_VALUES:
                    for dx in EDGE_VALUES:
                        emit(
                            "multiply_divide",
                            op,
                            value,
                            ax=ax,
                            dx=dx,
                            flags=0x0ED7,
                        )

            for _ in range(16384):
                emit(
                    "multiply_divide",
                    op,
                    rng.getrandbits(16),
                    ax=rng.getrandbits(16),
                    dx=rng.getrandbits(16),
                    flags=rng.getrandbits(16),
                )

        # Explicit disabled-operation checks.

        for op in (
            *BINARY,
            *UNARY,
            *SHIFTS,
            *PAIRS,
            NONE,
        ):
            for _ in range(128):
                emit(
                    "disabled",
                    op,
                    rng.getrandbits(16),
                    rng.getrandbits(16),
                    ax=rng.getrandbits(16),
                    dx=rng.getrandbits(16),
                    flags=rng.getrandbits(16),
                    count=rng.getrandbits(8),
                    enable=False,
                )

    return totals