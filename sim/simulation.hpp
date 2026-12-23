#pragma once

#include <array>
#include <chrono>
#include <cstdint>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string>

#include <sys/resource.h>

namespace r3 {

constexpr std::uint64_t cycles_per_boot = 24;

struct ArchitecturalState {
    std::array<std::uint64_t, 8> gpr{};

    std::uint32_t flags{};
    std::uint32_t eip{};
    std::uint32_t cs_selector{};
    std::uint32_t cs_base{};
    std::uint32_t fetch_address{};

    bool commit{};
    bool halted{};
    bool unsupported{};
    std::uint32_t unsupported_byte{};
    bool fetch_fault{};
};

struct Configuration {
    std::uint64_t boots{};
    bool trace_enabled{};
    std::string trace_path;
};

inline Configuration parse_arguments(int argc, char** argv)
{
    if (argc != 4) {
        throw std::runtime_error(
            "Usage: simulator <boots> <trace|benchmark> <trace-file>"
        );
    }

    Configuration config;

    config.boots = std::stoull(argv[1]);

    if (config.boots == 0 || config.boots > 1000000000ULL) {
        throw std::runtime_error("Invalid boot count");
    }

    const std::string mode = argv[2];

    if (mode == "trace") {
        config.trace_enabled = true;
    } else if (mode == "benchmark") {
        config.trace_enabled = false;
    } else {
        throw std::runtime_error("Unknown simulation mode");
    }

    config.trace_path = argv[3];

    return config;
}

inline void write_header(std::ostream& out)
{
    out << "cycle,reset,"
        << "rax,rcx,rdx,rbx,rsp,rbp,rsi,rdi,"
        << "flags,eip,cs_selector,cs_base,fetch_address,"
        << "commit,halted,unsupported,unsupported_byte,fetch_fault\n";
}

inline void write_state(
    std::ostream& out,
    std::uint64_t cycle,
    bool reset,
    const ArchitecturalState& state
)
{
    out << std::dec << cycle << ',' << reset;

    out << std::hex << std::setfill('0');

    for (const auto value : state.gpr) {
        out << ',' << std::setw(16) << value;
    }

    out << ',' << std::setw(4) << state.flags
        << ',' << std::setw(8) << state.eip
        << ',' << std::setw(4) << state.cs_selector
        << ',' << std::setw(8) << state.cs_base
        << ',' << std::setw(8) << state.fetch_address
        << ',' << state.commit
        << ',' << state.halted
        << ',' << state.unsupported
        << ',' << std::setw(2) << state.unsupported_byte
        << ',' << state.fetch_fault
        << '\n';
}

inline long peak_memory_bytes()
{
    struct rusage usage {};

    if (getrusage(RUSAGE_SELF, &usage) != 0) {
        throw std::runtime_error("getrusage failed");
    }

#ifdef __APPLE__
    return usage.ru_maxrss;
#else
    return usage.ru_maxrss * 1024L;
#endif
}

template <typename Backend>
int run(
    Backend& backend,
    const Configuration& config,
    const std::string& backend_name
)
{
    std::ofstream trace;

    if (config.trace_enabled) {
        trace.open(config.trace_path);

        if (!trace) {
            throw std::runtime_error("Cannot open trace file");
        }

        write_header(trace);
    }

    const std::uint64_t total_cycles =
        config.boots * cycles_per_boot;

    std::uint64_t commits = 0;

    const auto start = std::chrono::steady_clock::now();

    for (std::uint64_t cycle = 0; cycle < total_cycles; ++cycle) {
        const bool reset = (cycle % cycles_per_boot) == 0;

        backend.advance_cycle(reset);

        if (backend.finished()) {
            throw std::runtime_error("Unexpected RTL simulation termination");
        }

        if (backend.committed()) {
            ++commits;
        }

        if (config.trace_enabled) {
            write_state(trace, cycle, reset, backend.sample());
        }
    }

    const auto end = std::chrono::steady_clock::now();

    if (config.trace_enabled) {
        trace.flush();

        if (!trace) {
            throw std::runtime_error("Architectural trace write failed");
        }
    }

    const double seconds =
        std::chrono::duration<double>(end - start).count();

    if (seconds <= 0.0) {
        throw std::runtime_error("Invalid simulation duration");
    }

    std::cout
        << std::setprecision(15)
        << "R3_METRICS "
        << "backend=" << backend_name
        << " cycles=" << total_cycles
        << " commits=" << commits
        << " seconds=" << seconds
        << " cycles_per_second=" << total_cycles / seconds
        << " commits_per_second=" << commits / seconds
        << " peak_memory_bytes=" << peak_memory_bytes()
        << '\n';

    return 0;
}

} // namespace r3

