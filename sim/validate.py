"""Run processor regressions from an isolated source snapshot."""
import argparse
import csv
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tb"))
import integer_oracle
import modrm_oracle

ROM = {
    "reset_rom": "b83412f4909090909090909090909090",
    "unsupported_rom": "90909090909090909090909090909090",
    "gpr_validation": "b800a1b901a1ba02a1bb03a1f4909090bc04a1bd05a1be06a1bf07a1f4909090",
    "arithmetic_rom": "b8ff7f0501000500802d0100f4909090",
    "logical_rom": "0d018025ff00350200a90080f4909090",
}
LEGACY = ("reset_state", "reset_rom", "decode16", "execute16", "sequencer16",
          "gpr16", "arithmetic16", "logical16")
CORE = {
    "memory16": "R3-010 RTL PASS",
    "modrm16": "R3-011 MATRIX PASS vectors=1840",
    "stack16": "R3-012 STACK RTL PASS encodings=16",
    "stack_lifo": "R3-012 LIFO RTL PASS",
    "flow16": "R3-013 FLOW PASS predicates=512",
    "near": "R3-013 NEAR PASS",
    "flow_fault": "R3-013 FLOW FAULT PASS",
}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def run(out, name, *args):
    start = time.perf_counter()
    result = subprocess.run(args, cwd=out, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    seconds = time.perf_counter() - start
    (out / f"{name}.log").write_text(result.stdout)
    if result.returncode or "%Error" in result.stdout or "%Warning" in result.stdout:
        print(result.stdout[-5000:])
        raise RuntimeError(f"Review {name}.log")
    return result.stdout.strip(), seconds


def bench(out, name, sources, marker, report):
    top = f"x86_{name}_tb"
    obj = out / ("obj_" + top)
    _, build = run(out, top + ".build", "verilator", "--binary", "--timing",
                   "--timescale-override", "1ns/1ps", "--top-module", top,
                   "--Mdir", obj, *sources, out / "src" / (top + ".sv"))
    exe = obj / ("V" + top)
    arch, _ = run(out, top + ".arch", "/usr/bin/lipo", "-archs", exe)
    require(arch == "arm64", f"Unexpected architecture {arch}")
    log, elapsed = run(out, top + ".run", exe)
    line = next((s for s in log.splitlines() if marker in s), None)
    require(line and (marker == "PASS" or line.strip() == marker or
                      line.startswith(marker + " ")), f"{top} missing {marker}")
    print(line, flush=True)
    report[top] = dict(architecture=arch, compilation_seconds=build,
                       simulation_seconds=elapsed, result=line)


def validate(out, suite):
    require((platform.system(), platform.machine()) == ("Darwin", "arm64"),
            "Native macOS ARM64 required")
    src = out / "src"
    src.mkdir()
    files = (ROOT / "rtl/files.f").read_text().split()
    require(len(set(files)) == len(files) and
            set(files) == {p.name for p in (ROOT / "rtl").rglob("*.sv")} and
            len(files) == len(list((ROOT / "rtl").rglob("*.sv"))),
            "Check rtl/files.f for missing or duplicate RTL")
    for folder in ("rtl", "tb", "tb/legacy"):
        for path in (ROOT / folder).glob("*.sv"):
            require(not (src / path.name).exists(), f"Duplicate source {path.name}")
            shutil.copy2(path, src)
    version, _ = run(out, "version", "verilator", "--version")
    results = {}
    report = dict(verilator=version, suite=suite, tests=results, rtl=files)
    core = [src / name for name in files]
    _, report["lint_seconds"] = run(
        out, "processor.lint", "verilator", "--lint-only", "--top-module", "x86_bus16",
        "--report-unoptflat", "--Mdir", out / "lint", "-Wwarn-WIDTH",
        "-Wwarn-LATCH", "-Wwarn-MULTIDRIVEN", "-Wwarn-UNOPTFLAT", *core)
    print("Processor lint passed", flush=True)
    stats = integer_oracle.generate(out / "integer.vec")
    for key, count in dict(unary=524288, binary=77778, shift=82432,
                           multiply_divide=79036, disabled=3200,
                           vectors=766734, divide_errors=24387).items():
        require(stats[key] == count, f"Integer coverage changed for {key}")
    report["oracle"] = stats
    unit = [p for p in core if p.name.startswith("x86_integer")]
    bench(out, "integer_decode16", unit, "R3-014 INTEGER DECODER PASS checks=72", results)
    bench(out, "integer16", unit, "R3-014 INTEGER UNIT PASS vectors=766734 divide_errors=24387", results)
    if suite != "unit":
        bench(out, "integer_bus16", core, "R3-014 INTEGER BUS PASS checks=728", results)
    if suite == "all":
        report["matrix"] = modrm_oracle.generate(out / "modrm.vec")
        require(report["matrix"]["vectors"] == 1840, "ModR/M coverage changed")
        for name, marker in CORE.items():
            bench(out, name, core, marker, results)
        for name, expected in ROM.items():
            binary = out / (name + ".bin")
            asm = shutil.copy2(ROOT / "firmware/rom" / (name + ".asm"), src)
            run(out, name, "nasm", "-f", "bin", asm, "-o", binary)
            data = binary.read_bytes()
            require(data.hex() == expected, f"Firmware mismatch in {name}")
            (out / (name + ".hex")).write_text("".join(f"{b:02x}\n" for b in data))
        legacy = [src / f"x86_{n}.sv" for n in
                  ("reset_state", "reset_rom", "alu16", "decode16", "execute16", "sequencer16")]
        for name in LEGACY:
            bench(out, name, legacy, "PASS", results)
    report["status"] = "PASS"
    (out / "validation.json").write_text(json.dumps(report, indent=2) + "\n")
    return len(results)


def native(out):
    """Smoke-test the three drivers against the same model and reset image."""
    for folder in ("rtl", "sim"):
        shutil.copytree(ROOT / folder, out / folder,
                        ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
    build = out / "native"
    prefix = os.environ.get("SYSTEMC_PREFIX", Path.home() / ".local/rosetta3-systemc")
    os.environ["VERILATOR_ROOT"], _ = run(out, "verilator", "verilator", "-getenv", "VERILATOR_ROOT")
    compiler, _ = run(out, "compiler", "xcrun", "--find", "clang++")
    run(out, "configure", "cmake", "-S", out / "sim", "-B", build,
        "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_OSX_ARCHITECTURES=arm64",
        f"-DCMAKE_CXX_COMPILER={compiler}", f"-DCMAKE_PREFIX_PATH={prefix}")
    run(out, "compile", "cmake", "--build", build, "--parallel", "6")
    image = out / "reset.bin"
    run(out, "assemble", "nasm", "-f", "bin", ROOT / "firmware/rom/reset_rom.asm", "-o", image)
    require(image.read_bytes().hex() == ROM["reset_rom"], "Reset ROM mismatch")
    reference = None
    for driver in ("precision", "standalone", "hybrid"):
        exe = build / driver
        arch, _ = run(out, driver + ".arch", "/usr/bin/lipo", "-archs", exe)
        require(arch == "arm64", f"Unexpected architecture {arch}")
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
    (out / "validation.json").write_text(json.dumps(
        dict(status="PASS", suite="native", samples=len(reference))) + "\n")


def main():
    args = sys.argv[1:]
    if args and (args[0] == "history" or args[0].startswith(("--r3-", "--opt-", "--profile-", "--compiler-"))):
        sys.path.insert(0, str(ROOT / "history"))
        from replay import replay
        return replay(args[1:] if args[0] == "history" else args)
    parser = argparse.ArgumentParser(description=__doc__, epilog="Use history --help for frozen campaigns.")
    parser.add_argument("suite", nargs="?", default="all", choices=("unit", "integer", "all", "native"))
    suite = parser.parse_args().suite
    builds = ROOT / "build"
    builds.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="rosetta.", dir="/tmp") as temp:
        out = Path(temp) / "results"
        out.mkdir()
        prefix = "validation.failed."
        try:
            if suite == "native":
                native(out)
            else:
                count = validate(out, suite)
            prefix = "validation."
        except BaseException:
            (out / "failure.txt").write_text(traceback.format_exc())
            raise
        finally:
            target = Path(tempfile.mkdtemp(prefix=prefix, dir=builds))
            shutil.move(str(out), str(target / "results"))
            print("Artifacts", target, flush=True)
    print("NATIVE RESET SMOKE PASS" if suite == "native" else f"RTL VALIDATION PASS ({count} testbenches)")


if __name__ == "__main__":
    main()
