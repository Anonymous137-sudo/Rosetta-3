#!/usr/bin/env python3

"""
ROSETTA 3
R3-010C

Structural adoption, Verilator optimization,
native ARM64 compilation and independent PGO evaluation.
"""

import hashlib
import json
import math
import os
import re
import shlex
import shutil
import statistics
import subprocess
import tempfile

from pathlib import Path

import performance
import validate_memory as memory
import validate_structural as structural


REFERENCE = "r3_010b.s2erpm2e"

BACKENDS = ("systemc", "standalone")

BASE_LEVELS = {
    "systemc": "O3",
    "standalone": "O2",
}

LATENCIES = (1, 2, 5)

WORKLOADS = (
    "memory_rom",
    "memory_reload",
)

SCREEN_BOOTS = 20000
SCREEN_REPETITIONS = 3

FINAL_BOOTS = 100000
FINAL_REPETITIONS = 7

WARMUP_BOOTS = 5000
TRAINING_BOOTS = 20000

TRAINING_HEX = (
    "b85713a30104a1010435ff00f4909090"
)

VERILATOR_OPTIONS = {
    "default": [],
    "v_o3": ["-O3"],
    "v_inline": [
        "--inline-cfuncs",
        "200",
    ],
    "v_split": [
        "--output-split",
        "5000",
        "--output-split-cfuncs",
        "500",
    ],
}

NATIVE_OPTIONS = {
    "O2": ("O2", []),
    "O3": ("O3", []),
    "Os": ("Os", []),
    "Oz": ("Oz", []),
    "LTO": ("O3", ["-flto"]),
    "ThinLTO": ("O3", ["-flto=thin"]),
    "M4": ("O3", ["-mcpu=apple-m4"]),
}

