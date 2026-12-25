"""Run processor regressions from an isolated source snapshot."""
import argparse
import hashlib
import csv
import json
import os
import platform
import shutil
from statistics import median
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tb"))


ROM = {
    "reset_rom": "b83412f4909090909090909090909090",
    "unsupported_rom": "90909090909090909090909090909090",
    "gpr_validation": "b800a1b901a1ba02a1bb03a1f4909090bc04a1bd05a1be06a1bf07a1f4909090",
    "arithmetic_rom": "b8ff7f0501000500802d0100f4909090",
    "logical_rom": "0d018025ff00350200a90080f4909090",
}
EVENT_IMAGES = {
    "software": "bc0080b83412cd21bbefbef490909090",
    "service": "40cf",
    "divide": "bc0080b80c00b90000f7f1f490909090",
    "divide_handler": "b9030031d2cf",
    "wakeup": "bc0080fafbf4bbfecaf4909090909090",
    "counter": "41cf",
    "nested": "bc0080cd30bacdabf490909090909090",
    "outer": "40cd3143cf",
    "inner": "41cf",
}

def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def run(out, name, *args, env=None):
    start = time.perf_counter()
    result = subprocess.run(args, cwd=out, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    seconds = time.perf_counter() - start
    (out / f"{name}.log").write_text(result.stdout)
    if result.returncode or "%Error" in result.stdout or "%Warning" in result.stdout:
        print(result.stdout[-5000:])
        raise RuntimeError(f"Review {name}.log")
    return result.stdout.strip(), seconds


def specialize(out, tools, model, header):
    """Link guarded clock-phase entry points to the unmodified Arc evaluator.

    Copying into a private allocation lets LLVM scalar replacement propagate
    control bits through the large sequential network. No opcode is decoded
    here. A specialization can only re-store values it tested for equality.
    """
    fields = {(p["type"], p["name"]): p for p in model["states"]}
    outputs = [p for p in model["states"] if p["type"] == "output"]
    size = model["numStateBytes"]
    boundary = min(p["offset"] for p in outputs)
    require(all(p["type"] == "output" or p["offset"] + (p["numBits"]+7)//8 <= boundary
                for p in model["states"]), "Arc requires disjoint output storage")
    # Keep each narrow register's LLVM type across load and store. Mixing
    # i8 copies with i1/i4/i5 accesses prevents promotion to SSA. Gaps
    # include Arc's private clock history and must round-trip unchanged.
    # The single-byte private latch feeding the edge detector is optional.
    # Specialize only on an actual zero byte in a private gap. A different
    # lowering simply uses the unmodified history read.
    import re
    source = (out/"model.ll").read_text()
    edge = re.search(
        r"(%\d+) = getelementptr i8, ptr %0, i32 (\d+)\s+"
        r"%\d+ = load i1, ptr \1, align 1\s+store i1 %\d+, ptr \1, align 1\s+"
        r"%\d+ = xor i1 ", source.partition("define void @x86_bus16_eval(")[2])
    history = int(edge[2]) if edge else None
    incoming, outgoing = [], []
    gaps = set()
    cursor = 0
    def transfer(offset, bits, kind):
        if kind == "private":
            gaps.update(range(offset, offset+bits//8))
        dst, src = f"%state{offset}", f"%tmp{offset}"
        incoming.extend([
            f" {dst} = getelementptr i8, ptr %arg, i64 {offset}",
            f" {src} = getelementptr i8, ptr %local, i64 {offset}"])
        if kind != "output":
            incoming.extend([f" %in{offset} = load i{bits}, ptr {dst}, align 1",
                             f" store i{bits} %in{offset}, ptr {src}, align 1"])
        if kind != "output":
            outgoing.extend([f" %out{offset} = load i{bits}, ptr {src}, align 1",
                             f" store i{bits} %out{offset}, ptr {dst}, align 1"])

    for p in sorted(model["states"], key=lambda item: item["offset"]):
        a, bits = p["offset"], p["numBits"]
        require(cursor <= a and bits > 0 and p["type"] in ("register","input","output"),
                f"Unsupported Arc storage {p}")
        if cursor < a:
            transfer(cursor, 8*(a-cursor), "private")
        transfer(a, bits, p["type"])
        cursor = a + (bits+7)//8
    require(cursor <= size, "Arc state outside allocation")
    if cursor < size:
        transfer(cursor, 8*(size-cursor), "private")

    if history not in gaps:
        history = None

    layout, = (line for line in (out/"model.ll").read_text().splitlines()
               if line.startswith("target datalayout"))
    ir = [layout, "declare void @x86_bus16_eval(ptr)"]
    def field(key):
        return fields["input" if key in ("clk","reset","mem_rsp_valid") else "register", key]

    def variant(name, level, constants):
        ir.append(f"define void @r3_{name}(ptr %arg) noinline {{")
        s = "%local" if level else "%arg"
        if level:
            ir.append(f" %local = alloca [{size} x i8], align 16")
            ir.extend(incoming)
            if history is not None:
                ir.extend([f" %prev = getelementptr i8, ptr %local, i64 {history}",
                           " store i8 0, ptr %prev, align 1"])
        for i, (key, value) in enumerate(dict(clk=level, **constants).items()):
            p = field(key)
            bits = p["numBits"]
            require(0 <= value < (1 << bits), f"Invalid phase key {key}")
            ir.extend([f" %p{i} = getelementptr i8, ptr {s}, i64 {p['offset']}",
                       f" store i{bits} {value}, ptr %p{i}, align 1"])
        ir.append(f" call void @x86_bus16_eval(ptr {s}) alwaysinline")
        if level:
            ir.extend(outgoing)
        ir.extend([" ret void", "}"])
        header.append(f'extern "C" void r3_{name}(std::uint8_t*);')

    idle = {"reset": 0, "events/state": 0, "system_unit/phase": 0}
    empty = {"byte_count": 0, "instruction_bytes": 0}
    high = [
        ("wait", {**idle, "outstanding": 1, "mem_rsp_valid": 0}),
        ("fetch", {**idle, **empty}),
        ("first_reply", {**idle, "byte_count": 1, "outstanding": 1}),
        ("first_issue", {**idle, "byte_count": 1, "outstanding": 0}),
        ("reply", {**idle, "outstanding": 1, "mem_rsp_valid": 1}),
        ("issue", {**idle, "outstanding": 0}),
    ]
    low = [("settle_empty", {**empty, "system_unit/phase": 0}),
           ("settle_first", {**idle, "byte_count": 1}),
           ("settle_idle", idle),
           ("settle", {})]

    def guard(constants):
        checks = []
        for key, value in constants.items():
            p = field(key)
            for byte in range((p["numBits"]+7)//8):
                checks.append(f"s[{p['offset']+byte}] == {(value >> (8*byte)) & 255}")
        return " && ".join(checks)

    for level, variants in ((1, high), (0, low)):
        body = []
        if level:
            clk = field("clk")["offset"]
            if history is not None:
                body.append(f"    if (s[{history}]) {{ s[{clk}] = 1; return evaluate(s); }}")
            variant("reset", 1, {"reset":1})
            body.append(f'    if (s[{field("reset")["offset"]}] == 1) return r3_reset(s);')

        # Firmware-independent state dispatch. All constants passed to LLVM
        # are checked here, including both FSMs on event and system edges.
        groups = [("system_unit/phase", "system" if level else "publish",
                   {"reset":0, "events/state":0} if level else {}, 13)]
        if level:
            groups.append(("events/state", "event", {**empty, "reset":0, "system_unit/phase":0}, 12))
        for key, prefix, common, count in groups:
            index = field(key)["offset"]
            extra = " && " + guard(common) if common else ""
            body.append(f"    if (s[{index}]{extra}) {{")
            body.append(f"        switch (s[{index}]) {{")
            for code in range(1, count+1):
                variant(f"{prefix}_{code}", level, {**common, key:code})
                body.append(f"        case {code}: return r3_{prefix}_{code}(s);")
            body.extend(["        }", "    }"])
        for name, conditions in variants:
            variant(name, level, conditions)
            condition = f"if ({guard(conditions)}) " if conditions else ""
            body.append(f"    {condition}return r3_{name}(s);")
        if level:
            require(field("clk")["numBits"] == 1, "Unexpected clock width")
            body.extend([f"    s[{field('clk')['offset']}] = 1;", "    return evaluate(s);"])
        fn = "rising" if level else "falling"
        header.extend([f"inline void {fn}(std::uint8_t* s) {{", *body, "}"])
    (out/"phases.ll").write_text("\n".join(ir)+"\n")
    run(out, "link_ir", tools/"llvm-link", "model.ll", "phases.ll", "-o", "linked.bc")


def emit(model, directory, prefix, cpu):
    """Called by CMake. Produce the native object and its matching typed port map."""
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    tools = Path(prefix) / "bin"
    top = "x86_integer16" if model == "integer" else "x86_bus16"
    rtl = ROOT / "rtl"
    names = (rtl / "files.f").read_text().split()
    require(len(set(names)) == len(names) and set(names) == {f.name for f in rtl.glob("*.sv")},
            "Check rtl/files.f")
    params = []
    if model == "integer":
        names = ["x86_integer16_pkg.sv", "x86_integer16.sv"]
    elif model == "matrix":
        bank = ("D1777777000000405166666600000020B0555555000001005044444400001111"
                "B03333330000FFF0D022222200005678C011111100001357A00000000000A55A")
        params = ["-G", "GPR_RESET_BANK=512'h"+bank, "-G", "FLAGS_RESET_VALUE=3799",
                  "-G", "DS_RESET_SELECTOR=4096", "-G", "SS_RESET_SELECTOR=12288",
                  "-G", "SS_RESET_LIMIT=65534"]
    elif model not in ("core", "reference"):
        raise ValueError(model)
    target, _ = run(out, "target", tools/"llvm-config", "--host-target")
    require(target.startswith(("arm64-apple-", "aarch64-apple-")), target)
    run(out, "lower", tools/"circt-verilog", "--ir-hw", "--top="+top, *params,
        *(rtl/name for name in names), "-o", "model.mlir")
    run(out, "arc", tools/"arcilator", "model.mlir", "--emit-llvm", "--state-file=state.json",
        "--dedup", "--inline", "--detect-enables", "--detect-resets", "--lookup-tables",
        *(["--observe-registers"] if model == "core" else []), "-o", "model.ll")
    model_info, = json.loads((out/"state.json").read_text())
    require(model_info["name"] == top and not model_info["initialFnSym"] and
            not model_info["finalFnSym"], "Unsupported model lifecycle")
    size = model_info["numStateBytes"]
    header = ["#pragma once", 'extern "C" {',
              f"extern const ArcRuntimeModelInfo arcRuntimeModel_{top};",
              f"void {top}_eval(std::uint8_t*);", "}", "namespace port {",
              f"inline const auto& model = arcRuntimeModel_{top};",
              f"inline constexpr auto evaluate = &{top}_eval;",
              f"inline constexpr std::size_t bytes = {size};"]
    used = set()
    for field in model_info["states"]:
        if field["type"] == "register" and model == "core":
            continue
        name, width, where = field["name"], field["numBits"], field["offset"]
        require(name.isidentifier() and 0 < width <= 64 and field["type"] in ("input","output"),
                f"Unknown port {field}")
        bits = next(n for n in (8, 16, 32, 64) if n >= width)
        span = range(where, where+bits//8)
        require(where >= 0 and span.stop <= size and used.isdisjoint(span), f"Invalid offset {field}")
        used.update(span)
        direction = "true" if field["type"] == "input" else "false"
        header.append(f"inline constexpr r3::Port<std::uint{bits}_t,{width},{direction}> {name}{{{where}}};")
    opt_args = ["model.ll"]
    if model == "core":
        specialize(out, tools, model_info, header)
        opt_args = ["-inline-threshold=3000", "linked.bc"]
    run(out, "opt", tools/"opt", "-passes=default<O3>", "-verify-each", "-mcpu="+cpu,
        "-mtriple="+target, *opt_args, "-o", "optimized.bc")
    if model == "core":
        # Inlining leaves narrow allocas. Promote these after O3, then
        # remove round trips through registers with unchanged values.
        run(out, "promote", tools/"opt", "-verify-each", "-mcpu="+cpu,
            "-mtriple="+target, "-memdep-block-scan-limit=10000",
            "-gvn-scan-users-limit=10000", "-dse-memoryssa-scanlimit=2000",
            "-dse-memoryssa-walklimit=2000", "-earlycse-mssa-optimization-cap=8000",
            "-passes=function(mem2reg,sroa,early-cse<memssa>,dse,gvn,memcpyopt,"
            "sroa,early-cse<memssa>,dse,simplifycfg)", "optimized.bc", "-o", "promoted.bc")
    run(out, "codegen", tools/"llc", "-O3", "-mcpu="+cpu, "-mtriple="+target,
        "-relocation-model=pic", "-filetype=obj", ("promoted.bc" if model=="core" else "optimized.bc"), "-o", "model.o")
    (out/"ports.hpp").write_text("\n".join(header+["}", ""]))


def build_drivers(out, source=ROOT):
    for folder in ("rtl", "sim"):
        shutil.copytree(source / folder, out / folder,
                        ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
    build = out / "native"
    prefix = os.environ.get("SYSTEMC_PREFIX", Path.home() / ".local/rosetta3-systemc")
    compiler, _ = run(out, "compiler", "xcrun", "--sdk", "macosx", "--find", "clang++")
    sdk, _ = run(out, "sdk", "xcrun", "--sdk", "macosx", "--show-sdk-path")
    arc = (Path(os.environ["CIRCT_PREFIX"]) / "bin/arcilator" if os.getenv("CIRCT_PREFIX")
           else Path(shutil.which("arcilator") or "missing"))
    require(arc.is_file(), "Set CIRCT_PREFIX to the installed CIRCT root")
    arc = arc.resolve()
    version, _ = run(out, "arcilator", arc, "--version")
    print(version, flush=True)
    run(out, "configure", "cmake", "-S", out / "sim", "-B", build,
        "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON", "-DCMAKE_OSX_ARCHITECTURES=arm64",
        f"-DCMAKE_OSX_SYSROOT={sdk}", f"-DARC_TOOL={arc}", f"-DPython3_EXECUTABLE={sys.executable}",
        f"-DCMAKE_CXX_COMPILER={compiler}", f"-DCMAKE_PREFIX_PATH={prefix}")
    _, seconds = run(out, "compile", "cmake", "--build", build, "--parallel", "6")
    for driver in (*DRIVERS, "integer", "matrix"):
        arch, _ = run(out, driver + ".arch", "/usr/bin/lipo", "-archs", build / driver)
        libs, _ = run(out, driver + ".libs", "/usr/bin/otool", "-L", build / driver)
        require(arch == "arm64" and "libCIRCTArcRuntime" in libs, f"Invalid Arc binary {driver}")
    return dict(toolchain=version, build_seconds=seconds, target="apple-m4",
                backend="Arcilator", status="PENDING")


def validate(out, suite, recovery=False):
    import integer_oracle
    import modrm_oracle
    import event_oracle
    require((platform.system(), platform.machine()) == ("Darwin", "arm64"),
            "Native macOS ARM64 required")
    if recovery:
        prior = prepare_recovery(out)
    report = build_drivers(out)
    if recovery:
        require(prior["toolchain"]==report["toolchain"], "Different compiler versions")
        report["recovery"] = prior
    print("ARC NATIVE BUILD PASS", flush=True)
    report["suite"] = suite
    if suite != "native":
        report["integer"] = integer_oracle.generate(out / "integer.vec")
        report["matrix"] = modrm_oracle.generate(out / "modrm.vec")
        for driver, filename, count in (("integer","integer",766734), ("matrix","modrm",1840)):
            log, _ = run(out, driver, out/"native"/driver, out/(filename+".vec"))
            require(f"ARC VECTORS PASS {count}" in log, f"Missing {driver} result")
            print(driver, log, flush=True)
    if suite == "native":
        native(out)
    elif suite != "unit":
        event_oracle.self_test()
        (out / "firmware").mkdir()
        for name, expected in {**ROM, **EVENT_IMAGES}.items():
            folder = "rom" if name in ROM else "interrupts"
            source = shutil.copy2(ROOT / "firmware" / folder / (name + ".asm"), out / "firmware")
            image = out / (name + ".bin")
            run(out, name, "nasm", "-f", "bin", source, "-o", image)
            require(image.read_bytes().hex() == expected, f"Firmware mismatch {name}")
        complete_events(out, report)
        if suite=="system":
            system_campaign(out,report)
    if recovery:
        finish_recovery(out,report)
    report["status"] = "PASS"
    (out/"validation.json").write_text(json.dumps(report, indent=2)+"\n")

def native(out):
    """Smoke-test tuned drivers and the untuned Arc reference."""
    build = out / "native"
    image = out / "reset.bin"
    run(out, "assemble", "nasm", "-f", "bin", ROOT / "firmware/rom/reset_rom.asm", "-o", image)
    require(image.read_bytes().hex() == ROM["reset_rom"], "Reset ROM mismatch")
    reference = None
    for driver in DRIVERS:
        exe = build / driver
        trace = out / (driver + ".csv")
        run(out, driver, exe, "trace", image, trace, "1", "1", "1048576")
        with trace.open() as stream:
            rows = list(csv.DictReader(stream))
        require(rows and rows[-1]["halted"] == "1" and
                sum(int(r["commit"]) for r in rows) == 2 and
                all(r["divide_error"] == "0" for r in rows), f"Invalid reset trace for {driver}")
        require(rows[0]["fetch"] == "fffffff0" and rows[-1]["rax"] == "1234" and
                rows[-1]["eip"] == "fff4", f"Unexpected reset execution for {driver}")
        for suffix in (".bus", ".ram"):
            data = (out / (driver + ".csv" + suffix)).read_bytes()
            require(data and data == (out / ("precision.csv" + suffix)).read_bytes(),
                    f"{driver} mismatch in {suffix}")
        if reference is None:
            reference = rows
        require(reference == rows, f"Trace mismatch for {driver}")
        print(driver, len(rows), "settled samples")




GOLDEN = {}
DRIVERS = ("precision", "standalone", "reference", "hybrid")
VECTORS = {0: 0x200, 2: 0x300, 3: 0x100, 4: 0x100, 6: 0x100,
           0x20: 0x300, 0x21: 0x100, 0x30: 0x400, 0x31: 0x500}
EXCEPTIONS = {
    "breakpoint": "cc", "overflow_clear": "ce",
    "overflow_set": "b8ff7f050100ce", "invalid": "0f0b",
    "unsigned_overflow": "ba0100b90100f7f1",
    "signed_overflow": "baffffb80080b9fffff7f9",
    "masked": "faf4bbfeca", "transfer": "b83412a30103a10103",
}


def fixtures(out):
    asm = shutil.copy2(ROOT / "firmware/interrupts/exceptions.asm", out / "firmware")
    for name, body in EXCEPTIONS.items():
        image = out / (name + ".bin")
        run(out, "assemble_" + name, "nasm", "-f", "bin", "-D" + name, asm, "-o", image)
        require(image.read_bytes() == bytes.fromhex("bc0080" + body + "f4").ljust(16, b"\x90"),
                f"Incorrect encoding for {name}")
    for name, body in {"memory_rom": "a10102050100a30302a10102f4",
                       "memory_reload": "b8efbea30103b80000a10103f4",
                       "memory_limit": "a1fffff4"}.items():
        image = out / (name + ".bin")
        source = shutil.copy2(ROOT / f"firmware/rom/{name}.asm", out / "firmware")
        run(out, "assemble_" + name, "nasm", "-f", "bin", source, "-o", image)
        require(image.read_bytes() == bytes.fromhex(body).ljust(16, b"\x90"), name)
    for part in (0, 1):
        start = part * 16
        (out / f"bank{part}.bin").write_bytes(
            (out / "gpr_validation.bin").read_bytes()[start:start+16])


def ram_fixture(out, image):
    ram = bytearray(1 << 20)
    ram[0x201:0x203] = b"\xff\x7f"
    ram[0x7fe0:0x8000] = b"\xa5" * 32
    ram[0xffff0:] = (out / (image + ".bin")).read_bytes()
    for vec, offset in VECTORS.items():
        ram[4*vec:4*vec+4] = offset.to_bytes(2, "little") + b"\x00\x10"
    for i, handler in enumerate(("service", "divide_handler", "counter", "outer", "inner"), 1):
        data = (out / (handler + ".bin")).read_bytes()
        address = 0x10000 + 256*i
        ram[address:address+len(data)] = data
    return ram


def metrics(log, prefix):
    line, = [s for s in log.splitlines() if s.startswith(prefix + " ")]
    return {k: float(v) if any(c in v for c in ".eE") else int(v)
            for k, v in (item.split("=") for item in line.split()[1:])}


def simulate(out, driver, label, image, latency, options, boots=1, timed=False):
    trace = out / (label + "_" + driver + ".csv")
    env = {k: v for k, v in os.environ.items() if not k.startswith("R3_")}
    env.update(R3_QUANTUM="256", R3_MEMORY="direct", R3_PROFILE=str(int(timed)),
               R3_RAM=str(out / (image + ".ram")))
    env.update({"R3_" + k: str(v) for k, v in options.items()})
    binary = out/"native"/driver
    if driver.startswith("old_"):
        driver = driver.removeprefix("old_")
        binary = out/"baseline"/"native"/driver
    if "IRQ_PS" in options and driver == "hybrid":
        env["R3_TEST"] = "irq"
    log, _ = run(out, trace.stem, binary,
                 "benchmark" if boots > 1 else "trace", out / (image + ".bin"),
                 trace, str(latency), str(boots), "1048576", env=env)
    result = metrics(log, "R3_OPT001")
    backend = {"precision": "systemc", "reference": "standalone"}.get(driver, driver)
    require("backend=" + backend + " " in log,
            f"Wrong backend {driver}")
    if driver == "hybrid":
        bridge = metrics(log, "R3_BRIDGE")
        require(bridge["direct"] == 1 and bridge["q"] == 256 and
                bridge["calls"] == result["cycles"] and
                bridge["markers"] == int("IRQ_PS" in options), "Incorrect hybrid scheduling")
        result["bridge"] = bridge
    return trace, result


def read_samples(trace):
    decimal = {"boot", "cycle", "accepted", "completed", "writes", "faults", "cancelled"}
    with trace.open() as stream:
        return [{k: int(v, 10 if k in decimal else 16) for k, v in row.items()}
                for row in csv.DictReader(stream)]


def differential(out, results, latency, label, image, **options):
    import event_oracle as oracle
    tag = f"{label}_L{latency}"
    initial = out / (image + ".ram")
    if not initial.exists():
        initial.write_bytes(ram_fixture(out, image))
    evidence = dict(case=label, image=image, latency=latency, inputs=options)
    results.append(evidence)
    for driver in profiles(out):
        path, counters = simulate(out, driver, tag, image, latency, options)
        files = [path, Path(str(path) + ".bus"), Path(str(path) + ".ram")]
        data = tuple(p.read_bytes() for p in files)
        if driver == "precision":
            fingerprint = hashlib.sha256(b"".join(data)).hexdigest()
            require(GOLDEN.get(tag) == fingerprint, f"{tag} differs from validated R3-015 trace, bus or RAM")
            evidence["reference_sha256"] = fingerprint
            reference = data
            rows = read_samples(path)
            require(rows and rows[0]["reset"] and rows[0]["fetch"] == 0xfffffff0, tag)
            architectural = ("rax", "rcx", "rdx", "rbx", "rsp", "rbp", "rsi", "rdi",
                             "eip", "cs", "cs_base", "flags", "halted")
            for cycle, row in enumerate(rows):
                if cycle and not row["reset"] and not row["entry_complete"] and not row["commit"]:
                    for key in architectural:
                        require(row[key] == rows[cycle-1][key], f"{tag} unretired {key} at {cycle}")
                if row["delivery_state"]:
                    require(not row["commit"], f"{tag} early retirement at {cycle}")
                if row["irq_ack"] or row["nmi_ack"]:
                    require(not rows[cycle-1]["pending"] and not row["commit"] and
                            not (row["irq_ack"] and row["nmi_ack"]), f"Premature ACK {tag}")
                require(row["cycle"] == cycle and row["idtr_limit"] == 1023 and
                        row["idtr_base"] == 0 and row["fetch"] == row["cs_base"] + row["eip"]
                        and not (row["data_fault"] or row["fetch_fault"]), f"{tag} cycle {cycle}")
                require(bool(row["unsupported"]) == (image == "unsupported_rom" and cycle == len(rows)-1)
                        and bool(row["segment_fault"]) == (image == "memory_limit" and cycle == len(rows)-1)
                        and bool(row["delivery_failure"]) == ("FAULT_WORD" in options and cycle == len(rows)-1),
                        f"Unexpected terminal state {tag} cycle {cycle}")
            words = oracle.audit_bus(rows, data[1].decode(), (out / (image + ".bin")).read_bytes(),
                                     initial.read_bytes(), data[2], latency, options.get("FAULT_WORD", 0))
            evidence.update(cycles=len(rows), fields=len(rows[0]), commits=sum(r["commit"] for r in rows),
                            writes=rows[-1]["writes"], transactions=rows[-1]["completed"])
        else:
            for file, got, want in zip(files, data, reference):
                require(got == want, f"Differential mismatch in {file.name}")
            # Preserve every trace and one complete copy of identical RAM per case.
            files[2].unlink()
        require(counters["cycles"] == len(rows) and counters["commits"] == evidence["commits"],
                f"Counter disagreement {tag} {driver}")
    print(f"PARITY {tag} cycles={len(rows)} commits={evidence['commits']}", flush=True)
    return rows, words, evidence


def event_matrix(out, results, latency):
    import event_oracle as oracle

    def compare(label, image=None, **settings):
        return differential(out, results, latency, label, image or label, **settings)

    def scenario(name, commits, expected, final, image=None, **settings):
        rows, words, evidence = compare(name, image, **settings)
        end = rows[-1]
        require(evidence["commits"] == commits and end["writes"] == 3*len(expected),
                f"{name} retirement or writes")
        require(end["halted"] or settings.get("STOP_ENTRY"), f"{name} missing HLT")
        for key, value in final.items():
            require(end[key] == value, f"{name} {key}={end[key]:x}, expected {value:x}")
        evidence.update(oracle.audit_frames(rows, words, VECTORS, expected,
                                           bool(settings.get("STOP_ENTRY"))))
        for kind in ("nmi", "irq"):
            require(sum(r[kind + "_ack"] for r in rows) == sum(e[1] == kind for e in expected),
                    f"{name} duplicate or missed {kind}")
        return rows, words

    software, transfers = scenario("software", 7, [(33, "software", 0xfff6, 2)],
                                   dict(rax=0x1235, rbx=0xbeef, eip=0xfffc))
    scenario("divide", 8, [(0, "fault", 0xfff9, 2)], dict(rax=4, rcx=3, rdx=0))
    scenario("nested", 10, [(48, "software", 0xfff3, 2), (49, "software", 0x401, 2)],
             dict(rax=1, rbx=1, rcx=1, rdx=0xabcd))
    scenario("breakpoint", 5, [(3, "trap", 0xfff3, 1)], dict(rax=1, eip=0xfff5))
    scenario("overflow_clear", 3, [], dict(eip=0xfff5, flags=2))
    scenario("overflow_set", 7, [(4, "trap", 0xfff9, 1)], dict(rax=0x8001, flags=0x896))
    for name, vec, ip, count in (("invalid", 6, 0xfff3, 1),
                                 ("unsigned_overflow", 0, 0xfff9, 3),
                                 ("signed_overflow", 0, 0xfffc, 4)):
        scenario(name, count, [(vec, "fault", ip, 2)], dict(rsp=0x7ffa), STOP_ENTRY=1)

    irq = (32, "irq", 0xfff6, 0)
    nmi = (2, "nmi", 0xfff5, 0)
    for delta in (-1, 0, 1):
        rows, _ = scenario(f"boundary_{delta}", 8, [irq], dict(rcx=1, rbx=0xcafe, flags=514),
                           "wakeup", IRQ_PS=2560000+delta, HALT_IP=0xfffa)
        first = next(r for r in rows if r["halted"])
        require(first["eip"] == 0xfff6 and first["cycle"] < 255 and rows[256]["irq_ack"],
                "Hybrid boundary delayed IRQ")
        results[-1]["arrival_to_ack_cycles"] = 0
    rows, _ = scenario("wakeup", 8, [irq], dict(rcx=1, rbx=0xcafe),
                       IRQ_PS=10000, HALT_IP=0xfffa)
    require(any(r["interrupt_shadow"] and r["eip"] == 0xfff5 for r in rows)
            and rows[next(i for i, r in enumerate(rows) if r["irq_ack"])-1]["halted"],
            "STI inhibition violated")
    rows, _ = scenario("blocked_nmi", 9, [nmi, nmi], dict(rcx=2, rbx=0xcafe, flags=2),
                       "masked", IRQ_PS=10000, NMI_CYCLE=100, SECOND_NMI=103, HALT_IP=0xfff9)
    require(rows[99]["halted"] and rows[100]["nmi_ack"] and rows[103]["nmi_pending"]
            and rows[103]["nmi_blocked"] and not rows[103]["nmi_ack"]
            and not rows[-1]["nmi_blocked"], "NMI blocking or IRQ masking")
    rows, _ = scenario("priority", 10, [(2, "nmi", 0xfff6, 0), irq],
                       dict(rcx=2, rbx=0xcafe), "wakeup",
                       IRQ_PS=2560000, NMI_CYCLE=256, HALT_IP=0xfffa)
    require(rows[256]["nmi_ack"] and not rows[256]["irq_ack"], "Priority inversion")

    # Derive injection edges from actual accepted requests, independently at each latency.
    for ordinal, (start, finish, _, _, _) in enumerate(transfers, 1):
        reason = 3 if ordinal <= 2 else 4 if ordinal <= 5 else 5
        fault, failed_transfers, _ = compare(f"fault_{ordinal}", "software", FAULT_WORD=ordinal)
        require(failed_transfers == transfers[:ordinal] and fault[:-1] == software[:finish],
                f"Changed execution before fault on word {ordinal}")
        last = fault[-1]
        require(last["failure_reason"] == reason and last["delivery_state"] == 13 and
                last["writes"] == min(3, max(0, ordinal-3)) and not last["commit"] and
                last["eip"] == (0xfff6 if ordinal <= 5 else 0x101) and
                last["rsp"] == (0x8000 if ordinal <= 5 else 0x7ffa), f"Failed word {ordinal}")
        for cycle in sorted({start+1, finish}):
            cancelled, _, _ = compare(f"cancel_{ordinal}_{cycle}", "software",
                                      CANCEL_CYCLE=cycle, STOP_RESET=1)
            require(cancelled[:-1] == software[:cycle], "Changed execution before cancellation")
            check_reset(cancelled[-1], software[0], 1, software[cycle-1]["writes"])
    # Nested delivery fails on its final push. The outer frame and both
    # completed inner words must remain visible after the terminal diagnostic.
    nested_fault, words, evidence = compare("nested_partial", "nested", FAULT_WORD=10)
    require(nested_fault[-1]["failure_reason"] == 4 and evidence["writes"] == 5
            and nested_fault[-1]["rsp"] == 0x7ffa and nested_fault[-1]["eip"] == 0x401
            and len(words) == 10 and words[-1][3:] == (0x7ff4, 0x403), "Nested failure")
    for state in (7, 12):
        edge = next(r["cycle"] for r in software if r["delivery_state"] == state) + 1
        rows, _, _ = compare(f"reset_apply_{state}", "software", CANCEL_CYCLE=edge, STOP_RESET=1)
        check_reset(rows[-1], software[0], 0, software[edge-1]["writes"])
    rows, _, _ = compare("reset_halted", "masked", CANCEL_CYCLE=100, STOP_RESET=1, HALT_IP=0xfff9)
    require(rows[99]["halted"], "Missing initial halt")
    check_reset(rows[-1], software[0], 0, 0)

    plain, requests, _ = compare("transfer")
    fetch = next(r["cycle"] for r in plain if r["pending"] and r["eip"] == 0xfff3)
    for label, start, origin in (("fetch", fetch, 0xfff6), ("store", requests[0][0], 0xfff9),
                                 ("load", requests[1][0], 0xfffc)):
        rows, words, evidence = compare("pending_" + label, "transfer", NMI_CYCLE=start+1)
        require(rows[start]["pending"] and not rows[start+1]["nmi_ack"] and
                rows[-1]["halted"] and rows[-1]["rcx"] == 1 and rows[-1]["rax"] == 0x1234 and
                evidence["commits"] == 7 and evidence["writes"] == 4, f"Imprecise {label}")
        evidence.update(oracle.audit_frames(rows, [w for w in words if w[3] != 0x301],
                                            VECTORS, [(2, "nmi", origin, 0)]))


def check_reset(row, reset, cancelled, writes):
    require(row["cancelled"] == cancelled and row["writes"] == writes, "Reset side effects")
    skip = {"cycle", "accepted", "completed", "writes", "cancelled", "faults"}
    for key in row.keys() - skip:
        require(row[key] == reset[key], f"Reset recovery failed for {key}")


def complete_events(out, report):
    """Gate architectural correctness separately from benchmark collection."""
    fixtures(out)
    cases = []
    historical = {"reset_rom": 2, "arithmetic_rom": 5, "logical_rom": 5,
                  "unsupported_rom": 0, "bank0": 5, "bank1": 5,
                  "memory_rom": 5, "memory_reload": 5, "memory_limit": 0}
    try:
        for latency in (1, 2, 5):
            for image, count in historical.items():
                rows, words, evidence = differential(out, cases, latency, image, image)
                require(evidence["commits"] == count and
                        bool(rows[-1]["halted"]) == bool(count) and
                        not any(r["entry_complete"] or r["iret_complete"] for r in rows),
                        f"Historical retirement mismatch {image}")
                if image == "unsupported_rom":
                    require(rows[-1]["unsupported_byte"] == 0x90, "Wrong unsupported byte")
                if image == "memory_reload":
                    cancelled, _, _ = differential(out, cases, latency, "cancel_store", image,
                                                     CANCEL_CYCLE=words[0][0]+1, STOP_RESET=1)
                    check_reset(cancelled[-1], rows[0], 1, 0)
            event_matrix(out, cases, latency)
    finally:
        (out / "equivalence.json").write_text(json.dumps(cases, indent=2) + "\n")
    require(len(cases) == len(GOLDEN) == 163 and
            {f"{c['case']}_L{c['latency']}" for c in cases} == set(GOLDEN),
            "Incomplete R3-015 migration coverage")
    report["historical_matches"] = len(cases)
    report["profiles"] = profiles(out)
    report["differential_cases"] = len(cases)
    report["settled_comparisons"] = sum((len(profiles(out))-1)*c["cycles"] for c in cases)
    report["field_comparisons"] = sum((len(profiles(out))-1)*c["cycles"]*c["fields"] for c in cases)
    print("ARC HISTORICAL AND PROFILE PARITY PASS", len(cases), flush=True)
    report["stage"] = "Arcilator clock phase optimization"
    (out/"historical.json" if report["suite"]=="system" else out/"correctness.json").write_text(json.dumps({**report, "status":"PASS"}, indent=2)+"\n")
    benchmark(out, cases, report["suite"]!="system")


def benchmark(out, cases, historical_comparison):
    checked = {(c["case"], c["latency"]): c for c in cases}
    workloads = (("memory_rom", 5), ("memory_reload", 5),
                 ("software", 7), ("nested", 10), ("divide", 8))
    measurements = []
    for image, commits in workloads:
        for latency in (1, 2, 5):
            case = checked[image, latency]
            for phase, boots in [("warmup", 500), *((f"run{i}", 10000) for i in range(1, 6)),
                                 ("sync", 1000)]:
                for driver in (reversed(profiles(out)) if phase in ("run2", "run4") else profiles(out)):
                    if phase == "sync" and driver != "hybrid":
                        continue
                    _, result = simulate(out, driver, f"{phase}_{image}_L{latency}", image,
                                         latency, {}, boots, phase == "sync")
                    require(result["commits"] == commits * boots and
                            result["cycles"] == case["cycles"] * boots and
                            result["transactions"] == case["transactions"] * boots,
                            f"Benchmark retirement count {driver} {image}")
                    if phase != "warmup":
                        measurements.append(dict(image=image, latency=latency, driver=driver,
                                                 group="ordinary" if image.startswith("memory") else "events",
                                                 phase=phase, boots=boots, counters=result))
    (out / "performance.json").write_text(json.dumps(measurements, indent=2) + "\n")
    old = ROOT / "build/r3_015.78_hbxyk/results/performance.json"
    prior = json.loads(old.read_text()) if historical_comparison and old.is_file() else []

    def rate(records, driver, group, phase):
        counters = [r["counters"] for r in records if
                    (r["driver"], r["group"], r["phase"]) == (driver, group, phase)]
        return sum(c["commits"] for c in counters)/sum(c["wall_seconds"] for c in counters)

    summary = []
    for driver in ("reference", "standalone", "hybrid", "precision"):
        for group in ("ordinary", "events"):
            rates = [rate(measurements, driver, group, f"run{i}") for i in range(1,6)]
            ips = median(rates)
            mad = median(abs(v-ips) for v in rates)
            item = dict(driver=driver, group=group, median_ips=ips, mad_ips=mad, runs=rates)
            comparison = ""
            if driver == "standalone":
                base = next(r for r in summary if r["driver"] == "reference" and r["group"] == group)
                paired = [a/b for a, b in zip(rates, base["runs"])]
                item.update(paired_ratios=paired, median_speedup=median(paired))
                comparison = f" | {median(paired):.3f}x vs fresh Arc"
            if prior and driver != "reference":
                historical = rate(prior, driver, group, "measure")
                item.update(historical_ips=historical, relative_change=ips/historical-1)
                comparison += f" | {ips/historical-1:+.1%} vs archived R3-015"
            print(f"{driver} {group} {ips:,.0f} IPS (MAD {mad:,.0f}){comparison}")
            summary.append(item)
    (out / "throughput.json").write_text(json.dumps(summary, indent=2)+"\n")



def system_campaign(out, report):
    """Compare extended observations separately from immutable historical CSVs."""
    import system_oracle as oracle
    source = ROOT/"firmware/system"
    for name in ("reset", "transition"):
        shutil.copy2(source/(name+".asm"),out/"firmware"/("system_"+name+".asm"))
    run(out, "boot16", "nasm","-f","bin","firmware/system_reset.asm","-o","boot16.bin")
    rom = (out/"boot16.bin").read_bytes()
    require(rom==bytes.fromhex("ea00100000")+b"\x90"*11, "Reset trampoline")
    records = []
    timing = []
    manifest = {}
    def compare(case, latency, tag, **inject):
        label = f"pm{case}_{tag}_L{latency}"
        image = f"pm{case}"
        initial = (out/(image+".ram")).read_bytes()
        options = {k:v for k,v in inject.items() if k!="EXPECT_CANCEL"}
        options["SYSTEM_TRACE"] = 1
        for driver in profiles(out):
            path, counts = simulate(out, driver, label, image, latency, options)
            files = [path,Path(str(path)+".bus"),Path(str(path)+".ram")]
            data = tuple(f.read_bytes() for f in files)
            if driver==DRIVERS[0]:
                ref = data
                rows = read_samples(path)
                words = oracle.replay(data[1].decode(),rom,initial,data[2],latency)
                oracle.audit(case,rows,data[2],words,inject)
                commits = sum(row["commit"] for row in rows)
            else:
                require(data==ref, f"{label} {driver} trace/bus/RAM mismatch")
                files[2].unlink()
            require((counts["cycles"],counts["transactions"],counts["commits"])==
                    (len(rows),rows[-1]["completed"],commits), label+" counter mismatch")
        descriptor_words = [w for w in words if 0x608<=w[2]<0x620 and rows[w[0]]["protected_mode"]]
        record = dict(label=label,cycles=len(rows),transactions=rows[-1]["completed"],
                      commits=commits,fields=len(rows[0]),injection=inject,
                      descriptor_beats=len(descriptor_words),
                      descriptor_bus_cycles=sum(b-a+1 for a,b,*_ in descriptor_words),
                      digest=hashlib.sha256(b"".join(ref)).hexdigest())
        records.append(record)
        (out/"system.json").write_text(json.dumps(records,indent=2)+"\n")
        print("SYSTEM PARITY",label,"commits",commits,flush=True)
        return rows,words,record

    for case in range(36):
        image = f"pm{case}"
        run(out,image,"nasm","-f","bin",f"-DCASE={case}","firmware/system_transition.asm",
            "-o",image+".code")
        code = (out/(image+".code")).read_bytes()
        require(0<len(code)<4096 and b"\x0f\x22\xc0" in code, "Transition fixture "+image)
        manifest[image] = hashlib.sha256(code).hexdigest()
        ram = bytearray(1<<20)
        ram[0x1000:0x1000+len(code)] = code
        (out/(image+".bin")).write_bytes(rom)
        (out/(image+".ram")).write_bytes(ram)
        for latency in (1,2,5):
            rows,words,baseline = compare(case,latency,"boot")
            if case==0:
                pe_edge = next(r["cycle"] for r in rows if r["protected_mode"])
                compare(case,latency,"reset_pe",CANCEL_CYCLE=pe_edge,STOP_RESET=1,EXPECT_CANCEL=0)
                first = next(i for i,w in enumerate(words) if w[2]==0x608 and not w[3])
                beats = words[first:first+5]
                require([(w[2],w[3]) for w in beats]==[(0x608+i,0) for i in (0,2,4,6)]+[(0x60c,1)],
                        "First descriptor transaction sequence")
                for i,word in enumerate(beats):
                    compare(case,latency,f"cancel{i}",CANCEL_CYCLE=word[1],STOP_RESET=1,EXPECT_CANCEL=1)
                    compare(case,latency,f"fault{i}",FAULT_WORD=first+i+1)
                compare(case,latency,"after_accessed",CANCEL_CYCLE=beats[-1][1]+1,
                        STOP_RESET=1,EXPECT_CANCEL=0)
            if case in (0,1):
                for trial in range(6):
                    for driver in (profiles(out) if trial%2 else reversed(profiles(out))):
                        boots = 100 if trial==0 else 1000
                        _,stats = simulate(out,driver,f"{image}_L{latency}_trial{trial}",image,
                                           latency,{},boots)
                        require(all(stats[k]==boots*baseline[k] for k in ("cycles","commits","transactions")),
                                f"Changed system workload {image} {driver}")
                        if trial:
                            timing.append(dict(case=case,latency=latency,trial=trial,driver=driver,stats=stats))
    require(len(records)==(36+12)*3 and len(timing)==30*len(profiles(out)),"System coverage incomplete")
    (out/"system_performance.json").write_text(json.dumps(timing,indent=2)+"\n")
    report["system"] = dict(cases=len(records),firmware=manifest,
                            settled_comparisons=sum(x["cycles"] for x in records)*(len(profiles(out))-1),
                            field_comparisons=sum(x["cycles"]*x["fields"] for x in records)*(len(profiles(out))-1))
    totals = []
    for case in (0,1):
        for latency in (1,2,5):
            by_driver = {}
            for driver in profiles(out):
                values = [r["stats"]["commits_per_second"] for r in timing
                          if (r["case"],r["latency"],r["driver"])==(case,latency,driver)]
                by_driver[driver] = values
            paired = [a/b for a,b in zip(by_driver["standalone"],by_driver["reference"])]
            totals.append(dict(case=case,latency=latency,median_ips={k:median(v) for k,v in by_driver.items()},
                               median_speedup=median(paired),paired=paired))
    (out/"system_throughput.json").write_text(json.dumps(totals,indent=2)+"\n")
    report["stage"] = "R3-016 ring-zero legacy segmentation"
    report["source_sha256"] = {str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest()
        for folder in ("rtl","sim","firmware","tb") for f in sorted((ROOT/folder).rglob("*"))
        if f.is_file() and f.suffix in (".sv",".hpp",".cpp",".py",".asm",".f",".json",".txt")}
    revision = subprocess.run(["git","rev-parse","HEAD"],cwd=ROOT,capture_output=True,text=True)
    report["revision"] = revision.stdout.strip() or "unversioned"
    report["compiler"] = run(out,"clang_version","xcrun","--sdk","macosx","clang++","--version")[0]
    report["nasm"] = run(out,"nasm_version","nasm","-v")[0]
    report["backend_config"] = dict(quantum=256,memory="direct",latencies=[1,2,5],
        host_commands="native/compile_commands.json", arc_flags="sim/validate.py:emit",
        paired_reference="untuned Arcilator standalone")
    if "recovery" not in report:
        (out/"correctness.json").write_text(json.dumps({**report,"status":"PASS"},indent=2)+"\n")



# Recovery pairs each tuned driver with the same host from the verified
# R3-016 source snapshot. Keep the generic Arc reference separate.
FROZEN = ROOT / "build/r3_016.1lprp924/results"
PAIRED = ("precision","standalone","hybrid")


def profiles(out):
    if (out/"baseline").is_dir():
        return tuple(d for name in PAIRED for d in (name,"old_"+name)) + ("reference",)
    return DRIVERS


def prepare_recovery(out):
    previous = json.loads((FROZEN/"validation.json").read_text())
    require(previous["status"]=="PASS" and previous["system"]["cases"]==144,
            "Expected validated R3-016 snapshot")
    for name, digest in previous["source_sha256"].items():
        if name.startswith(("sim/","rtl/")):
            require(hashlib.sha256((FROZEN/name).read_bytes()).hexdigest()==digest,
                    "Changed baseline "+name)
        if name!="sim/validate.py":
            require(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest,
                    "Recovery requires original R3-016 inputs: "+name)
    baseline = out/"baseline"
    baseline.mkdir()
    print("Rebuilding validated R3-016 reference",flush=True)
    prior = build_drivers(baseline, FROZEN)
    return dict(snapshot=FROZEN.parent.name,build_seconds=prior["build_seconds"],
                toolchain=prior["toolchain"])


def finish_recovery(out, report):
    def read(directory, name):
        return json.loads((directory/(name+".json")).read_text())
    archived = read(FROZEN,"system")
    actual = read(out,"system")
    require(len(actual)==len(archived)==144 and actual==archived,
            "R3-016 system fingerprints, counters or inputs changed")
    require(report["historical_matches"]==163 and report["system"]["cases"]==144,
            "Incomplete recovery coverage")
    raw = read(out,"performance")
    system = read(out,"system_performance")
    results = []
    targets = ROOT/"build/arc.v9kbt4t7/results/throughput.json"
    history = {(r["driver"],r["group"]):r["median_ips"]
               for r in json.loads(targets.read_text())} if targets.exists() else {}

    def summarize(driver, label, runs):
        rates = {}
        for name in (driver,"old_"+driver):
            rates[name] = []
            for trial in range(1,6):
                stats = runs(name,trial)
                require(stats and all(s["wall_seconds"]>0 for s in stats),label)
                rates[name].append(sum(s["commits"] for s in stats)/sum(s["wall_seconds"] for s in stats))
        new, old = rates[driver], rates["old_"+driver]
        ratios = [n/o for n,o in zip(new,old)]
        def mad(values):
            m = median(values)
            return median(abs(x-m) for x in values)
        target = history.get((driver,label))
        item = dict(driver=driver,workload=label,baseline_ips=median(old),candidate_ips=median(new),
                    baseline_mad=mad(old),candidate_mad=mad(new),paired_ratios=ratios,
                    median_ratio=median(ratios),ratio_mad=mad(ratios),r3_015_ips=target)
        results.append(item)
        print(f"{driver} {label}  {median(old):,.0f} -> {median(new):,.0f} IPS  "
              f"{median(ratios):.3f}x R3-016 (ratio MAD {mad(ratios):.3f})"
              + (f"  {median(new)/target:.1%} of R3-015" if target else ""),flush=True)

    for driver in PAIRED:
        for group in ("ordinary","events"):
            summarize(driver,group,lambda name,i:[
                r["counters"] for r in raw if (r["driver"],r["phase"],r["group"])==
                (name,f"run{i}",group)])
        for case in (0,1):
            for latency in (1,2,5):
                summarize(driver,f"PM{16<<case}_L{latency}",lambda name,i:[
                    r["stats"] for r in system if (r["driver"],r["trial"],r["case"],r["latency"])==
                    (name,i,case,latency)])
    report["recovery"].update(system_fingerprints=len(actual),profiles=profiles(out),
        baseline_object_bytes=(out/"baseline/native/core_arc/model.o").stat().st_size,
        candidate_object_bytes=(out/"native/core_arc/model.o").stat().st_size)
    report["stage"] = "R3-016A compiler recovery"
    (out/"recovery.json").write_text(json.dumps(results,indent=2)+"\n")
    (out/"correctness.json").write_text(json.dumps({**report,"status":"PASS"},indent=2)+"\n")

def main():
    args = sys.argv[1:]
    if args and args[0] == "emit":
        return emit(*args[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", nargs="?", default="all", choices=("all", "native", "unit", "events"))
    parser.add_argument("--r3-016a",action="store_true")
    parser.add_argument("--r3-016",action="store_true")
    parser.add_argument("--arc", "--r3-015", action="store_true")
    options = parser.parse_args(args)
    suite = "all" if options.arc else options.suite
    if options.r3_016 or options.r3_016a:
        require(not options.arc and options.suite=="all","Choose a single campaign")
        suite = "system"
    if suite in ("events", "all", "system"):
        GOLDEN.update(json.loads((ROOT/"tb/event_traces.json").read_text()))
    builds = ROOT / "build"
    builds.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="rosetta.", dir="/tmp") as temp:
        out = Path(temp) / "results"
        out.mkdir()
        campaign = "r3_016a." if options.r3_016a else "r3_016." if suite=="system" else "arc."
        prefix = campaign + "failed."
        try:
            validate(out, suite, options.r3_016a)
            prefix = campaign
        except BaseException:
            (out / "failure.txt").write_text(traceback.format_exc())
            raise
        finally:
            target = Path(tempfile.mkdtemp(prefix=prefix, dir=builds))
            shutil.move(str(out), str(target / "results"))
            print("Artifacts", target, flush=True)
    if suite=="system":
        print("R3-016A CORRECTNESS PASS" if options.r3_016a else "R3-016 VALIDATION PASS")
        return
    print("ARCILATOR VALIDATION PASS" if suite in ("events", "all")
          else f"ARCILATOR {suite.upper()} PASS")


if __name__ == "__main__":
    main()
