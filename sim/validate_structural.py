#!/usr/bin/env python3

import difflib
import json
import hashlib
import os
import re
import shutil
import statistics
import subprocess
import tempfile

from pathlib import Path

import performance
import validate_memory as memory


LEVELS = {
    "systemc": "O3",
    "standalone": "O2",
}

HISTORICAL = {
    "systemc": "r3_010a.cdw4mpa_",
    "standalone": "r3_010a.wi9wpy2l",
}

CANDIDATES = {
    "gpr": "x86_retire16.sv",
    "transaction": "x86_bus16.sv",
}

LATENCIES = (1, 2, 5)

BOOTS = 100000
REPETITIONS = 5

WARNINGS = (
    "UNOPTFLAT",
    "UNOPTPUBLIC",
    "UNOPTTHREADS",
    "WIDTH",
    "LATCH",
    "MULTIDRIVEN",
)

ACTIVE_RTL = (
    "x86_alu16.sv",
    "x86_decode16.sv",
    "x86_memory_decode16.sv",
    "x86_retire16.sv",
    "x86_bus16.sv",
)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def save_json(path, data):
    path.write_text(
        json.dumps(
            data,
            indent=2,
            allow_nan=False,
        ) + "\n"
    )


def frozen_results(base, backend):
    directory = (
        base.PROJECT /
        "build" /
        HISTORICAL[backend] /
        "results"
    )

    report = json.loads(
        (directory / "validation.json").read_text()
    )

    require(
        report["status"] == "PASS",
        f"Invalid historical reference: {backend}",
    )

    require(
        report["configuration"]["optimization_level"]
        == LEVELS[backend],
        f"Historical compiler mismatch: {backend}",
    )

    require(
        report["settled_cycle_comparisons"] == 2363,
        "Incorrect historical cycle count",
    )

    require(
        report["trace_field_comparisons"] == 87431,
        "Incorrect historical field count",
    )

    return directory, report

def source_manifest(directory):
    return {
        path.name: hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
        for path in sorted(directory.iterdir())
        if path.is_file()
    }


def create_variant(base, original, root, name):
    source = root / "src"
    output = root / "results"

    shutil.copytree(original, source)
    output.mkdir()

    if name != "baseline":
        filename = CANDIDATES[name]

        candidate = (
            base.PROJECT /
            "sim" /
            "candidates" /
            name /
            filename
        )

        require(
            candidate.is_file(),
            f"Missing candidate: {candidate}",
        )

        before = (source / filename).read_text()
        after = candidate.read_text()

        require(
            before != after,
            f"Candidate has no source changes: {name}",
        )

        difference = "".join(
            difflib.unified_diff(
                before.splitlines(keepends=True),
                after.splitlines(keepends=True),
                fromfile=f"baseline/{filename}",
                tofile=f"{name}/{filename}",
            )
        )

        (output / "candidate.diff").write_text(
            difference
        )

        shutil.copy2(candidate, source / filename)

    save_json(
        output / "source_manifest.json",
        source_manifest(source),
    )

    return source, output


def diagnostics(base, source, output):
    files = [
        source / filename
        for filename in ACTIVE_RTL
    ]

    command = [
        "verilator",
        "--lint-only",
        "--top-module",
        "x86_bus16",
        "--report-unoptflat",
        "--Mdir",
        output / "lint",
    ]

    command.extend(
        f"-Wwarn-{warning}"
        for warning in WARNINGS
    )

    command.extend(files)

    text, _ = base.execute(
        command,
        output,
        output / "structural_lint.log",
    )

    require(
        "%Warning" not in text,
        "Structural lint diagnostics require review",
    )

    # Isolated generation probe. No profiling flags enter
    # the scored SystemC or standalone benchmark builds.
    probe = [
        "verilator",
        "--cc",
        "--prof-cfuncs",
        "--report-unoptflat",
        "--top-module",
        "x86_bus16",
        "--Mdir",
        output / "prof_cfuncs_probe",
        *files,
    ]

    base.execute(
        probe,
        output,
        output / "prof_cfuncs_probe.log",
    )

    return {
        "lint": "PASS",
        "warning_classes": list(WARNINGS),
        "prof_cfuncs_generation": "PASS",
    }


