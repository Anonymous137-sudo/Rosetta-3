#!/usr/bin/env python3

import csv
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

from pathlib import Path


PROJECT = Path(__file__).resolve().parent.parent

RTL = [
    "x86_reset_state.sv",
    "x86_reset_rom.sv",
    "x86_alu16.sv",
    "x86_decode16.sv",
    "x86_execute16.sv",
    "x86_sequencer16.sv",
]

SIMULATION_FILES = [
    "x86_observe16.sv",
    "simulation.hpp",
    "systemc_main.cpp",
    "standalone_main.cpp",
    "CMakeLists.txt",
]

REGRESSIONS = [
    "x86_reset_state_tb",
    "x86_reset_rom_tb",
    "x86_decode16_tb",
    "x86_execute16_tb",
    "x86_sequencer16_tb",
    "x86_gpr16_tb",
    "x86_arithmetic16_tb",
    "x86_logical16_tb",
]

EXPECTED_IMAGES = {
    "reset_rom":
        "b83412f4909090909090909090909090",

    "unsupported_rom":
        "90909090909090909090909090909090",

    "gpr_validation":
        "b800a1b901a1ba02a1bb03a1f4909090"
        "bc04a1bd05a1be06a1bf07a1f4909090",

    "arithmetic_rom":
        "b8ff7f0501000500802d0100f4909090",

    "logical_rom":
        "0d018025ff00350200a90080f4909090",
}

GPR_NAMES = [
    "rax", "rcx", "rdx", "rbx",
    "rsp", "rbp", "rsi", "rdi",
]

TRACE_FIELDS = [
    "cycle",
    "reset",
    *GPR_NAMES,
    "flags",
    "eip",
    "cs_selector",
    "cs_base",
    "fetch_address",
    "commit",
    "halted",
    "unsupported",
    "unsupported_byte",
    "fetch_fault",
]

EXPECTED_TERMINAL = {
    "reset": {
        "gpr": [0x1234, 0, 0, 0, 0, 0, 0, 0],
        "flags": 0x0002,
        "eip": 0xFFF4,
        "commits": 2,
    },
    "unsupported": {
        "gpr": [0] * 8,
        "flags": 0x0002,
        "eip": 0xFFF0,
        "commits": 0,
    },
    "gpr_lower": {
        "gpr": [
            0xA100, 0xA101, 0xA102, 0xA103,
            0, 0, 0, 0,
        ],
        "flags": 0x0002,
        "eip": 0xFFFD,
        "commits": 5,
    },
    "gpr_upper": {
        "gpr": [
            0, 0, 0, 0,
            0xA104, 0xA105, 0xA106, 0xA107,
        ],
        "flags": 0x0002,
        "eip": 0xFFFD,
        "commits": 5,
    },
    "arithmetic": {
        "gpr": [0xFFFF, 0, 0, 0, 0, 0, 0, 0],
        "flags": 0x0097,
        "eip": 0xFFFD,
        "commits": 5,
    },
    "logical": {
        "gpr": [0x0003, 0, 0, 0, 0, 0, 0, 0],
        "flags": 0x0046,
        "eip": 0xFFFD,
        "commits": 5,
    },
}

