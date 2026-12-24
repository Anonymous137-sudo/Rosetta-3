

#!/usr/bin/env python3

import csv
import json
import os
import shutil
import statistics
import tempfile

from pathlib import Path

import performance


NEW_RTL = [
    "x86_memory_decode16.sv",
    "x86_retire16.sv",
    "x86_bus16.sv",
]

NEW_SIM = [
    "performance.hpp",
    "physical_memory.hpp",
    "memory_sim.hpp",
    "memory_systemc.cpp",
    "memory_standalone.cpp",
]

NEW_IMAGES = {
    "memory_rom":
        "a10102050100a30302a10102f4909090",

    "memory_reload":
        "b8efbea30103b80000a10103f4909090",

    "memory_limit":
        "a1fffff4909090909090909090909090",
}

RAM_SIZE = 1024 * 1024

LATENCIES = [1, 2, 5]

TRACE_BOOTS = 2

BENCHMARK_BOOTS = 100000
BENCHMARK_REPETITIONS = 5

GPRS = [
    "rax", "rcx", "rdx", "rbx",
    "rsp", "rbp", "rsi", "rdi",
]


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def install_sources(base, source):
    for filename in NEW_RTL:
        shutil.copy2(
            base.PROJECT / "rtl" / filename,
            source / filename,
        )

    for filename in NEW_SIM:
        shutil.copy2(
            base.PROJECT / "sim" / filename,
            source / filename,
        )

    shutil.copy2(
        base.PROJECT / "tb" / "x86_memory16_tb.sv",
        source / "x86_memory16_tb.sv",
    )

    shutil.copy2(
        base.PROJECT / "sim" / "CMakeMemory.txt",
        source / "CMakeLists.txt",
    )


def assemble_new_images(base, source, output):
    images = {}

    for name, expected in NEW_IMAGES.items():
        asm = source / f"{name}.asm"
        binary = output / f"{name}.bin"

        shutil.copy2(
            base.PROJECT / "firmware" / f"{name}.asm",
            asm,
        )

        base.execute(
            ["nasm", "-f", "bin", asm, "-o", binary],
            output,
        )

        data = binary.read_bytes()

        check(
            data.hex() == expected,
            f"Firmware mismatch in {name}\n"
            f"Expected {expected}\n"
            f"Actual   {data.hex()}",
        )

        base.save_hex(
            output / f"{name}.hex",
            data,
        )

        images[name] = data

        print(f"FIRMWARE PASS {name}: {len(data)} bytes")

    return images


def rtl_regression(base, source, output):
    obj = output / "obj_x86_memory16_tb"

    files = [
        "x86_alu16.sv",
        "x86_decode16.sv",
        *NEW_RTL,
        "x86_memory16_tb.sv",
    ]

    _, compile_time = base.execute(
        [
            "verilator",
            "--binary",
            "--timing",
            "--timescale-override",
            "1ns/1ps",
            "--top-module",
            "x86_memory16_tb",
            "--Mdir",
            obj,
            *[source / name for name in files],
        ],
        output,
        output / "memory_rtl.build.log",
    )

    executable = obj / "Vx86_memory16_tb"

    base.native_check(executable, output)

    text, run_time = base.execute(
        [executable],
        output,
        output / "memory_rtl.run.log",
    )

    check(
        "R3-010 RTL PASS" in text,
        "R3-010 RTL test failed",
    )

    print("REGRESSION PASS x86_memory16_tb")

    return {
        "compilation_wall_seconds": compile_time,
        "execution_wall_seconds": run_time,
    }


def build_backend(base, source, output, backend, compiler, prefix, level, profiling):
    directory = output / f"build_memory_{backend}"

    _, configure_time = base.execute(
        [
            "cmake",
            "-S",
            source,
            "-B",
            directory,
            "-DCMAKE_BUILD_TYPE=Release",
            "-DCMAKE_OSX_ARCHITECTURES=arm64",
            f"-DCMAKE_CXX_COMPILER={compiler}",
            f"-DCMAKE_PREFIX_PATH={prefix}",
            f"-DR3_BACKEND={backend}",
            f"-DR3_OPT_LEVEL={level}",
            "-DR3_PROFILE_TIMING=" + ("ON" if profiling else "OFF"),
        ],
        output,
        output / f"{backend}.configure.log",
    )

    _, build_time = base.execute(
        [
            "cmake",
            "--build",
            directory,
            "--parallel",
            str(os.cpu_count() or 1),
            "--verbose",
        ],
        output,
        output / f"{backend}.build.log",
    )

    executable = directory / f"r3_memory_{backend}"

    base.native_check(executable, output)

    headers = list(directory.rglob("Vx86_bus16.h"))

    check(
        len(headers) == 1,
        f"{backend}: unexpected generated header count",
    )

    header = headers[0].read_text()

    is_systemc = (
        "sc_module" in header or
        "SC_MODULE(" in header
    )

    check(
        is_systemc == (backend == "systemc"),
        f"Incorrect backend generated for {backend}",
    )

    dependencies, _ = base.execute(
        ["/usr/bin/otool", "-L", executable],
        output,
    )

    (output / f"{backend}.dependencies.txt").write_text(
        dependencies
    )

    print(f"NATIVE MEMORY BUILD PASS {backend}")

    return executable, {
        **performance.build_details(directory, executable, level, profiling),
        "configure_seconds": configure_time,
        "build_seconds": build_time,
        "compilation_wall_seconds":
            configure_time + build_time,
    }


