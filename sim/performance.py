"""OPT-001 measurement checks and performance reporting for R3-010A."""

import hashlib
import json
import math
import os
import platform
import re
import shlex
import statistics
import subprocess


OPT_LEVELS = ("O1", "O2", "O3", "Os", "Oz")


def host_configuration(compiler):
    def output(*args):
        return subprocess.check_output(args, text=True).strip()

    def sysctl(name):
        result = subprocess.run(
            ["/usr/sbin/sysctl", "-n", name], capture_output=True, text=True
        )
        return result.stdout.strip() if result.returncode == 0 else None

    return {
        "architecture": platform.machine(),
        "macos": platform.mac_ver()[0],
        "cpu": sysctl("machdep.cpu.brand_string"),
        "physical_cores": sysctl("hw.physicalcpu"),
        "logical_cores": sysctl("hw.logicalcpu"),
        "memory_bytes": sysctl("hw.memsize"),
        "compiler": output(compiler, "--version"),
        "verilator": output("verilator", "--version"),
        "nasm": output("nasm", "-v"),
        "cmake": output("cmake", "--version"),
        "systemc_prefix": os.environ.get("SYSTEMC_PREFIX"),
    }


def build_details(directory, executable, level, profiling):
    entries = json.loads((directory / "compile_commands.json").read_text())
    if not entries:
        raise RuntimeError("Empty compilation database")
    for entry in entries:
        args = entry.get("arguments") or shlex.split(entry["command"])
        flags = [arg for arg in args if re.fullmatch(r"-O(?:[0-9]+|s|z|g|fast)?", arg)]
        if not flags or flags[-1] != f"-{level}" or "-ffast-math" in args:
            raise RuntimeError(f"Unexpected compiler flags for {entry['file']}: {args}")
        if ("-DR3_PROFILE_TIMING=1" in args) != profiling:
            raise RuntimeError(f"Profile mode mismatch for {entry['file']}")
    return {
        "executable_bytes": executable.stat().st_size,
        "executable_sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
        "compiler_optimization": level,
        "compilation_database_entries": len(entries),
        "detailed_timing": profiling,
    }


def parse_opt_metrics(text, backend, metrics, profiling):
    lines = [line for line in text.splitlines() if line.startswith("R3_OPT001 ")]
    if len(lines) != 1:
        raise RuntimeError(f"Expected one OPT-001 record from {backend}")
    raw = dict(token.split("=", 1) for token in lines[0].split()[1:])
    values = {
        key: int(value) if value.isdecimal() else float(value)
        for key, value in raw.items()
    }
    for key, value in values.items():
        if not math.isfinite(value) or value < 0:
            raise RuntimeError(f"Invalid {backend} measurement {key}={value}")

    categories = ("reset_cycles", "active_cycles", "stalled_cycles",
                  "halted_cycles", "stopped_cycles")
    cycles = values["cycles"]
    if sum(values[key] for key in categories) != cycles:
        raise RuntimeError(f"{backend}: cycle accounting mismatch")
    for key in ("cycles", "commits", "active_cycles", "reset_cycles"):
        if values[key] != metrics[key]:
            raise RuntimeError(f"{backend}: inconsistent {key}")
    if values["transactions"] != metrics["completed"]:
        raise RuntimeError(f"{backend}: inconsistent transaction count")
    if backend == "systemc":
        if values["kernel_entries"] != cycles or values["memory_activations"] != cycles:
            raise RuntimeError("Unexpected SystemC scheduling counts")
        if values["delta_cycles"] <= 0:
            raise RuntimeError("Missing SystemC delta cycles")
        values["rtl_evaluations"] = None
    else:
        if values["rtl_evaluations"] != 5 * cycles:
            raise RuntimeError("Unexpected scalar reference evaluation count")
        for key in ("kernel_entries", "memory_activations", "delta_cycles"):
            values[key] = None
    if not profiling:
        values["advance_seconds"] = None
        values["observation_seconds"] = None
    if not values["commits"]:
        values["cpu_ns_per_commit"] = None
    elif "cpu_ns_per_commit" not in values:
        raise RuntimeError("Missing CPU time per committed instruction")
    return values


def verify_benchmark(values, case, latency, boots):
    # Instruction fetches account for 13 bytes. Data reads use both lanes.
    transactions, read_bytes, active = {
        "memory_rom": (16, 17, 34),
        "memory_reload": (15, 15, 33),
    }[case]
    expected = {
        "reset_cycles": 1,
        "active_cycles": active,
        "stalled_cycles": transactions * (latency - 1),
        "halted_cycles": 0,
        "stopped_cycles": 0,
        "transactions": transactions,
        "commits": 5,
        "read_bytes": read_bytes,
        "write_bytes": 2,
    }
    for key, per_boot in expected.items():
        if values[key] != per_boot * boots:
            raise RuntimeError(
                f"{case} latency {latency}: {key} expected {per_boot * boots}, "
                f"observed {values[key]}"
            )


def summarize(samples):
    result = {}
    for key in sorted(samples[0]):
        values = [row[key] for row in samples if row[key] is not None]
        if not values:
            result[key] = None
            continue
        median = statistics.median(values)
        mad = statistics.median(abs(value - median) for value in values)
        result[key] = {
            "median": median,
            "minimum": min(values),
            "maximum": max(values),
            "median_absolute_deviation": mad,
            "relative_mad_percent": 100 * mad / median if median else None,
        }
    return result


def write_report(report, directory):
    diagnostics = []
    for path in directory.rglob("*.log"):
        for line in path.read_text(errors="replace").splitlines():
            if re.search(r"%Warning-UNOPT(?:FLAT|PUBLIC|THREADS)\b", line):
                diagnostics.append(f"{path.name}: {line}")
    if diagnostics:
        raise RuntimeError("Review Verilator diagnostics:\n" + "\n".join(diagnostics))

    data = {key: report[key] for key in (
        "host", "configuration", "builds", "settled_cycle_comparisons",
        "trace_field_comparisons",
    )}
    data["benchmarks"] = {}
    data["diagnostics"] = diagnostics
    data["limitations"] = [
        "SystemC generated RTL evaluation counts require separate profiling.",
        "Kernel entries are inferred from one sc_start per cycle.",
        "Advance time includes RTL, memory and scheduling.",
        "Host cache misses and branch mispredictions require hardware counters.",
        "Bandwidth counts successful guest payload bytes.",
    ]
    for workload, backends in report["benchmarks"].items():
        data["benchmarks"][workload] = {
            backend: summarize([run["opt001"] for run in result["runs"]])
            for backend, result in backends.items()
        }
    (directory / "performance.json").write_text(
        json.dumps(data, indent=2, allow_nan=False) + "\n"
    )