CYCLES_PER_BOOT = 24
TRACE_BOOTS = 2
BENCHMARK_BOOTS = 250000
BENCHMARK_REPETITIONS = 3


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def execute(command, cwd, log=None):
    print("+", " ".join(str(item) for item in command), flush=True)

    started = time.perf_counter()

    result = subprocess.run(
        [str(item) for item in command],
        cwd=cwd,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    seconds = time.perf_counter() - started

    if log is not None:
        log.write_text(result.stdout)

    if result.returncode != 0:
        print(result.stdout, file=sys.stderr)

        raise RuntimeError(
            f"Command failed with exit code {result.returncode}"
        )

    return result.stdout, seconds


def native_check(executable, cwd):
    output, _ = execute(
        ["/usr/bin/lipo", "-archs", executable],
        cwd,
    )

    require(
        output.strip() == "arm64",
        f"Expected ARM64 executable: {executable}: {output}",
    )


def check_environment():
    require(
        platform.system() == "Darwin",
        "Native macOS is required",
    )

    require(
        platform.machine() == "arm64",
        "Python must be running natively on ARM64",
    )

    require(
        sys.version_info >= (3, 9),
        "Python 3.9 or newer is required",
    )

    for executable in ["verilator", "nasm", "cmake", "xcrun"]:
        require(
            shutil.which(executable) is not None,
            f"Missing tool: {executable}",
        )

    prefix = os.environ.get("SYSTEMC_PREFIX")

    require(
        prefix and Path(prefix).is_dir(),
        "Set SYSTEMC_PREFIX to the SystemC installation",
    )

    compiler = subprocess.check_output(
        ["xcrun", "--find", "clang++"],
        text=True,
    ).strip()

    verilator_root = subprocess.check_output(
        ["verilator", "-getenv", "VERILATOR_ROOT"],
        text=True,
    ).strip()

    require(
        Path(verilator_root).is_dir(),
        "Unable to discover VERILATOR_ROOT",
    )

    os.environ["VERILATOR_ROOT"] = verilator_root

    return compiler, Path(prefix).resolve()


def copy_sources(source):
    for filename in RTL:
        shutil.copy2(PROJECT / "rtl" / filename, source / filename)

    for filename in SIMULATION_FILES:
        shutil.copy2(PROJECT / "sim" / filename, source / filename)

    for name in REGRESSIONS:
        filename = f"{name}.sv"
        shutil.copy2(PROJECT / "tb" / filename, source / filename)

    for name in EXPECTED_IMAGES:
        filename = f"{name}.asm"

        shutil.copy2(
            PROJECT / "firmware" / filename,
            source / filename,
        )


def save_hex(path, data):
    path.write_text(
        "".join(f"{value:02x}\n" for value in data)
    )


def assemble_firmware(source, output):
    images = {}

    for name, expected in EXPECTED_IMAGES.items():
        binary = output / f"{name}.bin"

        execute(
            [
                "nasm",
                "-f",
                "bin",
                source / f"{name}.asm",
                "-o",
                binary,
            ],
            output,
        )

        data = binary.read_bytes()

        require(
            data.hex() == expected,
            f"Firmware mismatch in {name}\n"
            f"Expected: {expected}\n"
            f"Actual:   {data.hex()}",
        )

        save_hex(output / f"{name}.hex", data)

        images[name] = data

        print(f"FIRMWARE PASS {name}: {len(data)} bytes")

    cases = {
        "reset": images["reset_rom"],
        "unsupported": images["unsupported_rom"],
        "gpr_lower": images["gpr_validation"][:16],
        "gpr_upper": images["gpr_validation"][16:],
        "arithmetic": images["arithmetic_rom"],
        "logical": images["logical_rom"],
    }

    for name, data in cases.items():
        require(
            len(data) == 16,
            f"Invalid ROM window size for {name}",
        )

        directory = output / "cases" / name
        directory.mkdir(parents=True)

        save_hex(directory / "firmware.hex", data)

    return cases


def regressions(source, output):
    results = {}

    for name in REGRESSIONS:
        obj = output / f"obj_{name}"

        command = [
            "verilator",
            "--binary",
            "--timing",
            "--timescale-override",
            "1ns/1ps",
            "--top-module",
            name,
            "--Mdir",
            obj,
            *[source / filename for filename in RTL],
            source / f"{name}.sv",
        ]

        _, compile_seconds = execute(
            command,
            output,
            output / f"{name}.build.log",
        )

        executable = obj / f"V{name}"

        native_check(executable, output)

        text, run_seconds = execute(
            [executable],
            output,
            output / f"{name}.run.log",
        )

        require(
            "PASS" in text and "%Error" not in text,
            f"Regression did not report PASS: {name}",
        )

        results[name] = {
            "compilation_wall_seconds": compile_seconds,
            "process_wall_seconds": run_seconds,
        }

        print(f"REGRESSION PASS {name}")

    return results


def build_backend(source, output, backend, compiler, prefix):
    build = output / f"build_{backend}"

    configure = [
        "cmake",
        "-S",
        source,
        "-B",
        build,
        "-DCMAKE_BUILD_TYPE=Release",
        "-DCMAKE_OSX_ARCHITECTURES=arm64",
        f"-DCMAKE_CXX_COMPILER={compiler}",
        f"-DCMAKE_PREFIX_PATH={prefix}",
        f"-DR3_BACKEND={backend}",
    ]

    _, configure_seconds = execute(
        configure,
        output,
        output / f"{backend}.configure.log",
    )

    _, build_seconds = execute(
        [
            "cmake",
            "--build",
            build,
            "--parallel",
            str(os.cpu_count() or 1),
            "--verbose",
        ],
        output,
        output / f"{backend}.build.log",
    )

    executable = build / f"r3_{backend}"

    native_check(executable, output)

    dependencies, _ = execute(
        ["/usr/bin/otool", "-L", executable],
        output,
    )

    (output / f"{backend}.dependencies.txt").write_text(
        dependencies
    )

    generated_headers = list(
        build.rglob("Vx86_observe16.h")
    )

    require(
        len(generated_headers) == 1,
        f"Unexpected generated header count for {backend}",
    )

    generated = generated_headers[0].read_text()

    systemc_module = (
        "sc_module" in generated or
        "SC_MODULE(" in generated
    )

    require(
        systemc_module == (backend == "systemc"),
        f"Incorrect generated simulation backend: {backend}",
    )

    print(f"NATIVE BUILD PASS {backend}")

    return executable, {
        "configure_wall_seconds": configure_seconds,
        "build_wall_seconds": build_seconds,
        "compilation_wall_seconds":
            configure_seconds + build_seconds,
    }


def parse_metrics(output, backend):
    lines = [
        line
        for line in output.splitlines()
        if line.startswith("R3_METRICS ")
    ]

    require(
        len(lines) == 1,
        f"Missing or duplicate performance data for {backend}",
    )

    fields = dict(
        item.split("=", 1)
        for item in lines[0].split()[1:]
    )

    require(
        fields["backend"] == backend,
        f"Incorrect backend identity: {fields}",
    )

    return {
        "cycles": int(fields["cycles"]),
        "commits": int(fields["commits"]),
        "seconds": float(fields["seconds"]),
        "cycles_per_second": float(fields["cycles_per_second"]),
        "commits_per_second": float(fields["commits_per_second"]),
        "peak_memory_bytes": int(fields["peak_memory_bytes"]),
    }


def simulate(executable, backend, directory, boots, mode, label):
    trace = directory / f"{backend}.{label}.csv"

    text, process_seconds = execute(
        [
            executable,
            str(boots),
            mode,
            trace,
        ],
        directory,
        directory / f"{backend}.{label}.log",
    )

    require(
        "$readmem file not found" not in text and
        "%Error" not in text,
        f"Runtime diagnostic in {backend}",
    )

    metrics = parse_metrics(text, backend)
    metrics["process_wall_seconds"] = process_seconds

    require(
        metrics["cycles"] == boots * CYCLES_PER_BOOT,
        f"Incorrect cycle count from {backend}",
    )

    expected_commits = (
        EXPECTED_TERMINAL[directory.name]["commits"] * boots
    )

    require(
        metrics["commits"] == expected_commits,
        f"Incorrect commit count from {backend} "
        f"for {directory.name}",
    )

    return trace, metrics


def read_trace(path):
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream)

        require(
            reader.fieldnames == TRACE_FIELDS,
            f"Unexpected trace schema: {path}",
        )

        rows = list(reader)

    require(
        len(rows) == TRACE_BOOTS * CYCLES_PER_BOOT,
        f"Incorrect trace length: {path}",
    )

    return rows