STRUCTURES = {
    "original": (),
    "gpr": ("gpr",),
    "transaction": ("transaction",),
    "combined": ("gpr", "transaction"),
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def save(path, value):
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    path.write_text(
        json.dumps(
            value,
            indent=2,
            allow_nan=False,
        ) + "\n"
    )


def digest(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def geometric_mean(values):
    require(bool(values), "Empty geometric mean")

    require(
        all(value > 0 for value in values),
        "Invalid throughput ratio",
    )

    return math.exp(
        statistics.mean(
            math.log(value)
            for value in values
        )
    )


def relative(before, after):
    if before == 0:
        return None

    return 100.0 * (after / before - 1.0)


def configuration(
    name,
    structure="original",
    verilator="default",
    native="reference",
):
    if native == "reference":
        levels = dict(BASE_LEVELS)

        extra = {
            backend: []
            for backend in BACKENDS
        }

    elif native == "PGO":
        levels = {
            backend: "O3"
            for backend in BACKENDS
        }

        extra = {
            backend: []
            for backend in BACKENDS
        }

    else:
        level, flags = NATIVE_OPTIONS[native]

        levels = {
            backend: level
            for backend in BACKENDS
        }

        extra = {
            backend: list(flags)
            for backend in BACKENDS
        }

    return {
        "name": name,
        "structure": structure,
        "verilator": verilator,
        "native": native,
        "levels": levels,
        "extra": extra,
    }
def resolve_macos_sdk():
    result = subprocess.run(
        [
            "/usr/bin/xcrun",
            "--sdk",
            "macosx",
            "--show-sdk-path",
        ],
        capture_output=True,
        text=True,
    )

    require(
        result.returncode == 0,
        "Unable to resolve the active macOS SDK\n"
        + result.stderr,
    )

    value = result.stdout.strip()

    require(
        bool(value),
        "xcrun returned an empty macOS SDK path",
    )

    sdk = Path(value).resolve()

    require(
        sdk.is_dir(),
        f"macOS SDK directory does not exist: {sdk}",
    )

    require(
        (sdk / "usr" / "lib" / "libc++.tbd").is_file(),
        f"Missing libc++ SDK interface: {sdk}",
    )

    require(
        (sdk / "usr" / "lib" / "libSystem.tbd").is_file(),
        f"Missing libSystem SDK interface: {sdk}",
    )

    return sdk    
    
    


def probe_compiler(
    compiler,
    directory,
    name,
    flags,
):
    directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    sdk = resolve_macos_sdk()

    source = directory / "probe.cpp"
    binary = directory / f"probe_{name}"

    source.write_text(
        "int main() { return 0; }\n"
    )

    command = [
        str(compiler),
        "-std=c++17",
        "-arch",
        "arm64",
        "-isysroot",
        str(sdk),
        "-stdlib=libc++",
        "-Werror",
        *flags,
        str(source),
        "-o",
        str(binary),
    ]

    result = subprocess.run(
        command,
        cwd=directory,
        capture_output=True,
        text=True,
    )

    output = result.stdout + result.stderr

    supported = result.returncode == 0

    architecture = None

    if supported:
        require(
            binary.is_file(),
            f"Compiler produced no executable: {name}",
        )

        architecture = subprocess.check_output(
            [
                "/usr/bin/lipo",
                "-archs",
                str(binary),
            ],
            text=True,
        ).strip()

        supported = architecture == "arm64"

    report = {
        "name": name,
        "supported": supported,
        "compiler": str(compiler),
        "sdk": str(sdk),
        "architecture": architecture,
        "flags": list(flags),
        "command": command,
        "returncode": result.returncode,
        "output": output,
    }

    log = (
        f"Configuration: {name}\n"
        f"Compiler: {compiler}\n"
        f"SDK: {sdk}\n"
        f"Command: {shlex.join(command)}\n"
        f"Return code: {result.returncode}\n"
        f"Architecture: {architecture}\n"
        f"Supported: {supported}\n"
        "\n"
        f"{output}"
    )

    (directory / f"{name}.log").write_text(
        log
    )

    save(
        directory / f"{name}.json",
        report,
    )

    if supported:
        print(
            f"NATIVE COMPILER PROBE PASS "
            f"{name} [{architecture}]"
        )

    else:
        print(
            f"NATIVE COMPILER PROBE FAILED "
            f"{name}"
        )

        if output.strip():
            print(output.strip())

    return report



def probe_verilator(source, directory):
    results = {}

    for name, options in VERILATOR_OPTIONS.items():
        obj = directory / name
        obj.mkdir(
            parents=True,
            exist_ok=True,
        )

        command = [
            "verilator",
            "--cc",
            "--stats",
            "--report-unoptflat",
            "--top-module",
            "x86_bus16",
            "--Mdir",
            str(obj),
            *options,
            *[
                str(source / filename)
                for filename in structural.ACTIVE_RTL
            ],
        ]

        process = subprocess.run(
            command,
            cwd=obj,
            text=True,
            capture_output=True,
        )

        output = process.stdout + process.stderr

        (obj / "probe.log").write_text(output)

        supported = process.returncode == 0

        if not supported:
            recognized_rejection = any(
                marker in output.lower()
                for marker in (
                    "invalid option",
                    "unknown option",
                    "unrecognized option",
                    "unsupported option",
                )
            )

            require(
                recognized_rejection,
                f"Verilator probe failed unexpectedly: "
                f"{name}\n{output}",
            )

        results[name] = {
            "supported": supported,
            "options": options,
            "output": output,
        }

    require(
        results["default"]["supported"],
        "Default Verilator generation failed",
    )

    return results


def probe_pgo(compiler, directory):
    directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    tool = subprocess.run(
        ["xcrun", "--find", "llvm-profdata"],
        capture_output=True,
        text=True,
    )

    if tool.returncode != 0:
        return {
            "supported": False,
            "reason": "llvm-profdata unavailable",
        }

    profdata = tool.stdout.strip()

    generate = probe_compiler(
        compiler,
        directory,
        "generate",
        ["-O3", "-fprofile-instr-generate"],
    )

    if not generate["supported"]:
        return {
            "supported": False,
            "reason": "Instrumentation build rejected",
            "details": generate,
        }

    raw = directory / "probe.profraw"
    merged = directory / "probe.profdata"

    environment = dict(os.environ)
    environment["LLVM_PROFILE_FILE"] = str(raw)

    try:
        subprocess.run(
            [str(directory / "probe_generate")],
            cwd=directory,
            env=environment,
            check=True,
            capture_output=True,
            text=True,
        )

        subprocess.run(
            [
                profdata,
                "merge",
                "-o",
                str(merged),
                str(raw),
            ],
            cwd=directory,
            check=True,
            capture_output=True,
            text=True,
        )

    except subprocess.CalledProcessError as error:
        return {
            "supported": False,
            "reason": "PGO profile production failed",
            "output": error.stderr,
        }

    use = probe_compiler(
        compiler,
        directory,
        "use",
        [
            "-O3",
            f"-fprofile-instr-use={merged}",
        ],
    )

    return {
        "supported": use["supported"],
        "profdata": profdata,
        "generate": generate,
        "use": use,
    }


def inspect_reference(base, campaign):
    root = (
        base.PROJECT /
        "build" /
        REFERENCE /
        "results"
    )

    report = json.loads(
        (root / "validation.json").read_text()
    )

    require(
        report["status"] == "VALIDATION_PASS",
        "R3-010B reference did not pass",
    )

    require(
        report["compiler_levels"] == BASE_LEVELS,
        "Reference compiler configuration changed",
    )

    evidence = {}

    for name in (
        "baseline",
        "gpr",
        "transaction",
    ):
        item = report["variants"][name]
        checks = item["equivalence"]

        require(
            checks["status"] == "PASS",
            f"Invalid reference variant: {name}",
        )

        require(
            checks["settled_cycles"] == 2363 and
            checks["trace_fields"] == 87431 and
            checks["cancellation"] == "PASS",
            f"Reference validation mismatch: {name}",
        )

        if name != "baseline":
            require(
                item["build"]["miter"]["status"]
                == "PASS",
                f"Missing reference miter pass: {name}",
            )

        evidence[name] = checks

    adoption = {}

    for name in ("gpr", "transaction"):
        adoption[name] = {}

        for backend in BACKENDS:
            changes = [
                workload[name][backend][
                    "commits_per_second"
                ]
                for workload in
                report["performance_delta"].values()
            ]

            ratios = [
                item["candidate"] / item["baseline"]
                for item in changes
            ]

            adoption[name][backend] = {
                "geometric_change_percent":
                    100.0 * (
                        geometric_mean(ratios) - 1.0
                    ),
                "worst_change_percent":
                    min(
                        item["relative_change_percent"]
                        for item in changes
                    ),
                "positive_workloads":
                    sum(value > 1.0 for value in ratios),
                "workloads": changes,
            }

    result = {
        "reference": REFERENCE,
        "host": report["host"],
        "equivalence": evidence,
        "performance": adoption,
        "combined": "UNTESTED_IN_R3_010B",
        "initial_adoption": "BASELINE RETAINED",
    }

    save(
        campaign / "r3_010b_review.json",
        result,
    )

    return root


def verify_original(original, reference):
    expected = json.loads(
        (
            reference /
            "baseline_manifest.json"
        ).read_text()
    )

    actual = structural.source_manifest(original)

    require(
        actual == expected,
        "Current source differs from the frozen "
        "R3-010B baseline manifest",
    )


def insert_cmake_options(base, source):
    cmake = source / "CMakeLists.txt"

    content = cmake.read_text()

    marker = (
        'if(R3_BACKEND STREQUAL "systemc")'
    )

    require(
        content.count(marker) == 1,
        "Unexpected staged CMake structure",
    )

    content = content.replace(
        marker,
        'include("${CMAKE_CURRENT_SOURCE_DIR}/'
        'R3NativeOptions.cmake")\n\n' + marker,
        1,
    )

    cmake.write_text(content)

    shutil.copy2(
        base.PROJECT /
        "sim" /
        "R3NativeOptions.cmake",
        source / "R3NativeOptions.cmake",
    )


def write_options(source, config):
    def cmake_list(name, values):
        arguments = " ".join(
            f'"{value}"'
            for value in values
        )

        return f"set({name} {arguments})\n"

    content = cmake_list(
        "R3_VERILATOR_EXTRA",
        VERILATOR_OPTIONS[config["verilator"]],
    )

    content += cmake_list(
        "R3_SYSTEMC_EXTRA",
        config["extra"]["systemc"],
    )

    content += cmake_list(
        "R3_STANDALONE_EXTRA",
        config["extra"]["standalone"],
    )

    (source / "R3Experiment.cmake").write_text(
        content
    )


def prepare_source(
    base,
    original,
    reference,
    root,
    config,
):
    source = root / "src"
    output = root / "results"

    shutil.copytree(original, source)

    output.mkdir(
        parents=True,
        exist_ok=True,
    )

    for candidate in STRUCTURES[
        config["structure"]
    ]:
        filename = structural.CANDIDATES[candidate]

        proposed = (
            base.PROJECT /
            "sim" /
            "candidates" /
            candidate /
            filename
        )

        archived = (
            reference /
            candidate /
            "src" /
            filename
        )

        require(
            proposed.is_file() and archived.is_file(),
            f"Missing candidate RTL: {candidate}",
        )

        require(
            digest(proposed) == digest(archived),
            f"Candidate differs from archived RTL: "
            f"{candidate}",
        )

        shutil.copy2(
            proposed,
            source / filename,
        )

    insert_cmake_options(base, source)

    write_options(source, config)

    save(
        output / "configuration.json",
        config,
    )

    save(
        output / "source_manifest.json",
        structural.source_manifest(source),
    )

    return source, output


def inspect_effective_flags(
    output,
    backend,
    config,
):
    directory = (
        output / f"build_memory_{backend}"
    )

    entries = json.loads(
        (
            directory /
            "compile_commands.json"
        ).read_text()
    )

    requested_level = (
        "-" + config["levels"][backend]
    )

    requested_extra = config["extra"][backend]

    result = []

    generated_count = 0

    for entry in entries:
        arguments = entry.get("arguments")

        if arguments is None:
            arguments = shlex.split(entry["command"])

        levels = [
            argument
            for argument in arguments
            if re.fullmatch(
                r"-O(?:[0-9]+|s|z|g|fast)?",
                argument,
            )
        ]

        require(
            levels and levels[-1] == requested_level,
            f"Compiler optimization mismatch: "
            f"{entry['file']}",
        )

        require(
            "-ffast-math" not in arguments and
            "-Ofast" not in arguments,
            "Unsafe compiler optimization",
        )

        require(
            "-arch" in arguments and
            arguments[arguments.index("-arch") + 1]
            == "arm64",
            "Non-ARM64 compilation detected",
        )

        for flag in requested_extra:
            require(
                flag in arguments,
                f"Missing flag {flag}: {entry['file']}",
            )

        filename = Path(entry["file"]).name

        if filename.startswith("Vx86_bus16"):
            generated_count += 1

        result.append({
            "file": filename,
            "effective_level": levels[-1],
            "requested_extra": requested_extra,
            "arguments": arguments,
        })

    require(
        generated_count > 0,
        "No generated RTL compilation units found",
    )

    link_files = list(
        directory.rglob("link.txt")
    )

    link_files = [
        path
        for path in link_files
        if f"r3_memory_{backend}.dir"
        in str(path)
    ]

    require(
        len(link_files) == 1,
        "Unable to identify effective linker command",
    )

    link = shlex.split(
        link_files[0].read_text()
    )

    for flag in requested_extra:
        require(
            flag in link,
            f"Missing linker flag: {flag}",
        )

    verilator_files = list(
        directory.rglob("verilator_args.txt")
    )

    require(
        len(verilator_files) == 1,
        "Missing Verilator argument record",
    )

    verilator_args = (
        verilator_files[0]
        .read_text()
        .strip()
        .split(";")
    )

    required = [
        "--stats",
        "--report-unoptflat",
        *VERILATOR_OPTIONS[config["verilator"]],
    ]

    for argument in required:
        require(
            argument in verilator_args,
            f"Missing Verilator argument: {argument}",
        )

    expected_backend = (
        "--sc"
        if backend == "systemc"
        else "--cc"
    )

    require(
        expected_backend in verilator_args,
        f"Wrong Verilator backend: {backend}",
    )

    report = {
        "compilation_units": result,
        "generated_translation_units":
            generated_count,
        "link": link,
        "verilator": verilator_args,
    }

    save(
        output / f"{backend}.effective_flags.json",
        report,
    )

    return {
        "translation_units": len(result),
        "generated_translation_units":
            generated_count,
        "optimization": requested_level,
        "extra": requested_extra,
        "verified": True,
    }


def inspect_native(
    base,
    executable,
    output,
    backend,
):
    assembly, _ = base.execute(
        [
            "/usr/bin/otool",
            "-tvV",
            executable,
        ],
        output,
        output / f"{backend}.arm64.asm",
    )

    symbols, _ = base.execute(
        [
            "/usr/bin/nm",
            "-n",
            executable,
        ],
        output,
        output / f"{backend}.symbols.txt",
    )

    functions = {}

    current = None

    for line in assembly.splitlines():
        stripped = line.strip()

        if (
            stripped.endswith(":") and
            not stripped.startswith("0x")
        ):
            current = None

            if any(
                marker in stripped
                for marker in (
                    "nba_sequent",
                    "eval_ico",
                    "eval_act",
                    "eval_step",
                    "eval_nba",
                    "MemoryController",
                    "advance",
                )
            ):
                current = stripped[:-1]

                functions[current] = {
                    "instructions": 0,
                    "calls": 0,
                    "loads": 0,
                    "stores": 0,
                    "stack_accesses": 0,
                    "conditional_branches": 0,
                    "width_conversions": 0,
                    "vector_register_references": 0,
                }

            continue

        if current is None:
            continue

        match = re.match(
            r"^\s*[0-9a-fA-F]+\s+"
            r"([a-zA-Z][a-zA-Z0-9.]*)\s*(.*)$",
            line,
        )

        if not match:
            continue

        instruction = match.group(1).lower()
        operands = match.group(2).lower()

        item = functions[current]

        item["instructions"] += 1

        if instruction in ("bl", "blr"):
            item["calls"] += 1

        if instruction.startswith("ld"):
            item["loads"] += 1

        if instruction.startswith("st"):
            item["stores"] += 1

        if (
            instruction.startswith(("ld", "st")) and
            "[sp" in operands
        ):
            item["stack_accesses"] += 1

        if (
            instruction.startswith("b.") or
            instruction in (
                "cbz", "cbnz",
                "tbz", "tbnz",
            )
        ):
            item["conditional_branches"] += 1

        if instruction.startswith(
            ("uxt", "sxt", "ubfx", "sbfx")
        ):
            item["width_conversions"] += 1

        if re.search(
            r"\b(?:v|q)[0-9]+\b",
            operands,
        ):
            item["vector_register_references"] += 1

    result = {
        "executable_bytes": executable.stat().st_size,
        "symbol_lines": len(symbols.splitlines()),
        "functions": functions,
        "matched_functions": len(functions),
        "inspection_status": (
            "SYMBOLS_FOUND"
            if functions
            else "INLINED_OR_UNMATCHED"
        ),
        "interpretation": (
            "Static counts only. "
            "Stack accesses do not prove spills. "
            "Vector references do not prove guest SIMD."
        ),
    }

    save(
        output / f"{backend}.native_analysis.json",
        result,
    )

    return result


def collect_verilator_stats(output, backend):
    build = output / f"build_memory_{backend}"

    files = list(
        build.rglob("*__stats.txt")
    )

    require(
        bool(files),
        f"Verilator statistics unavailable: {backend}",
    )

    records = []

    for path in files:
        text = path.read_text(
            errors="replace"
        )

        selected = [
            line
            for line in text.splitlines()
            if any(
                token in line.lower()
                for token in (
                    "inline",
                    "dedup",
                    "gate",
                    "combine",
                    "split",
                    "public",
                    "unopt",
                    "constant",
                    "reorder",
                    "merge",
                )
            )
        ]

        records.append({
            "filename": path.name,
            "bytes": path.stat().st_size,
            "selected_statistics": selected,
        })

    save(
        output / f"{backend}.verilator_stats.json",
        records,
    )

    return {
        "statistics_files": len(records),
        "selected_lines": sum(
            len(item["selected_statistics"])
            for item in records
        ),
    }


def prepare_training(base, directory):
    directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    for name, encoding in (
        (
            "arithmetic_rom",
            base.EXPECTED_IMAGES["arithmetic_rom"],
        ),
        (
            "logical_rom",
            base.EXPECTED_IMAGES["logical_rom"],
        ),
        (
            "pgo_training",
            TRAINING_HEX,
        ),
    ):
        source = directory / f"{name}.asm"

        shutil.copy2(
            base.PROJECT / "firmware" / f"{name}.asm",
            source,
        )

        binary = directory / f"{name}.bin"

        base.execute(
            [
                "nasm",
                "-f",
                "bin",
                source,
                "-o",
                binary,
            ],
            directory,
        )

        require(
            binary.read_bytes().hex() == encoding,
            f"Training firmware mismatch: {name}",
        )


def train_pgo(
    base,
    compiler,
    prefix,
    source,
    output,
    config,
    profdata,
):
    training = output / "pgo_training"

    training.mkdir()

    images = training / "images"

    prepare_training(base, images)

    instrumented = {
        **config,
        "extra": {
            backend: ["-fprofile-instr-generate"]
            for backend in BACKENDS
        },
    }

    write_options(source, instrumented)

    training_report = {}

    for backend in BACKENDS:
        executable, details = memory.build_backend(
            base,
            source,
            training,
            backend,
            compiler,
            prefix,
            "O3",
            False,
        )

        inspect_effective_flags(
            training,
            backend,
            instrumented,
        )

        profiles = []

        for name in (
            "arithmetic_rom",
            "logical_rom",
            "pgo_training",
        ):
            raw = training / f"{backend}.{name}.profraw"

            environment = dict(os.environ)

            environment["LLVM_PROFILE_FILE"] = str(raw)

            result = subprocess.run(
                [
                    str(executable),
                    "benchmark",
                    str(images / f"{name}.bin"),
                    str(training / f"{backend}.{name}.csv"),
                    "3",
                    str(TRAINING_BOOTS),
                    str(memory.RAM_SIZE),
                ],
                cwd=training,
                env=environment,
                capture_output=True,
                text=True,
            )

            text = result.stdout + result.stderr

            (
                training /
                f"{backend}.{name}.log"
            ).write_text(text)

            require(
                result.returncode == 0 and
                "R3_MEMORY_UNIT_PASS" in text and
                "R3_MEMORY_METRICS " in text,
                f"PGO training failed: {backend}/{name}",
            )

            match = re.search(
                r"R3_MEMORY_METRICS [^\n]*"
                r"\bcommits=(\d+)",
                text,
            )

            require(
                match is not None and
                int(match.group(1)) == 5 * TRAINING_BOOTS,
                f"Unexpected training commits: {name}",
            )

            require(
                raw.is_file() and raw.stat().st_size > 0,
                f"Missing profile: {raw}",
            )

            profiles.append(raw)

        merged = training / f"{backend}.profdata"

        base.execute(
            [
                profdata,
                "merge",
                "-o",
                merged,
                *profiles,
            ],
            training,
            training / f"{backend}.merge.log",
        )

        require(
            merged.is_file() and
            merged.stat().st_size > 0,
            "Invalid merged profile",
        )

        base.execute(
            [
                profdata,
                "show",
                merged,
            ],
            training,
            training / f"{backend}.profile.txt",
        )

        config["extra"][backend] = [
            f"-fprofile-instr-use={merged}",
        ]

        training_report[backend] = {
            "instrumented_build": details,
            "training_boots_per_image":
                TRAINING_BOOTS,
            "training_latency": 3,
            "profile_bytes": merged.stat().st_size,
            "profile_sha256": digest(merged),
        }

    write_options(source, config)

    save(
        output / "pgo.json",
        training_report,
    )


def compare_reference_b(variant, reference):
    count = 0

    for case in variant["images"]:
        for backend in BACKENDS:
            labels = [
                f"latency_{latency}"
                for latency in LATENCIES
            ]

            if case == "memory_reload":
                labels.append("cancel_store")

            for label in labels:
                filename = f"{backend}.{label}.csv"

                historical = (
                    reference /
                    "baseline" /
                    "results" /
                    "cases" /
                    case /
                    filename
                )

                current = (
                    variant["output"] /
                    "cases" /
                    case /
                    filename
                )

                require(
                    historical.is_file(),
                    f"Missing R3-010B trace: {historical}",
                )

                memory.compare_traces(
                    historical,
                    current,
                    f"R3-010B/{variant['name']}/"
                    f"{case}/{filename}",
                )

                count += 1

    require(
        count == 56,
        "Incorrect R3-010B comparison count",
    )

    return count


def verify_memory_effects(variant):
    count = 0

    for backend in BACKENDS:
        for case in WORKLOADS:
            for latency in LATENCIES:
                directory = (
                    variant["output"] /
                    "cases" /
                    case
                )

                trace = directory / (
                    f"{backend}.latency_{latency}.csv"
                )

                rows = memory.read_trace(trace)

                require(
                    bool(rows),
                    "Missing memory trace",
                )

                previous_writes = 0

                for row in rows:
                    writes = int(row["writes"])

                    require(
                        writes >= previous_writes and
                        writes - previous_writes <= 1,
                        "Duplicate or invalid memory write",
                    )

                    previous_writes = writes

                terminal = rows[-1]

                require(
                    int(terminal["writes"]) == 2,
                    f"Invalid store count: {case}",
                )

                require(
                    int(terminal["faults"]) == 0 and
                    int(terminal["cancelled"]) == 0,
                    f"Memory fault in normal case: {case}",
                )

                if case == "memory_rom":
                    require(
                        int(terminal["ram201"], 16) == 0xFF and
                        int(terminal["ram202"], 16) == 0x7F and
                        int(terminal["ram203"], 16) == 0x00 and
                        int(terminal["ram204"], 16) == 0x80,
                        "Memory ROM side-effect mismatch",
                    )

                if case == "memory_reload":
                    require(
                        int(terminal["ram301"], 16) == 0xEF and
                        int(terminal["ram302"], 16) == 0xBE,
                        "Memory reload side-effect mismatch",
                    )

                count += 1

    require(
        count == 12,
        "Incomplete memory side-effect coverage",
    )

    return count


def build_candidate(
    base,
    compiler,
    prefix,
    original,
    reference,
    frozen,
    campaign,
    config,
    baseline,
    pgo,
):
    name = config["name"]

    print()
    print(f"R3-010C BUILD {name}")

    root = campaign / "variants" / name

    root.mkdir(
        parents=True,
        exist_ok=False,
    )

    source, output = prepare_source(
        base,
        original,
        reference,
        root,
        config,
    )

    if config["native"] == "PGO":
        require(
            pgo["supported"],
            "PGO requested without toolchain support",
        )

        train_pgo(
            base,
            compiler,
            prefix,
            source,
            output,
            config,
            pgo["profdata"],
        )

    save(
        output / "configuration.json",
        config,
    )

    save(
        output / "source_manifest.json",
        structural.source_manifest(source),
    )

    old_levels = structural.LEVELS

    structural.LEVELS = dict(
        config["levels"]
    )

    try:
        variant = structural.build_variant(
            base,
            original,
            source,
            output,
            name,
            compiler,
            prefix,
        )

        equivalence = structural.validate_variant(
            base,
            variant,
            frozen,
            baseline,
        )

    finally:
        structural.LEVELS = old_levels

    equivalence["r3_010b_trace_files"] = (
        compare_reference_b(
            variant,
            reference,
        )
    )

    equivalence["memory_side_effect_cases"] = (
        verify_memory_effects(variant)
    )

    variant["equivalence"] = equivalence
    variant["configuration"] = config

    inspection = {}

    for backend in BACKENDS:
        executable = variant["executables"][backend]

        base.native_check(
            executable,
            output,
        )

        flags = inspect_effective_flags(
            output,
            backend,
            config,
        )

        if config["native"] == "PGO":
            log = (
                output /
                f"{backend}.build.log"
            ).read_text(
                errors="replace"
            ).lower()

            require(
                "profile data may be out of date" not in log and
                "profile data is out of date" not in log and
                "profile-instr-out-of-date" not in log and
                "profile-instr-unprofiled" not in log,
                f"PGO profile warning: {backend}",
            )

        inspection[backend] = {
            "flags": flags,
            "verilator": collect_verilator_stats(
                output,
                backend,
            ),
            "native": inspect_native(
                base,
                executable,
                output,
                backend,
            ),
        }

    variant["inspection"] = inspection

    save(
        output / "equivalence.json",
        equivalence,
    )

    save(
        output / "inspection.json",
        inspection,
    )

    print(f"R3-010C CORRECTNESS GATES PASSED {name}")

    return variant


def measure(
    base,
    variant,
    backend,
    case,
    latency,
    boots,
    label,
):
    directory = (
        variant["output"] /
        "cases" /
        case
    )

    _, metrics = memory.run_backend(
        base,
        variant["executables"][backend],
        backend,
        directory,
        "benchmark",
        latency,
        boots,
        memory.RAM_SIZE,
        label,
        False,
    )

    counters = metrics["opt001"]

    performance.verify_benchmark(
        counters,
        case,
        latency,
        boots,
    )

    require(
        metrics["writes"] == boots,
        "Benchmark memory write count mismatch",
    )

    require(
        metrics["faults"] == 0 and
        metrics["cancelled"] == 0,
        "Unexpected benchmark fault or cancellation",
    )

    require(
        counters["halted_cycles"] == 0,
        "Halted throughput contamination",
    )

    return metrics


def benchmark_group(
    base,
    campaign,
    stage_name,
    variants,
    repetitions,
    boots,
):
    require(
        variants[0]["name"] == "baseline",
        "Benchmark group must include fresh baseline",
    )

    results = {}

    execution_order = []

    for case in WORKLOADS:
        for latency in LATENCIES:
            workload = f"{case}/latency_{latency}"

            raw = {
                variant["name"]: {
                    backend: []
                    for backend in BACKENDS
                }
                for variant in variants
            }

            for variant in variants:
                for backend in BACKENDS:
                    measure(
                        base,
                        variant,
                        backend,
                        case,
                        latency,
                        WARMUP_BOOTS,
                        f"{stage_name}_warm_{latency}",
                    )

            for repetition in range(repetitions):
                offset = (
                    repetition // 2
                ) % len(variants)

                order = (
                    variants[offset:] +
                    variants[:offset]
                )

                backends = list(BACKENDS)

                if repetition % 2:
                    order.reverse()
                    backends.reverse()

                for variant in order:
                    for backend in backends:
                        name = variant["name"]

                        execution_order.append({
                            "workload": workload,
                            "repetition": repetition,
                            "variant": name,
                            "backend": backend,
                        })

                        sample = measure(
                            base,
                            variant,
                            backend,
                            case,
                            latency,
                            boots,
                            f"{stage_name}_"
                            f"{latency}_{repetition}",
                        )

                        raw[name][backend].append(sample)

            results[workload] = {}

            for variant in variants:
                name = variant["name"]

                results[workload][name] = {}

                for backend in BACKENDS:
                    samples = raw[name][backend]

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

                    throughput = summary[
                        "commits_per_second"
                    ]

                    print(
                        f"{stage_name} {name} "
                        f"{backend} {workload} "
                        f"{throughput['median']:,.0f} IPS "
                        f"MAD "
                        f"{throughput['median_absolute_deviation']:,.0f}"
                    )

            save(
                campaign / "benchmarks" /
                f"{stage_name}.json",
                results,
            )

    changes = structural.compare_performance(
        results
    )

    save(
        campaign / "benchmarks" /
        f"{stage_name}.delta.json",
        changes,
    )

    save(
        campaign / "benchmarks" /
        f"{stage_name}.order.json",
        execution_order,
    )

    return results


def score(results, name, backend):
    ratios = []
    noise = []
    by_round = []
    individual = {}

    for workload, variants in results.items():
        reference = variants["baseline"][backend]
        candidate = variants[name][backend]

        old = reference["summary"][
            "commits_per_second"
        ]

        new = candidate["summary"][
            "commits_per_second"
        ]

        ratio = new["median"] / old["median"]

        ratios.append(ratio)

        noise.append(
            (
                old["relative_mad_percent"] or 0.0
            ) +
            (
                new["relative_mad_percent"] or 0.0
            )
        )

        individual[workload] = {
            "baseline": old["median"],
            "candidate": new["median"],
            "baseline_mad":
                old["median_absolute_deviation"],
            "candidate_mad":
                new["median_absolute_deviation"],
            "change_percent": 100.0 * (ratio - 1.0),
        }

        paired = [
            after["opt001"]["commits_per_second"] /
            before["opt001"]["commits_per_second"]
            for before, after in zip(
                reference["raw"],
                candidate["raw"],
            )
        ]

        if not by_round:
            by_round = [[] for _ in paired]

        require(
            len(paired) == len(by_round),
            "Paired repetition mismatch",
        )

        for index, value in enumerate(paired):
            by_round[index].append(value)

    paired_changes = [
        100.0 * (geometric_mean(row) - 1.0)
        for row in by_round
    ]

    return {
        "geometric_change_percent":
            100.0 * (geometric_mean(ratios) - 1.0),
        "variability_percent":
            statistics.median(noise),
        "worst_change_percent":
            100.0 * (min(ratios) - 1.0),
        "positive_workloads":
            sum(value > 1.0 for value in ratios),
        "positive_rounds":
            sum(value > 0 for value in paired_changes),
        "paired_round_changes_percent":
            paired_changes,
        "workloads": individual,
    }


def rank(results, variants):
    entries = {}

    for variant in variants:
        name = variant["name"]

        entries[name] = {
            backend: score(
                results,
                name,
                backend,
            )
            for backend in BACKENDS
        }

    return entries


def best_variant(variants, ranking):
    return max(
        variants,
        key=lambda variant: ranking[
            variant["name"]
        ]["systemc"]["geometric_change_percent"],
    )


def unique_variants(variants):
    found = set()
    result = []

    for variant in variants:
        if variant["name"] not in found:
            result.append(variant)
            found.add(variant["name"])

    return result


def adoption_report(
    finalists,
    confirmation,
    screening,
):
    ranking = rank(
        confirmation,
        finalists,
    )

    decisions = {}

    for variant in finalists:
        name = variant["name"]

        if name == "baseline":
            continue

        systemc = ranking[name]["systemc"]

        screen = screening[name]["systemc"]

        positive_screen = (
            screen["geometric_change_percent"] > 0
        )

        exceeds_noise = (
            systemc["geometric_change_percent"] >
            systemc["variability_percent"]
        )

        repeated = (
            systemc["positive_rounds"] >= 6
        )

        decisions[name] = {
            "screen_positive": positive_screen,
            "exceeds_observed_variability":
                exceeds_noise,
            "positive_in_six_of_seven": repeated,
            "eligible": (
                positive_screen and
                exceeds_noise and
                repeated
            ),
            "confirmation": ranking[name],
        }

    eligible = [
        item
        for item in finalists
        if item["name"] != "baseline" and
        decisions[item["name"]]["eligible"]
    ]

    selected = "baseline"
    adoption = "BASELINE RETAINED"

    if eligible:
        candidate = best_variant(
            eligible,
            ranking,
        )

        selected = candidate["name"]

        standalone = ranking[selected]["standalone"]

        if (
            standalone["geometric_change_percent"] >=
            -standalone["variability_percent"]
        ):
            adoption = "ADOPTED"
        else:
            adoption = "PARTIALLY ADOPTED"

    return {
        "performance_adoption": adoption,
        "recommended_variant": selected,
        "production_files_modified": False,
        "selection_is_recommendation": True,
        "evaluation": decisions,
        "ranking": ranking,
    }


def campaign_run(base, campaign):
    compiler, prefix = base.check_environment()
    
    sdk = resolve_macos_sdk()

    os.environ["SDKROOT"] = str(sdk)

    print()
    print("R3-010C NATIVE TOOLCHAIN")
    print(f"Compiler: {compiler}")
    print(f"macOS SDK: {sdk}")
    print(f"SystemC prefix: {prefix}")
    print("Target architecture: arm64")
    print()

    save(
        campaign / "sdk.json",
        {
            "sdk_path": str(sdk),
            "compiler": str(compiler),
            "architecture": "arm64",
            "libcxx_interface": str(
                sdk / "usr" / "lib" / "libc++.tbd"
            ),
            "libsystem_interface": str(
                sdk / "usr" / "lib" / "libSystem.tbd"
            ),
        },
    )

    os.environ["CCACHE_DISABLE"] = "1"

    host = performance.host_configuration(
        compiler
    )

    require(
        host["architecture"] == "arm64",
        "Native ARM64 execution required",
    )

    require(
        "Apple clang" in host["compiler"],
        "Apple Clang required",
    )

    save(
        campaign / "host.json",
        host,
    )

    reference = inspect_reference(
        base,
        campaign,
    )

    frozen = {}

    for backend in BACKENDS:
        directory, _ = structural.frozen_results(
            base,
            backend,
        )

        frozen[backend] = directory

    original = campaign / "original"

    original.mkdir()

    base.copy_sources(original)
    memory.install_sources(base, original)

    shutil.copy2(
        base.PROJECT /
        "tb" /
        "x86_structural_miter_tb.sv",
        original / "x86_structural_miter_tb.sv",
    )

    verify_original(
        original,
        reference,
    )

    save(
        campaign / "baseline_manifest.json",
        structural.source_manifest(original),
    )

    probes = campaign / "probes"

    probes.mkdir()

    native_support = {}

    for name, (level, extra) in NATIVE_OPTIONS.items():
        native_support[name] = probe_compiler(
            compiler,
            probes / "compiler",
            name,
            [f"-{level}", *extra],
        )

    save(
        campaign / "native_compiler_probes.json",
        native_support,
    )

    required_failures = [
        name
        for name in ("O2", "O3")
        if not native_support[name]["supported"]
    ]

    if required_failures:
        details = []

        for name in required_failures:
            record = native_support[name]

            details.append(
                f"Configuration: {name}\n"
                f"SDK: {record['sdk']}\n"
                f"Command: "
                f"{shlex.join(record['command'])}\n"
                f"Return code: "
                f"{record['returncode']}\n"
                f"Output:\n"
                f"{record['output']}"
            )

        raise RuntimeError(
            "Required native ARM64 compiler probes "
            "failed\n\n"
            + "\n\n".join(details)
        )
    verilator_support = probe_verilator(
        original,
        probes / "verilator",
    )

    pgo_support = probe_pgo(
        compiler,
        probes / "pgo",
    )

    support = {
        "native": native_support,
        "verilator": verilator_support,
        "pgo": pgo_support,
    }

    save(
        campaign / "toolchain_support.json",
        support,
    )

    all_variants = {}

    screening = {}

    baseline = None

    def build(config):
        name = config["name"]

        require(
            name not in all_variants,
            f"Duplicate candidate name: {name}",
        )

        variant = build_candidate(
            base,
            compiler,
            prefix,
            original,
            reference,
            frozen,
            campaign,
            config,
            baseline,
            pgo_support,
        )

        all_variants[name] = variant

        return variant

    def screen(stage, variants):
        results = benchmark_group(
            base,
            campaign,
            stage,
            variants,
            SCREEN_REPETITIONS,
            SCREEN_BOOTS,
        )

        ranking = rank(
            results,
            variants,
        )

        for name, entry in ranking.items():
            if name != "baseline":
                screening[name] = entry

        save(
            campaign / "rankings" /
            f"{stage}.json",
            ranking,
        )

        return ranking

    baseline = build(
        configuration("baseline")
    )

    structural_variants = [baseline]

    for structure in (
        "gpr",
        "transaction",
        "combined",
    ):
        structural_variants.append(
            build(
                configuration(
                    structure,
                    structure=structure,
                )
            )
        )

    structural_ranking = screen(
        "C1_structural",
        structural_variants,
    )

    structural_winner = best_variant(
        structural_variants,
        structural_ranking,
    )

    selected_structure = (
        structural_winner["configuration"]["structure"]
    )

    print(
        "Structural screening leader:",
        selected_structure,
    )

    verilator_variants = unique_variants(
        [
            baseline,
            structural_winner,
        ]
    )

    for option, supported in verilator_support.items():
        if option == "default":
            continue

        if not supported["supported"]:
            continue

        verilator_variants.append(
            build(
                configuration(
                    f"verilator_{option}",
                    structure=selected_structure,
                    verilator=option,
                )
            )
        )

    verilator_ranking = screen(
        "C2_verilator",
        verilator_variants,
    )

    verilator_winner = best_variant(
        verilator_variants,
        verilator_ranking,
    )

    compiler_variants = unique_variants(
        [
            baseline,
            structural_winner,
        ]
    )

    for option, supported in native_support.items():
        if not supported["supported"]:
            print(f"UNSUPPORTED COMPILER {option}")
            continue

        compiler_variants.append(
            build(
                configuration(
                    f"compiler_{option}",
                    structure=selected_structure,
                    native=option,
                )
            )
        )

    compiler_ranking = screen(
        "C3_compiler",
        compiler_variants,
    )

    compiler_winner = best_variant(
        compiler_variants,
        compiler_ranking,
    )

    pgo_variant = None

    if pgo_support["supported"]:
        pgo_variant = build(
            configuration(
                "compiler_PGO",
                structure=selected_structure,
                native="PGO",
            )
        )

        pgo_group = unique_variants(
            [
                baseline,
                all_variants["compiler_O3"],
                pgo_variant,
            ]
        )

        pgo_ranking = screen(
            "C4_pgo",
            pgo_group,
        )

        save(
            campaign / "pgo_comparison.json",
            pgo_ranking,
        )

    else:
        print("PGO UNSUPPORTED")

    proposed_verilator = (
        verilator_winner["configuration"]["verilator"]
    )

    proposed_native = (
        compiler_winner["configuration"]["native"]
    )

    combined_variants = [baseline]

    if (
        proposed_verilator != "default" and
        proposed_native != "reference"
    ):
        combined_variants.append(
            build(
                configuration(
                    "combined_native_verilator",
                    structure=selected_structure,
                    verilator=proposed_verilator,
                    native=proposed_native,
                )
            )
        )

    if (
        pgo_variant is not None and
        proposed_verilator != "default" and
        screening["compiler_PGO"]["systemc"][
            "geometric_change_percent"
        ] > 0
    ):
        combined_variants.append(
            build(
                configuration(
                    "combined_pgo_verilator",
                    structure=selected_structure,
                    verilator=proposed_verilator,
                    native="PGO",
                )
            )
        )

    combined_winner = baseline

    if len(combined_variants) > 1:
        combined_ranking = screen(
            "C5_combined",
            combined_variants,
        )

        combined_winner = best_variant(
            combined_variants,
            combined_ranking,
        )

    finalist_candidates = [
        baseline,
        structural_winner,
        verilator_winner,
        compiler_winner,
        combined_winner,
    ]

    if pgo_variant is not None:
        finalist_candidates.append(pgo_variant)

    for name in (
        "gpr",
        "transaction",
        "combined",
    ):
        if (
            structural_ranking[name]["systemc"][
                "geometric_change_percent"
            ] > 0
        ):
            finalist_candidates.append(
                all_variants[name]
            )

    finalists = unique_variants(
        finalist_candidates
    )

    confirmation = benchmark_group(
        base,
        campaign,
        "C6_confirmation",
        finalists,
        FINAL_REPETITIONS,
        FINAL_BOOTS,
    )

    adoption = adoption_report(
        finalists,
        confirmation,
        screening,
    )

    selected = adoption["recommended_variant"]

    selected_config = (
        all_variants[selected]["configuration"]
    )

    adopted_config = {
        "systemc": selected_config,
        "standalone": (
            baseline["configuration"]
            if adoption["performance_adoption"]
            == "PARTIALLY ADOPTED"
            else selected_config
        ),
    }

    adoption["recommended_configuration"] = (
        adopted_config
    )

    save(
        campaign / "adoption.json",
        adoption,
    )

    save(
        campaign / "screening.json",
        screening,
    )

    build_summary = {}

    for name, variant in all_variants.items():
        build_summary[name] = {
            "configuration":
                variant["configuration"],
            "builds":
                variant["report"]["builds"],
            "generated":
                variant["report"]["generated"],
            "equivalence":
                variant["equivalence"],
            "inspection":
                variant["inspection"],
        }

    save(
        campaign / "build_comparison.json",
        build_summary,
    )

    for name, variant in all_variants.items():
        check = variant["equivalence"]

        require(
            check["status"] == "PASS" and
            check["settled_cycles"] == 2363 and
            check["trace_fields"] == 87431 and
            check["cancellation"] == "PASS" and
            check["r3_010b_trace_files"] == 56 and
            check["memory_side_effect_cases"] == 12,
            f"Final equivalence gate failed: {name}",
        )

        require(
            len(
                variant["report"]["regressions"]
            ) == 9,
            f"Regression gate failed: {name}",
        )

        if name != "baseline":
            require(
                variant["report"]["miter"]["status"]
                == "PASS",
                f"Miter gate failed: {name}",
            )

        for backend in BACKENDS:
            require(
                variant["inspection"][backend][
                    "flags"
                ]["verified"],
                f"Compiler validation failed: {name}",
            )

    report = {
        "milestone": "R3-010C",
        "status": "VALIDATION_PASS",
        "reference": REFERENCE,
        "host": host,
        "toolchain_support": support,
        "screen_boots": SCREEN_BOOTS,
        "screen_repetitions": SCREEN_REPETITIONS,
        "final_boots": FINAL_BOOTS,
        "final_repetitions": FINAL_REPETITIONS,
        "warmup_boots": WARMUP_BOOTS,
        "workloads": WORKLOADS,
        "latencies": LATENCIES,
        "validated_variants": list(all_variants),
        "finalists": [
            variant["name"]
            for variant in finalists
        ],
        "correctness": {
            name: variant["equivalence"]
            for name, variant in all_variants.items()
        },
        "adoption": adoption,
    }

    save(
        campaign / "validation.json",
        report,
    )

    return report


def run(base):
    artifact_root = base.PROJECT / "build"

    artifact_root.mkdir(
        parents=True,
        exist_ok=True,
    )

    with tempfile.TemporaryDirectory(
        prefix="r3-010c.",
        dir="/tmp",
    ) as temporary:
        stage = Path(temporary)

        campaign = stage / "campaign"

        campaign.mkdir()

        try:
            report = campaign_run(
                base,
                campaign,
            )

        except Exception as error:
            save(
                campaign / "failure.json",
                {
                    "milestone": "R3-010C",
                    "status": "FAILED",
                    "error_type":
                        type(error).__name__,
                    "error": str(error),
                },
            )

            failed = Path(
                tempfile.mkdtemp(
                    prefix="r3_010c.failed.",
                    dir=artifact_root,
                )
            )

            shutil.move(
                str(campaign),
                str(failed / "results"),
            )

            print()
            print("R3-010C VALIDATION FAILED")
            print(f"Failure evidence: {failed}")

            raise

        artifacts = Path(
            tempfile.mkdtemp(
                prefix="r3_010c.",
                dir=artifact_root,
            )
        )

        shutil.move(
            str(campaign),
            str(artifacts / "results"),
        )

    print()
    print("R3-010C VALIDATION PASS")

    print(
        "Performance adoption:",
        report["adoption"]["performance_adoption"],
    )

    print(
        "Recommended variant:",
        report["adoption"]["recommended_variant"],
    )

    print(
        "Validated variants:",
        len(report["validated_variants"]),
    )

    print(
        "Finalists:",
        len(report["finalists"]),
    )

    print(f"Artifacts: {artifacts}")

    print(
        "Production repository unchanged "
        "by the campaign"
    )
