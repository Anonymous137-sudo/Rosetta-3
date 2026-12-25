#include <systemc>

#include "verilated.h"
#include "Vx86_bus16.h"
#include "memory_sim.hpp"

#include <type_traits>

#if !defined(__APPLE__) || !defined(__aarch64__)
#error "R3-010 requires native macOS ARM64"
#endif

static_assert(
    std::is_base_of_v<sc_core::sc_module, Vx86_bus16>,
    "Expected Verilator SystemC generation"
);

class MemoryDevice : public sc_core::sc_module {
public:
    sc_core::sc_in<bool> clk;
    sc_core::sc_in<bool> reset;

    sc_core::sc_in<bool> req_valid;
    sc_core::sc_in<bool> req_write;

    sc_core::sc_in<std::uint32_t> req_address;
    sc_core::sc_in<std::uint32_t> req_wdata;
    sc_core::sc_in<std::uint32_t> req_be;

    sc_core::sc_out<bool> req_ready;
    sc_core::sc_out<bool> rsp_valid;
    sc_core::sc_out<bool> rsp_fault;

    sc_core::sc_out<std::uint32_t> rsp_rdata;

    r3::MemoryController controller;

    SC_HAS_PROCESS(MemoryDevice);

    MemoryDevice(
        sc_core::sc_module_name name,
        const r3::Configuration& config
    )
        : sc_core::sc_module(name),
          controller(
              config.image,
              config.latency,
              config.ram_size
          )
    {
        SC_METHOD(tick);

        sensitive << clk.pos();

        dont_initialize();
    }

private:
    void tick()
    {
        r3::MemoryRequest request;

        request.valid = req_valid.read();
        request.write = req_write.read();
        request.address = req_address.read();

        request.wdata =
            static_cast<std::uint16_t>(req_wdata.read());

        request.enables =
            static_cast<std::uint8_t>(req_be.read());

        controller.rising_edge(reset.read(), request);

        const auto& response = controller.response;

        req_ready.write(response.ready);
        rsp_valid.write(response.valid);
        rsp_fault.write(response.fault);
        rsp_rdata.write(response.rdata);
    }
};

class SystemCBackend {
public:
    sc_core::sc_clock clock;

    sc_core::sc_signal<bool> reset;

    sc_core::sc_signal<bool> req_valid;
    sc_core::sc_signal<bool> req_ready;
    sc_core::sc_signal<bool> req_write;

    sc_core::sc_signal<std::uint32_t> req_address;
    sc_core::sc_signal<std::uint32_t> req_wdata;
    sc_core::sc_signal<std::uint32_t> req_be;

    sc_core::sc_signal<bool> rsp_valid;
    sc_core::sc_signal<bool> rsp_fault;

    sc_core::sc_signal<std::uint32_t> rsp_rdata;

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

    sc_core::sc_signal<std::uint32_t> cs;
    sc_core::sc_signal<std::uint32_t> cs_base;
    sc_core::sc_signal<std::uint32_t> ds;
    sc_core::sc_signal<std::uint32_t> ds_base;
    sc_core::sc_signal<std::uint32_t> ss_selector;
    sc_core::sc_signal<std::uint32_t> ss_base;
    sc_core::sc_signal<std::uint32_t> ss_limit;
    sc_core::sc_signal<std::uint32_t> ds_limit;

    sc_core::sc_signal<std::uint32_t> fetch;

    sc_core::sc_signal<bool> commit;
    sc_core::sc_signal<bool> halted;
    sc_core::sc_signal<bool> unsupported;

    sc_core::sc_signal<std::uint32_t> unsupported_byte;

    sc_core::sc_signal<bool> fetch_fault;
    sc_core::sc_signal<bool> data_fault;
    sc_core::sc_signal<bool> segment_fault;
    sc_core::sc_signal<bool> divide_error;
    sc_core::sc_signal<bool> pending;

    Vx86_bus16 cpu;
    MemoryDevice device;