def validate_boot(rows, case):
    expected = EXPECTED_TERMINAL[case]

    for boot in range(TRACE_BOOTS):
        start = boot * CYCLES_PER_BOOT
        samples = rows[start:start + CYCLES_PER_BOOT]

        reset = samples[0]

        for register in GPR_NAMES:
            require(
                int(reset[register], 16) == 0,
                f"{case}: reset failure in {register}",
            )

        reset_values = {
            "flags": 0x0002,
            "eip": 0xFFF0,
            "cs_selector": 0xF000,
            "cs_base": 0xFFFF0000,
            "fetch_address": 0xFFFFFFF0,
            "commit": 0,
            "halted": 0,
            "unsupported": 0,
            "unsupported_byte": 0,
            "fetch_fault": 0,
        }

        for field, value in reset_values.items():
            require(
                int(reset[field], 16) == value,
                f"{case}: reset mismatch in {field}",
            )

        commits = sum(int(row["commit"]) for row in samples)

        require(
            commits == expected["commits"],
            f"{case}: incorrect per-boot commit count",
        )

        if case == "unsupported":
            expected_edges = []
        elif case == "reset":
            expected_edges = [4, 6]
        else:
            expected_edges = [4, 8, 12, 16, 18]

        actual_edges = [
            index
            for index, row in enumerate(samples)
            if int(row["commit"]) == 1
        ]

        require(
            actual_edges == expected_edges,
            f"{case}: commit edges {actual_edges}, "
            f"expected {expected_edges}",
        )

        for offset, row in enumerate(samples):
            require(
                int(row["cycle"]) == start + offset,
                f"{case}: incorrect cycle number",
            )

            require(
                int(row["reset"]) == int(offset == 0),
                f"{case}: reset schedule mismatch",
            )

            require(
                int(row["fetch_fault"]) == 0,
                f"{case}: unexpected fetch fault",
            )

            require(
                int(row["cs_selector"], 16) == 0xF000 and
                int(row["cs_base"], 16) == 0xFFFF0000,
                f"{case}: CS state changed",
            )

            require(
                int(row["fetch_address"], 16) ==
                0xFFFF0000 + int(row["eip"], 16),
                f"{case}: incorrect physical fetch address",
            )

        terminal = samples[-1]

        actual_gpr = [
            int(terminal[name], 16)
            for name in GPR_NAMES
        ]

        require(
            actual_gpr == expected["gpr"],
            f"{case}: terminal GPR mismatch: {actual_gpr}",
        )

        require(
            int(terminal["flags"], 16) == expected["flags"],
            f"{case}: terminal FLAGS mismatch",
        )

        require(
            int(terminal["eip"], 16) == expected["eip"],
            f"{case}: terminal EIP mismatch",
        )

        unsupported = case == "unsupported"

        require(
            int(terminal["unsupported"]) == int(unsupported),
            f"{case}: incorrect unsupported state",
        )

        require(
            int(terminal["halted"]) == int(not unsupported),
            f"{case}: incorrect halted state",
        )

        require(
            int(terminal["unsupported_byte"], 16) ==
            (0x90 if unsupported else 0),
            f"{case}: incorrect unsupported byte",
        )

        stop_index = (
            2 if unsupported else expected_edges[-1]
        )

        stable_fields = [
            field
            for field in TRACE_FIELDS
            if field not in ("cycle", "commit")
        ]

        for row in samples[stop_index:]:
            for field in stable_fields:
                require(
                    row[field] == terminal[field],
                    f"{case}: stopped-state mutation in {field}",
                )