def run_miter(base, original, source, output):
    # Rename only the temporary reference RTL modules.
    # Generated Verilator files are never edited.

    reference_retire = (
        original / "x86_retire16.sv"
    ).read_text()

    reference_bus = (
        original / "x86_bus16.sv"
    ).read_text()

    reference_retire, count = re.subn(
        r"\bmodule\s+x86_retire16\b",
        "module x86_retire16_reference",
        reference_retire,
    )

    require(count == 1, "Reference retire rename failed")

    reference_bus, count = re.subn(
        r"\bmodule\s+x86_bus16\b",
        "module x86_bus16_reference",
        reference_bus,
    )

    require(count == 1, "Reference bus rename failed")

    reference_bus, count = re.subn(
        r"\bx86_retire16\b",
        "x86_retire16_reference",
        reference_bus,
    )

    require(count == 1, "Reference instance rename failed")

    ref_retire_path = source / "x86_retire16_reference.sv"
    ref_bus_path = source / "x86_bus16_reference.sv"

    ref_retire_path.write_text(reference_retire)
    ref_bus_path.write_text(reference_bus)

    obj = output / "obj_structural_miter"

    _, compile_seconds = base.execute(
        [
            "verilator",
            "--binary",
            "--timing",
            "--timescale-override",
            "1ns/1ps",
            "--top-module",
            "x86_structural_miter_tb",
            "--Mdir",
            obj,
            *[source / filename for filename in ACTIVE_RTL],
            ref_retire_path,
            ref_bus_path,
            source / "x86_structural_miter_tb.sv",
        ],
        output,
        output / "miter.build.log",
    )

    executable = obj / "Vx86_structural_miter_tb"

    base.native_check(executable, output)

    text, execution_seconds = base.execute(
        [executable],
        output,
        output / "miter.run.log",
    )

    match = re.search(
        r"R3-010B MITER PASS comparisons=(\d+) commits=(\d+)",
        text,
    )

    require(match is not None, "Miter PASS record missing")

    comparisons = int(match.group(1))
    commits = int(match.group(2))

    require(
        comparisons >= 100000,
        "Insufficient miter coverage",
    )

    return {
        "status": "PASS",
        "comparisons": comparisons,
        "commits": commits,
        "compilation_seconds": compile_seconds,
        "execution_seconds": execution_seconds,
    }


def inspect_generated(output, backend):
    build = output / f"build_memory_{backend}"

    generated = list(
        build.rglob("Vx86_bus16*.cpp")
    )

    require(generated, "Generated C++ sources missing")

    result = {
        "generated_cpp_files": len(generated),
        "generated_cpp_bytes": 0,
        "wide_512_assignment_helpers": 0,
        "wide_512_select_helpers": 0,
        "sequential_function_definitions": 0,
    }

    for path in generated:
        contents = path.read_text(errors="replace")

        result["generated_cpp_bytes"] += (
            path.stat().st_size
        )

        result["wide_512_assignment_helpers"] += len(
            re.findall(
                r"VL_ASSIGN\w*\(\s*512\s*,",
                contents,
            )
        )

        result["wide_512_select_helpers"] += len(
            re.findall(
                r"VL_ASSIGNSEL_\w+\(\s*512\s*,",
                contents,
            )
        )

        result["sequential_function_definitions"] += len(
            re.findall(
                r"void\s+\w*___nba_sequent\w*\([^;]*?\)\s*\{",
                contents,
            )
        )

    return result