def run_backend(
    base,
    executable,
    backend,
    directory,
    mode,
    latency,
    boots,
    ram_size,
    label,
    profiling,
):
    trace = directory / f"{backend}.{label}.csv"

    text, walltime = base.execute(
        [
            executable,
            mode,
            directory / "firmware.bin",
            trace,
            str(latency),
            str(boots),
            str(ram_size),
        ],
        directory,
        directory / f"{backend}.{label}.log",
    )

    check(
        "R3_MEMORY_UNIT_PASS" in text,
        f"Memory unit checks failed in {backend}",
    )

    lines = [
        line
        for line in text.splitlines()
        if line.startswith("R3_MEMORY_METRICS ")
    ]

    check(
        len(lines) == 1,
        f"Missing memory metrics for {backend}",
    )

    values = dict(
        entry.split("=", 1)
        for entry in lines[0].split()[1:]
    )

    check(
        values.pop("backend") == backend,
        "Incorrect backend identity",
    )

    integral = {
        "cycles",
        "active_cycles",
        "reset_cycles",
        "commits",
        "accepted",
        "completed",
        "writes",
        "faults",
        "cancelled",
        "peak_memory_bytes",
    }

    metrics = {
        key: int(value) if key in integral else float(value)
        for key, value in values.items()
    }

    metrics["process_wall_seconds"] = walltime
    metrics["opt001"] = performance.parse_opt_metrics(
        text, backend, metrics, profiling
    )

    check(
        metrics["accepted"] ==
        metrics["completed"] + metrics["cancelled"],
        "Unbalanced transaction accounting",
    )

    return trace, metrics