def compare_traces(case, standalone_path, systemc_path):
    standalone = read_trace(standalone_path)
    systemc = read_trace(systemc_path)

    for index, (reference, candidate) in enumerate(
        zip(standalone, systemc)
    ):
        for field in TRACE_FIELDS:
            if reference[field] != candidate[field]:
                raise RuntimeError(
                    f"Architectural mismatch\n"
                    f"Firmware: {case}\n"
                    f"Cycle: {index}\n"
                    f"Field: {field}\n"
                    f"Standalone: {reference[field]}\n"
                    f"SystemC: {candidate[field]}"
                )

    validate_boot(standalone, case)
    validate_boot(systemc, case)

    print(
        f"DIFFERENTIAL PASS {case}: "
        f"{len(standalone)} settled cycles"
    )


def main():
    compiler, systemc_prefix = check_environment()

    build_root = PROJECT / "build"
    build_root.mkdir(exist_ok=True)

    with tempfile.TemporaryDirectory(
        prefix="r3-009a.",
        dir="/tmp",
    ) as temporary:
        stage = Path(temporary)
        source = stage / "src"
        output = stage / "out"

        source.mkdir()
        output.mkdir()

        copy_sources(source)

        version, _ = execute(
            ["verilator", "--version"],
            output,
        )

        compiler_version, _ = execute(
            [compiler, "--version"],
            output,
        )

        report = {
            "milestone": "R3-009A",
            "architecture": platform.machine(),
            "macos": platform.mac_ver()[0],
            "verilator": version.strip(),
            "compiler": compiler_version.strip(),
            "systemc_prefix": str(systemc_prefix),
            "cycles_per_boot": CYCLES_PER_BOOT,
            "trace_boots": TRACE_BOOTS,
            "benchmark_boots": BENCHMARK_BOOTS,
            "benchmark_repetitions": BENCHMARK_REPETITIONS,
        }

        cases = assemble_firmware(source, output)

        report["regressions"] = regressions(source, output)

        executables = {}
        report["builds"] = {}

        for backend in ("systemc", "standalone"):
            executable, metrics = build_backend(
                source,
                output,
                backend,
                compiler,
                systemc_prefix,
            )

            executables[backend] = executable
            report["builds"][backend] = metrics

        report["differential"] = {}

        for case in cases:
            directory = output / "cases" / case

            traces = {}
            measurements = {}

            for backend in ("systemc", "standalone"):
                trace, metrics = simulate(
                    executables[backend],
                    backend,
                    directory,
                    TRACE_BOOTS,
                    "trace",
                    "parity",
                )

                traces[backend] = trace
                measurements[backend] = metrics

            compare_traces(
                case,
                traces["standalone"],
                traces["systemc"],
            )

            report["differential"][case] = measurements

        report["benchmarks"] = {}

        for case in cases:
            directory = output / "cases" / case

            runs = {
                "systemc": [],
                "standalone": [],
            }

            for repetition in range(BENCHMARK_REPETITIONS):
                order = (
                    ("systemc", "standalone")
                    if repetition % 2 == 0
                    else ("standalone", "systemc")
                )

                for backend in order:
                    _, metrics = simulate(
                        executables[backend],
                        backend,
                        directory,
                        BENCHMARK_BOOTS,
                        "benchmark",
                        f"benchmark_{repetition}",
                    )

                    runs[backend].append(metrics)

            summary = {}

            for backend, samples in runs.items():
                throughput = statistics.median(
                    sample["cycles_per_second"]
                    for sample in samples
                )

                summary[backend] = {
                    "median_cycles_per_second": throughput,
                    "median_simulation_seconds":
                        statistics.median(
                            sample["seconds"]
                            for sample in samples
                        ),
                    "median_commits_per_second":
                        statistics.median(
                            sample["commits_per_second"]
                            for sample in samples
                        ),
                    "maximum_peak_memory_bytes":
                        max(
                            sample["peak_memory_bytes"]
                            for sample in samples
                        ),
                    "runs": samples,
                }

                print(
                    f"BENCHMARK {case} {backend}: "
                    f"{throughput:,.0f} cycles/s"
                )

            report["benchmarks"][case] = summary

        report["status"] = "PASS"

        (output / "validation.json").write_text(
            json.dumps(report, indent=2) + "\n"
        )

        artifacts = Path(
            tempfile.mkdtemp(
                prefix="r3_009a.",
                dir=build_root,
            )
        )

        shutil.move(
            str(output),
            str(artifacts / "results"),
        )

    print()
    print("R3-009A PASS")
    print("Existing regression suites: 8/8")
    print("Firmware images verified: 5/5")
    print("Differential boot cases: 6/6")
    print("Settled cycle comparisons: 288")
    print("Native ARM64 backends: 2/2")
    print(f"Artifacts: {artifacts}")
    print(f"Report: {artifacts / 'results' / 'validation.json'}")