def build_variant(
    base,
    original,
    source,
    output,
    name,
    compiler,
    prefix,
):
    report = {
        "name": name,
        "diagnostics": diagnostics(base, source, output),
        "regressions": {},
        "builds": {},
        "generated": {},
    }

    images = base.assemble_firmware(source, output)

    images.update(
        memory.assemble_new_images(base, source, output)
    )

    require(len(images) == 9, "Incorrect firmware case count")

    report["regressions"] = base.regressions(
        source,
        output,
    )

    report["regressions"]["x86_memory16_tb"] = (
        memory.rtl_regression(base, source, output)
    )

    require(
        len(report["regressions"]) == 9,
        "Missing processor regression suite",
    )

    if name != "baseline":
        report["miter"] = run_miter(
            base,
            original,
            source,
            output,
        )

    executables = {}

    for backend, level in LEVELS.items():
        executable, details = memory.build_backend(
            base,
            source,
            output,
            backend,
            compiler,
            prefix,
            level,
            False,
        )

        executables[backend] = executable

        report["builds"][backend] = details

        report["generated"][backend] = (
            inspect_generated(output, backend)
        )

    for case, image in images.items():
        directory = output / "cases" / case

        directory.mkdir(
            parents=True,
            exist_ok=True,
        )

        (directory / "firmware.bin").write_bytes(image)

    save_json(output / "build_report.json", report)

    return {
        "name": name,
        "source": source,
        "output": output,
        "executables": executables,
        "images": images,
        "report": report,
    }


def validate_variant(base, variant, frozen, baseline=None):
    output = variant["output"]

    cycles = 0
    fields = 0

    cases = []

    for case in variant["images"]:
        for latency in LATENCIES:
            cases.append(
                (
                    case,
                    latency,
                    "trace",
                    2,
                    f"latency_{latency}",
                )
            )

    cases.append(
        (
            "memory_reload",
            5,
            "cancel",
            1,
            "cancel_store",
        )
    )

    for case, latency, mode, boots, label in cases:
        directory = output / "cases" / case

        traces = {}
        metrics = {}

        for backend in LEVELS:
            trace, values = memory.run_backend(
                base,
                variant["executables"][backend],
                backend,
                directory,
                mode,
                latency,
                boots,
                memory.RAM_SIZE,
                label,
                False,
            )

            traces[backend] = trace
            metrics[backend] = values

            archived = (
                frozen[backend] /
                "cases" /
                case /
                f"{backend}.{label}.csv"
            )

            require(
                archived.is_file(),
                f"Missing frozen trace: {archived}",
            )

            memory.compare_traces(
                archived,
                trace,
                f"{variant['name']}/historical/"
                f"{backend}/{case}/{label}",
            )

            if baseline is not None:
                reference = (
                    baseline["output"] /
                    "cases" /
                    case /
                    f"{backend}.{label}.csv"
                )

                memory.compare_traces(
                    reference,
                    trace,
                    f"{variant['name']}/baseline/"
                    f"{backend}/{case}/{label}",
                )

        rows = memory.compare_traces(
            traces["standalone"],
            traces["systemc"],
            f"{variant['name']}/{case}/{label}",
        )

        if mode == "cancel":
            for values in metrics.values():
                memory.validate_cancellation(rows, values)
        else:
            memory.verify_samples(
                base,
                case,
                rows,
                boots,
                latency,
            )

        cycles += len(rows)
        fields += len(rows) * len(rows[0])

    require(
        cycles == 2363,
        f"Cycle count changed: {cycles}",
    )

    require(
        fields == 87431,
        f"Trace field count changed: {fields}",
    )

    result = {
        "status": "PASS",
        "firmware_images": 8,
        "firmware_cases": 9,
        "latency_configurations": 3,
        "cancellation": "PASS",
        "settled_cycles": cycles,
        "trace_fields": fields,
        "historical_backend_comparisons": 2,
        "fresh_baseline_comparisons":
            2 if baseline is not None else 0,
    }

    save_json(
        output / "equivalence.json",
        result,
    )

    return result


