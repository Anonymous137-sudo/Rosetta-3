#include "verilated.h"
#include "Vx86_observe16.h"
#include "simulation.hpp"

#include <cstdint>
#include <exception>
#include <iostream>

#if !defined(__APPLE__) || !defined(__aarch64__)
#error "R3-009A requires native macOS ARM64"
#endif

class StandaloneBackend {
public:
    explicit StandaloneBackend(VerilatedContext& context)
        : context_(context),
          processor_(&context_, "processor")
    {
        processor_.clk = 0;
        processor_.reset = 1;
        processor_.eval();
    }

    void advance_cycle(bool reset_value)
    {
        processor_.reset = reset_value;
        processor_.eval();

        context_.timeInc(4000);

        processor_.clk = 1;
        processor_.eval();

        context_.timeInc(5000);

        processor_.clk = 0;
        processor_.eval();

        context_.timeInc(1000);
        processor_.eval();
    }

    bool committed() const
    {
        return processor_.commit_pulse;
    }

    bool finished() const
    {
        return context_.gotFinish();
    }

    r3::ArchitecturalState sample() const
    {
        r3::ArchitecturalState state;

        state.gpr = {
            processor_.rax,
            processor_.rcx,
            processor_.rdx,
            processor_.rbx,
            processor_.rsp,
            processor_.rbp,
            processor_.rsi,
            processor_.rdi
        };

        state.flags = processor_.flags;
        state.eip = processor_.eip;
        state.cs_selector = processor_.cs_selector;
        state.cs_base = processor_.cs_base;
        state.fetch_address = processor_.fetch_physical_address;

        state.commit = processor_.commit_pulse;
        state.halted = processor_.halted;
        state.unsupported = processor_.unsupported_instruction;
        state.unsupported_byte = processor_.unsupported_byte;
        state.fetch_fault = processor_.fetch_fault;

        return state;
    }

    void finalize()
    {
        processor_.final();
    }

private:
    VerilatedContext& context_;
    Vx86_observe16 processor_;
};

int main(int argc, char** argv)
{
    try {
        VerilatedContext context;

        context.commandArgs(argc, argv);

        const auto config = r3::parse_arguments(argc, argv);

        StandaloneBackend backend(context);

        const int result = r3::run(
            backend,
            config,
            "standalone"
        );

        backend.finalize();

        return result;
    } catch (const std::exception& error) {
        std::cerr << "Standalone simulation failure: "
                  << error.what() << '\n';

        return 1;
    }
}

