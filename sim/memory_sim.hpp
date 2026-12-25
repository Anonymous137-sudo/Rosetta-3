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
    bool diagnostic{};
    std::array<std::uint32_t, 39> system{};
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
    std::uint32_t irq_ack{};
    std::uint32_t nmi_ack{};
    std::uint32_t nmi_blocked{};
    std::uint32_t nmi_pending{};
    std::uint32_t interrupt_shadow{};
    std::uint32_t entry_complete{};
    std::uint32_t iret_complete{};
    std::uint32_t delivery_failure{};
    std::uint32_t idtr_base{};
    std::uint32_t idtr_limit{};
    std::uint32_t event_kind{};
    std::uint32_t selected_vector{};
    std::uint32_t origin_ip{};
    std::uint32_t saved_ip{};
    std::uint32_t delivery_state{};
    std::uint32_t failure_reason{};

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

inline bool extended_trace() {
    static const bool enabled = std::getenv("R3_SYSTEM_TRACE") != nullptr;
    return enabled;
}

inline void write_header(std::ostream& out)
{
    out << "boot,cycle,reset,"
        << "rax,rcx,rdx,rbx,rsp,rbp,rsi,rdi,"
        << "flags,eip,cs,cs_base,ds,ds_base,fetch,"
        << "commit,halted,unsupported,unsupported_byte,"
        << "fetch_fault,data_fault,segment_fault,divide_error,pending,"
        << "accepted,completed,writes,faults,cancelled,"
        << "ram201,ram202,ram203,ram204,ram301,ram302,irq_ack,nmi_ack,nmi_blocked,nmi_pending,interrupt_shadow,entry_complete,iret_complete,delivery_failure,idtr_base,idtr_limit,event_kind,selected_vector,origin_ip,saved_ip,delivery_state,failure_reason,ss_selector,ss_base,ss_limit,ds_limit";
    if (extended_trace()) out << ",cr0,cr2,cr3,cr4,gdtr_base,gdtr_limit,cs_max,ss_max,ds_max,cs_attr,ss_attr,ds_attr,diagnostic,exception_vector,exception_code,diagnostic_reason,fault_ip,cpl,protected_mode,es_selector,es_base_addr,es_limit,es_rights,fs_selector,fs_base_addr,fs_limit,fs_rights,gs_selector,gs_base_addr,gs_limit,gs_rights,ldtr_selector,ldtr_base_addr,ldtr_limit,ldtr_rights,tr_selector,tr_base_addr,tr_limit,tr_rights";
    out << '\n';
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

    out << std::hex
        << ',' << state.irq_ack
        << ',' << state.nmi_ack
        << ',' << state.nmi_blocked
        << ',' << state.nmi_pending
        << ',' << state.interrupt_shadow
        << ',' << state.entry_complete
        << ',' << state.iret_complete
        << ',' << state.delivery_failure
        << ',' << state.idtr_base
        << ',' << state.idtr_limit
        << ',' << state.event_kind
        << ',' << state.selected_vector
        << ',' << state.origin_ip
        << ',' << state.saved_ip
        << ',' << state.delivery_state
        << ',' << state.failure_reason
        << ',' << state.ss_selector
        << ',' << state.ss_base
        << ',' << state.ss_limit
        << ',' << state.ds_limit;
    if (extended_trace()) for (const auto value : state.system) out << ',' << value;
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
    const auto* fixture = std::getenv("R3_RAM");
    if (fixture) memory.storage.load_ram(fixture);
    auto number = [](const char* key, std::uint64_t fallback) -> std::uint64_t {
        const char* value = std::getenv(key);
        return value ? std::stoull(value) : fallback;
    };
    const auto irq_ps = number("R3_IRQ_PS", UINT64_MAX);
    const auto nmi_cycle = number("R3_NMI_CYCLE", UINT64_MAX);
    const auto reset_edge = number("R3_CANCEL_CYCLE", UINT64_MAX);
    const auto end_ip = number("R3_HALT_IP", UINT64_MAX);
    const auto stop_entry = number("R3_STOP_ENTRY", 0);
    const auto stop_reset = number("R3_STOP_RESET", 0);
    const auto second_nmi = number("R3_SECOND_NMI", UINT64_MAX);
    memory.fault_word = number("R3_FAULT_WORD", 0);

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
            fixture ? 4000ULL : 100ULL * (config.latency + 2ULL);

        for (std::uint64_t cycle = 0;
             cycle < cycle_limit;
             ++cycle) {
            bool reset = cycle == 0 || cycle == reset_edge;
            // Hybrid IRQ timestamps are delivered by the SystemC event queue.
#ifdef R3_HYBRID
            const bool irq = false;
#else
            const bool irq = cycle * 10000 + 4000 >= irq_ps;
#endif
            backend.interrupts(irq, cycle == nmi_cycle || cycle == second_nmi);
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
            const auto sample = backend.sample(trace_enabled);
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
                          sample.data_fault || sample.segment_fault || sample.diagnostic || sample.delivery_failure;

            if (sample.commit) {
                ++commits;
            }

            if (trace_enabled) {
                // Check segment state on every trace edge.
                if (!extended_trace() && (sample.ss_selector || sample.ss_base != R3_EXPECT_SS_BASE || sample.ss_limit != 0xffff ||
                    sample.ds_limit != 0xffff || sample.ds || sample.ds_base))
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

            if (sample.pending != memory.pending())
                throw std::runtime_error("Outstanding transaction disagreement");
            if ((sample.halted && (end_ip == UINT64_MAX || sample.eip == end_ip)) ||
                (stop_entry && sample.entry_complete) ||
                (stop_reset && cycle == reset_edge) ||
                sample.unsupported ||
                sample.fetch_fault ||
                sample.data_fault ||
                sample.segment_fault || sample.diagnostic || sample.delivery_failure) {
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