def benchmark_once(
    base,
    variant,
    backend,
    case,
    latency,
    repetition,
):
    directory = variant["output"] / "cases" / case

    _, metrics = memory.run_backend(
        base,
        variant["executables"][backend],
        backend,
        directory,
        "benchmark",
        latency,
        BOOTS,
        memory.RAM_SIZE,
        f"structural_{latency}_{repetition}",
        False,
    )

    counters = metrics["opt001"]

    performance.verify_benchmark(
        counters,
        case,
        latency,
        BOOTS,
    )

    require(
        metrics["writes"] == BOOTS,
        "Unexpected memory write count",
    )

    require(
        metrics["faults"] == 0 and
        metrics["cancelled"] == 0,
        "Benchmark fault or cancellation detected",
    )

    return metrics


def benchmark_variants(base, variants, destination):
    results = {}

    for case in ("memory_rom", "memory_reload"):
        for latency in LATENCIES:
            workload = f"{case}/latency_{latency}"

            runs = {
                variant["name"]: {
                    backend: []
                    for backend in LEVELS
                }
                for variant in variants
            }

            for repetition in range(REPETITIONS):
                offset = repetition % len(variants)

                order = variants[offset:] + variants[:offset]

                backends = list(LEVELS)

                if repetition % 2:
                    backends.reverse()
                    order = list(reversed(order))

                for variant in order:
                    for backend in backends:
                        metrics = benchmark_once(
                            base,
                            variant,
                            backend,
                            case,
                            latency,
                            repetition,
                        )

                        runs[variant["name"]][backend].append(
                            metrics
                        )

            results[workload] = {}

            for variant in variants:
                name = variant["name"]
                results[workload][name] = {}

                for backend in LEVELS:
                    samples = runs[name][backend]

                    summary = performance.summarize(
                        [
                            sample["opt001"]
                            for sample in samples
                        ]
                    )

                    results[workload][name][backend] = {
                        "summary": summary,
                        "raw": samples,
                    }

                    ips = summary[
                        "commits_per_second"
                    ]["median"]

                    print(
                        f"BENCHMARK {workload} "
                        f"{name} {backend}: "
                        f"{ips:,.0f} instructions/s"
                    )

            save_json(
                destination / "benchmarks.json",
                results,
            )

    return results


def relative_change(reference, candidate):
    if reference == 0:
        return None

    return 100.0 * (
        candidate - reference
    ) / reference


def compare_performance(benchmarks):
    comparison = {}

    metric_names = (
        "commits_per_second",
        "cycles_per_second",
        "transactions_per_second",
        "cpu_ns_per_commit",
        "peak_rss_bytes",
        "wall_seconds",
        "active_cycles",
        "stalled_cycles",
        "halted_cycles",
        "guest_bytes_per_second",
    )

    for workload, variants in benchmarks.items():
        comparison[workload] = {}

        for name, backends in variants.items():
            if name == "baseline":
                continue

            comparison[workload][name] = {}

            for backend, candidate in backends.items():
                reference = variants[
                    "baseline"
                ][backend]

                metrics = {}

                for metric in metric_names:
                    before = reference["summary"][metric]
                    after = candidate["summary"][metric]

                    if before is None or after is None:
                        continue

                    reference_value = before["median"]
                    candidate_value = after["median"]

                    metrics[metric] = {
                        "baseline": reference_value,
                        "candidate": candidate_value,
                        "absolute_change":
                            candidate_value - reference_value,
                        "relative_change_percent":
                            relative_change(
                                reference_value,
                                candidate_value,
                            ),
                        "baseline_mad":
                            before["median_absolute_deviation"],
                        "candidate_mad":
                            after["median_absolute_deviation"],
                    }

                paired_changes = []

                for old, new in zip(
                    reference["raw"],
                    candidate["raw"],
                ):
                    paired_changes.append(
                        relative_change(
                            old["opt001"]["commits_per_second"],
                            new["opt001"]["commits_per_second"],
                        )
                    )

                metrics["paired_instruction_changes"] = {
                    "percent": paired_changes,
                    "median_percent":
                        statistics.median(paired_changes),
                    "positive_repetitions": sum(
                        value > 0
                        for value in paired_changes
                    ),
                }

                comparison[workload][name][backend] = metrics

    return comparison