if __name__ == "__main__":
    import argparse
    import performance

    parser = argparse.ArgumentParser(
        description="Rosetta 3 staged validation"
    )

    mode = parser.add_mutually_exclusive_group()

    mode.add_argument(
        "--r3-010",
        action="store_true",
        help="R3-010 memory regression",
    )

    mode.add_argument(
        "--opt-001",
        action="store_true",
        help="R3-010A performance baseline",
    )

    mode.add_argument(
        "--profile-systemc",
        action="store_true",
        help="Profile simulation advancement and observation",
    )

    mode.add_argument(
        "--compiler-experiment",
        choices=performance.OPT_LEVELS,
    )

    mode.add_argument(
        "--opt-002",
        action="store_true",
        help="R3-010B structural RTL comparison",
    )
    mode.add_argument("--r3-010c",action="store_true",help=("R3-010C structural adoption," "Verilator and native ARM64 optimization"),)

    mode.add_argument("--r3-010d", nargs="?", const="all",
                      choices=("all", "precision", "native", "hybrid"),
                      help="R3-010D full campaign or profile-only correctness run")
    mode.add_argument("--r3-013", action="store_true", help="Near control flow")
    mode.add_argument("--r3-012",action="store_true",help="16-bit register stack campaign",)
    mode.add_argument("--r3-011", action="store_true", help="16-bit ModR/M MOV campaign")
    args = parser.parse_args()

    if args.r3_013:
        import validate_flow
        validate_flow.run(sys.modules[__name__])

    elif args.r3_012:
        import validate_stack

        validate_stack.run(
            sys.modules[__name__]
        )

    elif args.r3_011:
        import validate_modrm

        validate_modrm.run(
            sys.modules[__name__]
        )

    elif args.r3_010d:
        import validate_hybrid
        validate_hybrid.run(sys.modules[__name__], args.r3_010d)

    elif args.r3_010c:
        import validate_native

        validate_native.run(
            sys.modules[__name__]
        )

    elif args.opt_002:
        import validate_structural

        validate_structural.run(
            sys.modules[__name__]
        )

    elif not any(vars(args).values()):
        main()

    else:
        import validate_memory

        validate_memory.run(
            sys.modules[__name__],
            level=args.compiler_experiment or "O3",
            profiling=args.profile_systemc,
            legacy=args.r3_010,
        )