def read_trace(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def compare_traces(first, second, label):
    a = read_trace(first)
    b = read_trace(second)

    check(
        len(a) == len(b) and len(a) > 0,
        f"{label}: trace length mismatch",
    )

    for index, (left, right) in enumerate(zip(a, b)):
        check(
            left.keys() == right.keys(),
            f"{label}: trace column mismatch",
        )

        for field in left:
            if left[field] != right[field]:
                raise RuntimeError(
                    f"R3-010 differential mismatch\n"
                    f"Case: {label}\n"
                    f"Sample: {index}\n"
                    f"Field: {field}\n"
                    f"Standalone: {left[field]}\n"
                    f"SystemC: {right[field]}"
                )

    print(
        f"DIFFERENTIAL PASS {label}: {len(a)} samples"
    )

    return a


def expected_case(base, case):
    if case in base.EXPECTED_TERMINAL:
        legacy = base.EXPECTED_TERMINAL[case]

        return {
            "gpr": legacy["gpr"],
            "flags": legacy["flags"],
            "eip": legacy["eip"],
            "commits": legacy["commits"],
            "writes": 0,
            "unsupported": int(case == "unsupported"),
            "data_fault": 0,
            "segment_fault": 0,
        }

    cases = {
        "memory_rom": {
            "gpr": [0x7FFF] + [0] * 7,
            "flags": 0x0896,
            "eip": 0xFFFD,
            "commits": 5,
            "writes": 1,
            "data_fault": 0,
            "segment_fault": 0,
        },
        "memory_reload": {
            "gpr": [0xBEEF] + [0] * 7,
            "flags": 0x0002,
            "eip": 0xFFFD,
            "commits": 5,
            "writes": 1,
            "data_fault": 0,
            "segment_fault": 0,
        },
        "memory_limit": {
            "gpr": [0] * 8,
            "flags": 0x0002,
            "eip": 0xFFF0,
            "commits": 0,
            "writes": 0,
            "data_fault": 0,
            "segment_fault": 1,
        },
    }

    result = dict(cases[case])
    result["unsupported"] = 0

    return result


def verify_samples(base, case, rows, boots, latency):
    expected = expected_case(base, case)

    for boot in range(boots):
        samples = [
            row for row in rows
            if int(row["boot"]) == boot
        ]

        check(samples, f"{case}: missing boot {boot}")

        initial = samples[0]
        terminal = samples[-1]

        check(
            int(initial["reset"]) == 1 and
            int(initial["eip"], 16) == 0xFFF0 and
            int(initial["fetch"], 16) == 0xFFFFFFF0 and
            int(initial["flags"], 16) == 2,
            f"{case}: reset state mismatch",
        )

        commits = [
            row for row in samples
            if int(row["commit"]) == 1
        ]

        check(
            len(commits) == expected["commits"],
            f"{case}: incorrect commit count",
        )

        for index, row in enumerate(samples):
            check(
                int(row["cycle"]) == index,
                f"{case}: incorrect cycle numbering",
            )

            check(
                int(row["cs"], 16) == 0xF000 and
                int(row["cs_base"], 16) == 0xFFFF0000 and
                int(row["ds"], 16) == 0 and
                int(row["ds_base"], 16) == 0,
                f"{case}: segment-state mismatch",
            )

            check(
                int(row["fetch"], 16) ==
                0xFFFF0000 + int(row["eip"], 16),
                f"{case}: incorrect fetch address",
            )

            check(
                int(row["fetch_fault"]) == 0,
                f"{case}: unexpected fetch fault",
            )

            if index > 0 and int(row["commit"]) == 0:
                previous = samples[index - 1]

                for field in [
                    *GPRS, "flags", "eip",
                    "cs", "cs_base", "ds", "ds_base",
                ]:
                    check(
                        row[field] == previous[field],
                        f"{case}: uncommitted mutation in {field}",
                    )

        actual_gpr = [
            int(terminal[field], 16)
            for field in GPRS
        ]

        check(
            actual_gpr == expected["gpr"],
            f"{case}: incorrect final registers",
        )

        for field in [
            "flags",
            "eip",
            "unsupported",
            "data_fault",
            "segment_fault",
        ]:
            check(
                int(terminal[field], 16) == expected[field],
                f"{case}: incorrect terminal {field}",
            )

        stopped_by_fault = (
            expected["unsupported"] or
            expected["data_fault"] or
            expected["segment_fault"]
        )

        check(
            int(terminal["halted"]) == int(not stopped_by_fault),
            f"{case}: unexpected HLT state",
        )

        check(
            int(terminal["writes"]) -
            int(initial["writes"]) == expected["writes"],
            f"{case}: incorrect number of RAM writes",
        )

        if case == "memory_rom":
            check(
                int(terminal["ram203"], 16) == 0x00 and
                int(terminal["ram204"], 16) == 0x80,
                "Incorrect arithmetic store",
            )

            expected_commits = [
                (0x7FFF, 0x0002, 0xFFF3),
                (0x8000, 0x0896, 0xFFF6),
                (0x8000, 0x0896, 0xFFF9),
                (0x7FFF, 0x0896, 0xFFFC),
                (0x7FFF, 0x0896, 0xFFFD),
            ]

            for row, state in zip(commits, expected_commits):
                actual = (
                    int(row["rax"], 16),
                    int(row["flags"], 16),
                    int(row["eip"], 16),
                )

                check(
                    actual == state,
                    f"Incorrect memory commit: {actual}",
                )

        if case == "memory_reload":
            check(
                int(terminal["ram301"], 16) == 0xEF and
                int(terminal["ram302"], 16) == 0xBE,
                "Incorrect reloaded store bytes",
            )

        if case == "unsupported":
            check(
                int(terminal["unsupported_byte"], 16) == 0x90,
                "Incorrect unsupported opcode",
            )

        if case in ("memory_rom", "memory_reload"):
            transactions = (
                16 if case == "memory_rom" else 15
            )

            register_execution_cycles = (
                2 if case == "memory_rom" else 3
            )

            expected_cycles = (
                1 +
                transactions * (latency + 1) +
                register_execution_cycles
            )

            check(
                len(samples) == expected_cycles,
                f"{case}: expected {expected_cycles} cycles, "
                f"observed {len(samples)}",
            )

            check(
                int(terminal["completed"]) -
                int(initial["completed"]) == transactions,
                f"{case}: unexpected transaction count",
            )


def validate_cancellation(rows, metrics):
    resets = [
        sample
        for sample in rows
        if int(sample["reset"]) == 1
    ]

    check(
        len(resets) == 2,
        "Expected initial reset and store cancellation reset",
    )

    cancelled = resets[1]

    check(
        int(cancelled["ram301"], 16) == 0 and
        int(cancelled["ram302"], 16) == 0,
        "Cancelled store modified RAM",
    )

    check(
        int(cancelled["commit"]) == 0 and
        int(cancelled["pending"]) == 0 and
        int(cancelled["eip"], 16) == 0xFFF0,
        "Outstanding transaction survived reset",
    )

    check(
        metrics["cancelled"] == 1 and
        metrics["writes"] == 1 and
        metrics["commits"] == 6,
        "Incorrect cancellation accounting",
    )

    terminal = rows[-1]

    check(
        int(terminal["rax"], 16) == 0xBEEF and
        int(terminal["halted"]) == 1,
        "Processor did not recover after cancellation",
    )


def run(base, *, level="O3", profiling=False, legacy=False):
    compiler, prefix = base.check_environment()
    repetitions = 3 if profiling or legacy else BENCHMARK_REPETITIONS
    milestone = "R3-010" if legacy else "R3-010A"

    build_root = base.PROJECT / "build"
    build_root.mkdir(exist_ok=True)

    with tempfile.TemporaryDirectory(
        prefix=milestone.lower() + ".",
        dir="/tmp",
    ) as temporary:
        stage = Path(temporary)

        source = stage / "src"
        output = stage / "out"

        source.mkdir()
        output.mkdir()

        base.copy_sources(source)

        install_sources(base, source)

        images = base.assemble_firmware(source, output)
        images.update(
            assemble_new_images(base, source, output)
        )

        report = {
            "milestone": milestone,
            "host": performance.host_configuration(compiler),
            "configuration": {
                "instrumentation": "OPT-001",
                "optimization_level": level,
                "detailed_timing": profiling,
                "benchmark_boots": BENCHMARK_BOOTS,
                "benchmark_repetitions": repetitions,
                "latencies": LATENCIES,
                "verilator_generation": ["--sc", "--cc"],
                "rtl_threads": 1,
                "waveform_generation": False,
                "coverage": False,
            },
            "ram_size": RAM_SIZE,
            "latencies": LATENCIES,
            "regressions": base.regressions(source, output),
            "builds": {},
            "differential": {},
            "benchmarks": {},
        }

        report["regressions"]["x86_memory16_tb"] = (
            rtl_regression(base, source, output)
        )

        executables = {}

        for backend in ("systemc", "standalone"):
            executable, build_metrics = build_backend(
                base,
                source,
                output,
                backend,
                compiler,
                prefix,
                level,
                profiling,
            )

            executables[backend] = executable
            report["builds"][backend] = build_metrics

        comparisons = 0
        compared_fields = 0

        for case, data in images.items():
            directory = output / "cases" / case

            directory.mkdir(
                parents=True,
                exist_ok=True,
            )

            (directory / "firmware.bin").write_bytes(data)

            for latency in LATENCIES:
                label = f"latency_{latency}"

                traces = {}
                measurements = {}

                for backend in ("systemc", "standalone"):
                    trace, metrics = run_backend(
                        base,
                        executables[backend],
                        backend,
                        directory,
                        "trace",
                        latency,
                        TRACE_BOOTS,
                        RAM_SIZE,
                        label,
                        profiling,
                    )

                    traces[backend] = trace
                    measurements[backend] = metrics

                rows = compare_traces(
                    traces["standalone"],
                    traces["systemc"],
                    f"{case}/{label}",
                )

                verify_samples(
                    base,
                    case,
                    rows,
                    TRACE_BOOTS,
                    latency,
                )

                comparisons += len(rows)
                compared_fields += len(rows) * len(rows[0])

                report["differential"][f"{case}/{label}"] = {
                    "samples": len(rows),
                    "measurements": measurements,
                }

        directory = output / "cases" / "memory_reload"

        traces = {}
        cancellation_metrics = {}

        for backend in ("systemc", "standalone"):
            trace, metrics = run_backend(
                base,
                executables[backend],
                backend,
                directory,
                "cancel",
                5,
                1,
                RAM_SIZE,
                "cancel_store",
                profiling,
            )

            traces[backend] = trace
            cancellation_metrics[backend] = metrics

        rows = compare_traces(
            traces["standalone"],
            traces["systemc"],
            "reset_during_store",
        )

        for metrics in cancellation_metrics.values():
            validate_cancellation(rows, metrics)

        comparisons += len(rows)
        compared_fields += len(rows) * len(rows[0])

        report["cancellation"] = cancellation_metrics

        for case in ("memory_rom", "memory_reload"):
            directory = output / "cases" / case

            for latency in LATENCIES:
                runs = {
                    "systemc": [],
                    "standalone": [],
                }

                for repetition in range(repetitions):
                    order = (
                        ("systemc", "standalone")
                        if repetition % 2 == 0
                        else ("standalone", "systemc")
                    )

                    for backend in order:
                        _, metrics = run_backend(
                            base,
                            executables[backend],
                            backend,
                            directory,
                            "benchmark",
                            latency,
                            BENCHMARK_BOOTS,
                            RAM_SIZE,
                            f"bench_{latency}_{repetition}",
                            profiling,
                        )

                        transaction_count = (
                            16 if case == "memory_rom" else 15
                        )

                        execution_cycles = (
                            2 if case == "memory_rom" else 3
                        )

                        cycles_per_boot = (
                            1 +
                            transaction_count * (latency + 1) +
                            execution_cycles
                        )

                        check(
                            metrics["cycles"] ==
                            BENCHMARK_BOOTS * cycles_per_boot,
                            "Benchmark cycle mismatch",
                        )

                        check(
                            metrics["commits"] ==
                            BENCHMARK_BOOTS * 5,
                            "Benchmark commit mismatch",
                        )

                        check(
                            metrics["writes"] ==
                            BENCHMARK_BOOTS,
                            "Benchmark store mismatch",
                        )

                        check(
                            metrics["completed"] ==
                            BENCHMARK_BOOTS * transaction_count,
                            "Benchmark transaction mismatch",
                        )

                        check(
                            metrics["faults"] == 0 and
                            metrics["cancelled"] == 0,
                            "Unexpected benchmark memory fault",
                        )

                        performance.verify_benchmark(
                            metrics["opt001"], case, latency, BENCHMARK_BOOTS
                        )
                        runs[backend].append(metrics)

                summary = {}

                for backend, samples in runs.items():
                    summary[backend] = {
                        "runs": samples,

                        "median_cycles_per_second":
                            statistics.median(
                                sample["cycles_per_second"]
                                for sample in samples
                            ),

                        "median_active_cycles_per_second":
                            statistics.median(
                                sample["active_cycles_per_second"]
                                for sample in samples
                            ),

                        "median_commits_per_second":
                            statistics.median(
                                sample["commits_per_second"]
                                for sample in samples
                            ),

                        "median_transactions_per_second":
                            statistics.median(
                                sample["transactions_per_second"]
                                for sample in samples
                            ),

                        "median_simulation_seconds":
                            statistics.median(
                                sample["seconds"]
                                for sample in samples
                            ),

                        "median_process_wall_seconds":
                            statistics.median(
                                sample["process_wall_seconds"]
                                for sample in samples
                            ),

                        "maximum_peak_memory_bytes":
                            max(
                                sample["peak_memory_bytes"]
                                for sample in samples
                            ),
                    }

                    print(
                        f"BENCHMARK {case} "
                        f"latency={latency} "
                        f"{backend} "
                        f"{summary[backend]['median_cycles_per_second']:,.0f}"
                            f" cycles/s, "
                            f"{summary[backend]['median_commits_per_second']:,.0f}"
                            f" retired instructions/s"
                    )

                report["benchmarks"][
                    f"{case}/latency_{latency}"
                ] = summary

        report["settled_cycle_comparisons"] = comparisons
        report["trace_field_comparisons"] = compared_fields
        performance.write_report(report, output)
        report["status"] = "PASS"

        (output / "validation.json").write_text(
            json.dumps(report, indent=2) + "\n"
        )

        artifacts = Path(
            tempfile.mkdtemp(
                prefix="r3_010." if legacy else "r3_010a.",
                dir=build_root,
            )
        )

        shutil.move(
            str(output),
            str(artifacts / "results"),
        )

    print()
    print(f"{milestone} PASS")
    print("Legacy regressions: 8/8")
    print("Memory RTL regression: PASS")
    print("Firmware images: 8/8")
    print("Differential firmware cases: 9/9")
    print("Memory latency configurations: 3/3")
    print("Outstanding store cancellation: PASS")
    print(f"Settled cycle comparisons: {comparisons}")
    print(f"Trace field comparisons: {compared_fields}")
    print(f"Artifacts: {artifacts}")
    print(f"Performance: {artifacts / 'results' / 'performance.json'}")