def compare_builds(variants):
    baseline = variants[0]["report"]["builds"]

    comparison = {}

    for variant in variants[1:]:
        name = variant["name"]
        comparison[name] = {}

        for backend in LEVELS:
            current = variant["report"]["builds"][backend]

            result = {}

            for field in (
                "compilation_wall_seconds",
                "executable_bytes",
            ):
                before = baseline[backend][field]
                after = current[field]

                result[field] = {
                    "baseline": before,
                    "candidate": after,
                    "absolute_change": after - before,
                    "relative_change_percent":
                        relative_change(before, after),
                }

            comparison[name][backend] = result

    return comparison


def run(base):
    compiler, prefix = base.check_environment()

    artifact_root = base.PROJECT / "build"
    artifact_root.mkdir(exist_ok=True)

    frozen = {}
    historical = {}

    for backend in LEVELS:
        directory, report = frozen_results(
            base,
            backend,
        )

        frozen[backend] = directory

        historical[backend] = {
            "directory": str(directory),
            "build": report["builds"][backend],
            "peak_instructions_per_second": max(
                item[backend]["median_commits_per_second"]
                for item in report["benchmarks"].values()
            ),
        }

    with tempfile.TemporaryDirectory(
        prefix="r3-010b.",
        dir="/tmp",
    ) as temporary:
        stage = Path(temporary)

        original = stage / "original"
        original.mkdir()

        base.copy_sources(original)
        memory.install_sources(base, original)

        shutil.copy2(
            base.PROJECT /
            "tb" /
            "x86_structural_miter_tb.sv",
            original / "x86_structural_miter_tb.sv",
        )

        campaign = stage / "campaign"
        campaign.mkdir()

        save_json(
            campaign / "baseline_manifest.json",
            source_manifest(original),
        )

        variants = []

        for name in ("baseline", "gpr", "transaction"):
            root = campaign / name
            root.mkdir()

            source, output = create_variant(
                base,
                original,
                root,
                name,
            )

            variant = build_variant(
                base,
                original,
                source,
                output,
                name,
                compiler,
                prefix,
            )

            variant["equivalence"] = validate_variant(
                base,
                variant,
                frozen,
                variants[0] if variants else None,
            )

            variants.append(variant)

        benchmarks = benchmark_variants(
            base,
            variants,
            campaign,
        )

        comparisons = compare_performance(
            benchmarks
        )

        build_comparisons = compare_builds(
            variants
        )

        save_json(
            campaign / "performance_delta.json",
            comparisons,
        )

        save_json(
            campaign / "build_delta.json",
            build_comparisons,
        )

        report = {
            "milestone": "R3-010B",
            "doctrine": "R3-PFAD",
            "optimization": "OPT-002",
            "status": "VALIDATION_PASS",
            "adoption": "PENDING_PERFORMANCE_REVIEW",
            "host": performance.host_configuration(
                compiler
            ),
            "historical": historical,
            "compiler_levels": LEVELS,
            "repetitions": REPETITIONS,
            "boots": BOOTS,
            "latencies": LATENCIES,
            "variants": {
                variant["name"]: {
                    "build": variant["report"],
                    "equivalence":
                        variant["equivalence"],
                }
                for variant in variants
            },
            "performance_delta": comparisons,
            "build_delta": build_comparisons,
        }

        save_json(
            campaign / "validation.json",
            report,
        )

        artifacts = Path(
            tempfile.mkdtemp(
                prefix="r3_010b.",
                dir=artifact_root,
            )
        )

        shutil.move(
            str(campaign),
            str(artifacts / "results"),
        )

    print()
    print("R3-010B STRUCTURAL VALIDATION PASS")
    print("Original RTL preserved")
    print("Candidate A: GPR representation")
    print("Candidate B: transaction metadata")
    print("Historical traces compared")
    print("Fresh baseline traces compared")
    print("Architectural equivalence tests completed")
    print("Performance adoption pending review")
    print(f"Artifacts: {artifacts}")
