#include <systemc>

#include "verilated.h"
#include "Vx86_observe16.h"
#include "simulation.hpp"

#include <cstdint>
#include <exception>
#include <iostream>
#include <type_traits>

#if !defined(__APPLE__) || !defined(__aarch64__)
#error "R3-009A requires native macOS ARM64"
#endif

static_assert(
    std::is_base_of_v<sc_core::sc_module, Vx86_observe16>,
    "The generated processor must be a SystemC module"
);

class SystemCBackend {
public:
    sc_core::sc_clock clock;

    sc_core::sc_signal<bool> reset;

    sc_core::sc_signal<std::uint64_t> rax;
    sc_core::sc_signal<std::uint64_t> rcx;
    sc_core::sc_signal<std::uint64_t> rdx;
    sc_core::sc_signal<std::uint64_t> rbx;
    sc_core::sc_signal<std::uint64_t> rsp;
    sc_core::sc_signal<std::uint64_t> rbp;
    sc_core::sc_signal<std::uint64_t> rsi;
    sc_core::sc_signal<std::uint64_t> rdi;

    sc_core::sc_signal<std::uint32_t> flags;
    sc_core::sc_signal<std::uint32_t> eip;
    sc_core::sc_signal<std::uint32_t> cs_selector;
    sc_core::sc_signal<std::uint32_t> cs_base;
    sc_core::sc_signal<std::uint32_t> fetch_address;

    sc_core::sc_signal<bool> commit;
    sc_core::sc_signal<bool> halted;
    sc_core::sc_signal<bool> unsupported;
    sc_core::sc_signal<std::uint32_t> unsupported_byte;
    sc_core::sc_signal<bool> fetch_fault;

    Vx86_observe16 processor;

    SystemCBackend()
        : clock(
              "processor_clock",
              sc_core::sc_time(10, sc_core::SC_NS),
              0.5,
              sc_core::sc_time(4, sc_core::SC_NS),
              true
          ),
          processor("processor")
    {
        processor.clk(clock);
        processor.reset(reset);

        processor.rax(rax);
        processor.rcx(rcx);
        processor.rdx(rdx);
        processor.rbx(rbx);
        processor.rsp(rsp);
        processor.rbp(rbp);
        processor.rsi(rsi);
        processor.rdi(rdi);

        processor.flags(flags);
        processor.eip(eip);
        processor.cs_selector(cs_selector);
        processor.cs_base(cs_base);
        processor.fetch_physical_address(fetch_address);

        processor.commit_pulse(commit);
        processor.halted(halted);
        processor.unsupported_instruction(unsupported);
        processor.unsupported_byte(unsupported_byte);
        processor.fetch_fault(fetch_fault);
    }

    void advance_cycle(bool reset_value)
    {
        reset.write(reset_value);

        sc_core::sc_start(
            sc_core::sc_time(10, sc_core::SC_NS)
        );
    }

    bool committed() const
    {
        return commit.read();
    }

    bool finished() const
    {
        return Verilated::gotFinish() ||
               sc_core::sc_get_status() == sc_core::SC_STOPPED;
    }

    r3::ArchitecturalState sample() const
    {
        r3::ArchitecturalState state;

        state.gpr = {
            rax.read(),
            rcx.read(),
            rdx.read(),
            rbx.read(),
            rsp.read(),
            rbp.read(),
            rsi.read(),
            rdi.read()
        };

        state.flags = flags.read();
        state.eip = eip.read();
        state.cs_selector = cs_selector.read();
        state.cs_base = cs_base.read();
        state.fetch_address = fetch_address.read();

        state.commit = commit.read();
        state.halted = halted.read();
        state.unsupported = unsupported.read();
        state.unsupported_byte = unsupported_byte.read();
        state.fetch_fault = fetch_fault.read();

        return state;
    }
};

int sc_main(int argc, char** argv)
{
    try {
        Verilated::commandArgs(argc, argv);

        const auto config = r3::parse_arguments(argc, argv);

        SystemCBackend backend;

        const int result = r3::run(
            backend,
            config,
            "systemc"
        );

        backend.processor.final();

        return result;
    } catch (const std::exception& error) {
        std::cerr << "SystemC simulation failure: "
                  << error.what() << '\n';

        return 1;
    }
}