    explicit SystemCBackend(const r3::Configuration& config)
        : clock(
              "clock",
              sc_core::sc_time(10, sc_core::SC_NS),
              0.5,
              sc_core::sc_time(4, sc_core::SC_NS),
              true
          ),
          cpu("processor"),
          device("physical_memory", config)
    {
        cpu.clk(clock);
        cpu.reset(reset);

        cpu.mem_req_valid(req_valid);
        cpu.mem_req_ready(req_ready);
        cpu.mem_req_address(req_address);
        cpu.mem_req_write(req_write);
        cpu.mem_req_wdata(req_wdata);
        cpu.mem_req_be(req_be);

        cpu.mem_rsp_valid(rsp_valid);
        cpu.mem_rsp_fault(rsp_fault);
        cpu.mem_rsp_rdata(rsp_rdata);

        cpu.rax(rax);
        cpu.rcx(rcx);
        cpu.rdx(rdx);
        cpu.rbx(rbx);
        cpu.rsp(rsp);
        cpu.rbp(rbp);
        cpu.rsi(rsi);
        cpu.rdi(rdi);

        cpu.flags(flags);
        cpu.eip(eip);

        cpu.cs_selector(cs);
        cpu.cs_base(cs_base);

        cpu.ds_selector(ds);
        cpu.ds_base(ds_base);
        cpu.ss_selector(ss_selector);
        cpu.ss_base(ss_base);
        cpu.ss_limit(ss_limit);
        cpu.ds_limit(ds_limit);

        cpu.fetch_physical_address(fetch);

        cpu.commit_pulse(commit);
        cpu.halted(halted);

        cpu.unsupported_instruction(unsupported);
        cpu.unsupported_byte(unsupported_byte);

        cpu.fetch_fault(fetch_fault);
        cpu.data_fault(data_fault);
        cpu.segment_fault(segment_fault);
        cpu.divide_error(divide_error);

        cpu.transaction_pending(pending);

        device.clk(clock);
        device.reset(reset);

        device.req_valid(req_valid);
        device.req_ready(req_ready);
        device.req_address(req_address);
        device.req_write(req_write);
        device.req_wdata(req_wdata);
        device.req_be(req_be);

        device.rsp_valid(rsp_valid);
        device.rsp_fault(rsp_fault);
        device.rsp_rdata(rsp_rdata);
    }

    r3::MemoryController& memory()
    {
        return device.controller;
    }

    void advance(bool reset_value)
    {
        reset.write(reset_value);

        sc_core::sc_start(
            sc_core::sc_time(10, sc_core::SC_NS)
        );
    }
    std::uint64_t delta_count() const {
        return static_cast<std::uint64_t>(sc_core::sc_delta_count());
    }
    std::uint64_t evaluation_count() const
    {
        return 0;
    }

    bool uses_systemc() const
    {
        return true;
    }
    bool finished() const
    {
        return Verilated::gotFinish() ||
               sc_core::sc_get_status() == sc_core::SC_STOPPED;
    }

    r3::Sample sample() const
    {
        r3::Sample state;

        state.gpr = {
            rax.read(), rcx.read(), rdx.read(), rbx.read(),
            rsp.read(), rbp.read(), rsi.read(), rdi.read()
        };

        state.flags = flags.read();
        state.eip = eip.read();

        state.cs = cs.read();
        state.cs_base = cs_base.read();

        state.ds = ds.read();
        state.ds_base = ds_base.read();

        state.fetch = fetch.read();

        state.commit = commit.read();
        state.halted = halted.read();

        state.unsupported = unsupported.read();
        state.unsupported_byte = unsupported_byte.read();

        state.fetch_fault = fetch_fault.read();
        state.data_fault = data_fault.read();
        state.segment_fault = segment_fault.read();
        state.divide_error = divide_error.read();

        state.pending = pending.read();

        state.ss_selector = ss_selector.read();
        state.ss_base = ss_base.read();
        state.ss_limit = ss_limit.read();
        state.ds_limit = ds_limit.read();
        return state;
    }
};

int sc_main(int argc, char** argv)
{
    try {
        Verilated::commandArgs(argc, argv);

        const auto config = r3::configure(argc, argv);

        SystemCBackend backend(config);

        const int result = r3::run(
            backend,
            config,
            "systemc"
        );

        backend.cpu.final();

        return result;
    } catch (const std::exception& error) {
        std::cerr << "SystemC memory simulation failure: "
                  << error.what() << '\n';

        return 1;
    }
}
