#pragma once

#include "physical_memory.hpp"
#include "performance.hpp"

#include <array>
#include <cstdlib>

#ifndef R3_EXPECT_SS_BASE
#define R3_EXPECT_SS_BASE 0u
#endif
#include <chrono>
#include <cstdint>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string>

#include <sys/resource.h>

namespace r3 {

struct Sample {
    std::array<std::uint64_t, 8> gpr{};

    std::uint32_t flags{};
    std::uint32_t eip{};

    std::uint32_t cs{};
    std::uint32_t cs_base{};

    std::uint32_t ds{};
    std::uint32_t ds_base{};
    std::uint32_t ss_selector{}, ss_base{}, ss_limit{}, ds_limit{};

    std::uint32_t fetch{};

    bool commit{};
    bool halted{};
    bool unsupported{};

    std::uint32_t unsupported_byte{};

    bool fetch_fault{};
    bool data_fault{};
    bool segment_fault{};
    bool divide_error{};
    bool pending{};
};

struct Configuration {
    std::string mode;
    std::string image;
    std::string trace;

    unsigned latency{};
    std::uint64_t boots{};
    std::size_t ram_size{};
};

inline Configuration configure(int argc, char** argv)
{
    if (argc != 7) {
        throw std::runtime_error(
            "Expected mode image trace latency boots ram_size"
        );
    }

    Configuration result;

    result.mode = argv[1];
    result.image = argv[2];
    result.trace = argv[3];

    result.latency = std::stoul(argv[4]);
    result.boots = std::stoull(argv[5]);
    result.ram_size = std::stoull(argv[6]);

    if (result.boots == 0 ||
        result.boots > 10000000ULL) {
        throw std::runtime_error("Invalid boot count");
    }

    if (result.mode != "trace" &&
        result.mode != "benchmark" &&
        result.mode != "cancel") {
        throw std::runtime_error("Invalid simulation mode");
    }

    return result;
}

inline void initialize(PhysicalMemory& memory)
{
    memory.initialize_ram(0x201, 0xFF);
    memory.initialize_ram(0x202, 0x7F);
}

inline void memory_unit_tests(const std::string& image, bool direct)
{
    PhysicalMemory memory(image);
    memory.direct = direct;

    auto check = [](bool condition, const char* text) {
        if (!condition) {
            throw std::runtime_error(text);
        }
    };

    MemoryRequest request;

    request.valid = true;
    request.address = 0x101;
    request.enables = 3;
    request.write = true;
    request.wdata = 0x1234;

    memory.complete_write(request);

    check(
        memory.inspect_ram(0x101) == 0x34 &&
        memory.inspect_ram(0x102) == 0x12,
        "Little-endian word write failed"
    );

    request.write = false;

    check(
        memory.evaluate(request).rdata == 0x1234,
        "Word read failed"
    );

    request.write = true;
    request.enables = 1;
    request.wdata = 0x00AB;

    memory.complete_write(request);

    check(
        memory.inspect_ram(0x101) == 0xAB &&
        memory.inspect_ram(0x102) == 0x12,
        "Low byte enable failed"
    );

    request.enables = 2;
    request.wdata = 0xCD00;

    memory.complete_write(request);

    check(
        memory.inspect_ram(0x101) == 0xAB &&
        memory.inspect_ram(0x102) == 0xCD,
        "High byte enable failed"
    );

    request.write = false;

    check(
        memory.evaluate(request).rdata == 0xCD00,
        "High byte read failed"
    );

    request.enables = 1;

    check(
        memory.evaluate(request).rdata == 0x00AB,
        "Low byte read failed"
    );

    request.address = 0xFFFFFFF0u;
    request.write = true;

    check(
        memory.evaluate(request).fault,
        "ROM write was accepted"
    );

    request.address = 0x00100000u;
    request.write = false;

    check(
        memory.evaluate(request).fault,
        "Unmapped read was accepted"
    );

    request.write = true;

    check(
        memory.evaluate(request).fault,
        "Unmapped write was accepted"
    );

    memory.initialize_ram(0xFFFFF, 0x5A);

    request.address = 0xFFFFF;
    request.enables = 3;

    check(
        memory.evaluate(request).fault,
        "Cross-boundary write was accepted"
    );

    check(
        memory.inspect_ram(0xFFFFF) == 0x5A,
        "Cross-boundary access modified RAM"
    );

    request.write = false;

    check(
        memory.evaluate(request).fault,
        "Cross-boundary read was accepted"
    );

    request.address = 0xFFFFFFFFu;

    check(
        memory.evaluate(request).fault,
        "Address overflow was accepted"
    );

    request.enables = 0;

    check(
        memory.evaluate(request).fault,
        "Empty byte mask was accepted"
    );

    std::cout << "R3_MEMORY_UNIT_PASS\n";
}

inline void write_header(std::ostream& out)
{
    out << "boot,cycle,reset,"
        << "rax,rcx,rdx,rbx,rsp,rbp,rsi,rdi,"
        << "flags,eip,cs,cs_base,ds,ds_base,fetch,"
        << "commit,halted,unsupported,unsupported_byte,"
        << "fetch_fault,data_fault,segment_fault,divide_error,pending,"
        << "accepted,completed,writes,faults,cancelled,"
        << "ram201,ram202,ram203,ram204,ram301,ram302\n";
}

inline void write_sample(
    std::ostream& out,
    std::uint64_t boot,
    std::uint64_t cycle,
    bool reset,
    const Sample& state,
    const MemoryController& memory
)
{
    out << std::dec
        << boot << ','
        << cycle << ','
        << reset;

    out << std::hex;

    for (const auto value : state.gpr) {
        out << ',' << value;
    }

    out << ',' << state.flags
        << ',' << state.eip
        << ',' << state.cs
        << ',' << state.cs_base
        << ',' << state.ds
        << ',' << state.ds_base
        << ',' << state.fetch
        << ',' << state.commit
        << ',' << state.halted
        << ',' << state.unsupported
        << ',' << state.unsupported_byte
        << ',' << state.fetch_fault
        << ',' << state.data_fault
        << ',' << state.segment_fault
        << ',' << state.divide_error
        << ',' << state.pending;

    const auto& stats = memory.statistics;

    out << std::dec
        << ',' << stats.accepted
        << ',' << stats.completed
        << ',' << stats.writes
        << ',' << stats.faults
        << ',' << stats.cancelled;

    for (const auto address :
         {0x201u, 0x202u, 0x203u, 0x204u, 0x301u, 0x302u}) {
        out << ',' << std::hex
            << static_cast<unsigned>(
                memory.storage.inspect_ram(address)
            );
    }

    out << '\n';
}

template <typename Backend>
int run(
    Backend& backend,
    const Configuration& config,
    const std::string& backend_name
)
{
    auto& memory = backend.memory();

    initialize(memory.storage);

    memory_unit_tests(config.image, memory.storage.direct);
    if (config.mode != "benchmark") {
        memory.journal.open(config.trace + ".bus");
        if (!memory.journal) throw std::runtime_error("Cannot open bus journal");
    }

    const bool trace_enabled =
        config.mode != "benchmark";

    std::ofstream trace;

    if (trace_enabled) {
        trace.open(config.trace);

        if (!trace) {
            throw std::runtime_error("Cannot create trace");
        }

        write_header(trace);
    }

    std::uint64_t total_cycles = 0;
    std::uint64_t reset_cycles = 0;
    std::uint64_t commits = 0;

    bool cancellation_exercised = false;
#ifndef R3_HYBRID
    // For trace tests, match the platform reset event at a 10 ns boundary.
    const auto* test_kind = std::getenv("R3_TEST");
    const auto* event_time = std::getenv("R3_RESET_PS");
    const bool inject = config.mode == "trace" && test_kind &&
                        std::string(test_kind) == "reset";
    const auto reset_ps = inject && event_time ? std::stoull(event_time) : 0ULL;
    if (inject && (!reset_ps || reset_ps % 10000 || config.boots != 1))
        throw std::runtime_error("Invalid trace reset schedule");
#endif

    PerformanceCounters performance;
    const auto initial_deltas = backend.delta_count();
    const auto initial_evaluations = backend.evaluation_count();
    const auto initial_stats = memory.statistics;
    bool was_halted = false;
    bool was_stopped = false;

    performance.begin();
    const auto start = std::chrono::steady_clock::now();

    for (std::uint64_t boot = 0; boot < config.boots; ++boot) {
        bool terminated = false;

        const std::uint64_t cycle_limit =
            100ULL * (config.latency + 2ULL);

        for (std::uint64_t cycle = 0;
             cycle < cycle_limit;
             ++cycle) {
            bool reset = cycle == 0;
#ifdef R3_HYBRID
            if (backend.platform_reset()) reset = true;
#else
            if (inject && cycle == reset_ps / 10000) reset = true;
#endif

            if (config.mode == "cancel" &&
                !cancellation_exercised &&
                memory.pending_write()) {
                reset = true;
                cancellation_exercised = true;
            }

            // A ready response makes progress on this edge.
            const bool waiting = memory.pending() && !memory.response.valid;
#ifdef R3_PROFILE_TIMING
            const auto advance_start = PerformanceCounters::Clock::now();
#endif
            backend.advance(reset);
#ifdef R3_PROFILE_TIMING
            performance.advance_seconds += std::chrono::duration<double>(
                PerformanceCounters::Clock::now() - advance_start
            ).count();
#endif

            ++total_cycles;

            if (reset) {
                ++reset_cycles;
            }

            if (backend.finished()) {
                throw std::runtime_error(
                    "Unexpected simulation termination"
                );
            }

#ifdef R3_PROFILE_TIMING
            const auto observation_start = PerformanceCounters::Clock::now();
#endif
            const auto sample = backend.sample();
#ifdef R3_PROFILE_TIMING
            performance.observation_seconds += std::chrono::duration<double>(
                PerformanceCounters::Clock::now() - observation_start
            ).count();
#endif
            performance.account_cycle(
                reset, sample.commit, waiting, was_halted, was_stopped
            );
            was_halted = sample.halted;
            was_stopped = sample.unsupported || sample.fetch_fault ||
                          sample.data_fault || sample.segment_fault || sample.divide_error;

            if (sample.commit) {
                ++commits;
            }

            if (trace_enabled) {
                // Check segment state on every trace edge.
                if (sample.ss_selector || sample.ss_base != R3_EXPECT_SS_BASE || sample.ss_limit != 0xffff ||
                    sample.ds_limit != 0xffff || sample.ds || sample.ds_base)
                    throw std::runtime_error("Unexpected DS/SS state");
                write_sample(
                    trace,
                    boot,
                    cycle,
                    reset,
                    sample,
                    memory
                );
            }

            if (sample.halted ||
                sample.unsupported ||
                sample.fetch_fault ||
                sample.data_fault ||
                sample.segment_fault || sample.divide_error) {
                terminated = true;
                break;
            }
        }

        if (!terminated) {
            throw std::runtime_error(
                "Processor failed to reach a terminal state"
            );
        }
    }

#ifdef R3_HYBRID
    backend.flush();
#endif
    const auto stop = std::chrono::steady_clock::now();
    performance.finish();
    performance.rtl_evaluations = backend.evaluation_count() - initial_evaluations;
    if (backend.uses_systemc()) {
        performance.kernel_entries = total_cycles;
        performance.systemc_delta_cycles = backend.delta_count() - initial_deltas;
        performance.memory_process_activations =
            memory.statistics.rising_edges - initial_stats.rising_edges;
    }

#ifdef R3_HYBRID
    performance.kernel_entries = backend.entries();
    performance.systemc_delta_cycles = backend.delta_count() - initial_deltas;
#endif
    if (trace_enabled) {
        memory.journal.close();
        if (!memory.journal) throw std::runtime_error("Journal failure");
        memory.storage.snapshot(config.trace + ".ram");
    }
    const double seconds =
        std::chrono::duration<double>(stop - start).count();

    if (seconds <= 0.0) {
        throw std::runtime_error("Invalid simulation duration");
    }

    if (config.mode == "cancel" &&
        !cancellation_exercised) {
        throw std::runtime_error(
            "Store cancellation was not exercised"
        );
    }

    if (trace_enabled) {
        trace.flush();

        if (!trace) {
            throw std::runtime_error("Trace write failed");
        }
    }

    struct rusage usage {};

    if (getrusage(RUSAGE_SELF, &usage) != 0) {
        throw std::runtime_error("getrusage failed");
    }

    const auto& stats = memory.statistics;

    if (stats.accepted != stats.completed + stats.cancelled) {
        throw std::runtime_error(
            "Unbalanced transaction accounting"
        );
    }

    performance.memory_transactions = stats.completed - initial_stats.completed;
    performance.read_bytes = stats.read_bytes - initial_stats.read_bytes;
    performance.write_bytes = stats.write_bytes - initial_stats.write_bytes;
    if (performance.cycles != total_cycles || performance.commits != commits ||
        performance.resets != reset_cycles) {
        throw std::runtime_error("OPT-001 accounting disagreement");
    }
    performance.print();
    const auto active_cycles = performance.useful_cycles;

    std::cout
        << std::setprecision(15)
        << "R3_MEMORY_METRICS "
        << "backend=" << backend_name
        << " cycles=" << total_cycles
        << " active_cycles=" << active_cycles
        << " reset_cycles=" << reset_cycles
        << " commits=" << commits
        << " accepted=" << stats.accepted
        << " completed=" << stats.completed
        << " writes=" << stats.writes
        << " faults=" << stats.faults
        << " cancelled=" << stats.cancelled
        << " seconds=" << seconds
        << " cycles_per_second=" << total_cycles / seconds
        << " active_cycles_per_second=" << active_cycles / seconds
        << " commits_per_second=" << commits / seconds
        << " transactions_per_second=" << stats.completed / seconds
        << " peak_memory_bytes=" << usage.ru_maxrss
        << '\n';

    return 0;
}

} // namespace r3
