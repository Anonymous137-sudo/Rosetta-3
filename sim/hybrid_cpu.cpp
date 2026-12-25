#include "verilated.h"
#include "Vx86_bus16.h"
#include "memory_sim.hpp"
#include "bridge.hpp"

#if !defined(__APPLE__) || !defined(__aarch64__)
#error "R3-010 requires native macOS ARM64"
#endif

class HybridBackend {
public:
    HybridBackend(
        VerilatedContext& context,
        r3::Bridge& bridge
    )
        : context_(context),
          cpu_(&context_, "processor"),
          bridge_(bridge), memory_(bridge.memory)
    {
        cpu_.clk = 0;
        cpu_.reset = 1;

        cpu_.mem_req_ready = 0;
        cpu_.mem_rsp_valid = 0;
        cpu_.mem_rsp_fault = 0;
        cpu_.mem_rsp_rdata = 0;

        evaluate();
    }

    r3::MemoryController& memory()
    {
        return memory_;
    }

    void advance(bool reset)
    {
        if (reset) bridge_.sync(context_.time());
        cpu_.reset = reset;
        evaluate();

        r3::MemoryRequest request;

        request.valid = cpu_.mem_req_valid;
        request.address = cpu_.mem_req_address;
        request.write = cpu_.mem_req_write;
        request.wdata = cpu_.mem_req_wdata;
        request.enables = cpu_.mem_req_be;

        context_.timeInc(4000);

        bridge_.reach(context_.time());
        if (reset || memory_.response.valid || memory_.producing(request))
            bridge_.sync(context_.time());
        cpu_.clk = 1;
        evaluate();

        bridge_.edge(reset, request);

        const auto& response = memory_.response;

        cpu_.mem_req_ready = response.ready;
        cpu_.mem_rsp_valid = response.valid;
        cpu_.mem_rsp_fault = response.fault;
        cpu_.mem_rsp_rdata = response.rdata;

        evaluate();

        context_.timeInc(5000);
        bridge_.reach(context_.time());

        cpu_.clk = 0;
        evaluate();

        context_.timeInc(1000);
        bridge_.reach(context_.time());

        evaluate();
    }

    std::uint64_t evaluation_count() const { return evaluation_count_; }
    std::uint64_t delta_count() const { return bridge_.deltas(); }
    std::uint64_t entries() const { return bridge_.entries; }
    bool platform_reset() {
        bridge_.reach(context_.time());
        const bool value = bridge_.inject_reset;
        bridge_.inject_reset = false;
        return value;
    }
    void flush() {
        bridge_.sync(context_.time());
        if (bridge_.calls * 10000 != context_.time())
            throw std::runtime_error("Clock drift");
    }
    bool uses_systemc() const { return false; }

    bool finished() const
    {
        return context_.gotFinish();
    }

    r3::Sample sample() const
    {
        r3::Sample state;

        state.gpr = {
            cpu_.rax, cpu_.rcx, cpu_.rdx, cpu_.rbx,
            cpu_.rsp, cpu_.rbp, cpu_.rsi, cpu_.rdi
        };

        state.flags = cpu_.flags;
        state.eip = cpu_.eip;

        state.cs = cpu_.cs_selector;
        state.cs_base = cpu_.cs_base;

        state.ds = cpu_.ds_selector;
        state.ds_base = cpu_.ds_base;

        state.fetch = cpu_.fetch_physical_address;

        state.commit = cpu_.commit_pulse;
        state.halted = cpu_.halted;

        state.unsupported = cpu_.unsupported_instruction;
        state.unsupported_byte = cpu_.unsupported_byte;

        state.fetch_fault = cpu_.fetch_fault;
        state.data_fault = cpu_.data_fault;
        state.segment_fault = cpu_.segment_fault;
        state.divide_error = cpu_.divide_error;

        state.pending = cpu_.transaction_pending;

        state.ss_selector = cpu_.ss_selector;
        state.ss_base = cpu_.ss_base;
        state.ss_limit = cpu_.ss_limit;
        state.ds_limit = cpu_.ds_limit;
        return state;
    }

    void finalize()
    {
        cpu_.final();
    }

private:
    void evaluate()
    {
        cpu_.eval();
        ++evaluation_count_;
    }

    std::uint64_t evaluation_count_ = 0;
    VerilatedContext& context_;
    Vx86_bus16 cpu_;
    r3::Bridge& bridge_;
    r3::MemoryController& memory_;
};

int drive_native(int argc, char** argv, r3::Bridge& bridge)
{
    try {
        VerilatedContext context;

        context.threads(1);
        context.commandArgs(argc, argv);

        const auto config = r3::configure(argc, argv);

        HybridBackend backend(context, bridge);

        const int result = r3::run(
            backend,
            config,
            "hybrid"
        );

        backend.finalize();

        return result;
    } catch (const std::exception& error) {
        std::cerr << "Hybrid memory simulation failure: "
                  << error.what() << '\n';

        return 1;
    }
}
