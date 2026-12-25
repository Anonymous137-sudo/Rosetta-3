#pragma once
#include "arc_model.hpp"
#include "memory_sim.hpp"

namespace r3 {
class Cpu : public ArcModel {
    bool reset_level = true, irq_level = false, nmi_level = false;
public:
    Cpu() {
        write(port::clk, 0);
        write(port::reset, 1);
        write(port::irq_request, 0);
        write(port::irq_vector, 0x20);
        write(port::nmi_request, 0);
        respond({});
        eval();
    }
    void respond(const MemoryResponse& r) {
        write(port::mem_req_ready, r.ready);
        write(port::mem_rsp_valid, r.valid);
        write(port::mem_rsp_fault, r.fault);
        write(port::mem_rsp_rdata, r.rdata);
    }
    MemoryRequest prepare(bool reset, bool irq, bool nmi, bool conservative) {
        // The falling evaluation already settled the response. Re-settle only
        // if a new external input can affect the request before this edge.
        if (conservative || reset != reset_level || irq != irq_level || nmi != nmi_level) {
            write(port::reset, reset_level = reset);
            write(port::irq_request, irq_level = irq);
            write(port::nmi_request, nmi_level = nmi);
#ifdef R3_PHASES
            eval<port::falling>();
#else
            eval();
#endif
        }
        MemoryRequest request;
        request.valid = read(port::mem_req_valid);
        if (request.valid) {
            request.address = read(port::mem_req_address);
            request.write = read(port::mem_req_write);
            request.wdata = read(port::mem_req_wdata);
            request.enables = read(port::mem_req_be);
        }
        return request;
    }
    void rising() {
#ifdef R3_PHASES
        eval<port::rising>();
#else
        write(port::clk, 1);
        eval();
#endif
    }
    void falling(const MemoryResponse& response) {
        respond(response);
#ifdef R3_PHASES
        eval<port::falling>();
#else
        write(port::clk, 0);
        eval();
#endif
    }
    Sample sample(bool trace = true) const {
        r3::Sample state;
        // Counters and termination require only this subset on benchmark runs.
        state.eip = read(port::eip);
        state.commit = read(port::commit_pulse);
        state.halted = read(port::halted);
        state.unsupported = read(port::unsupported_instruction);
        state.fetch_fault = read(port::fetch_fault);
        state.data_fault = read(port::data_fault);
        state.segment_fault = read(port::segment_fault);
        state.pending = read(port::transaction_pending);
        state.entry_complete = read(port::entry_complete);
        state.delivery_failure = read(port::delivery_failure);
        state.diagnostic = read(port::diagnostic);
        if (!trace) return state;
        state.system = {
            read(port::cr0),
            read(port::cr2),
            read(port::cr3),
            read(port::cr4),
            read(port::gdtr_base),
            read(port::gdtr_limit),
            read(port::cs_max),
            read(port::ss_max),
            read(port::ds_max),
            read(port::cs_attr),
            read(port::ss_attr),
            read(port::ds_attr),
            read(port::diagnostic),
            read(port::exception_vector),
            read(port::exception_code),
            read(port::diagnostic_reason),
            read(port::fault_ip),
            read(port::cpl),
            read(port::protected_mode),
            read(port::es_selector),
            read(port::es_base_addr),
            read(port::es_limit),
            read(port::es_rights),
            read(port::fs_selector),
            read(port::fs_base_addr),
            read(port::fs_limit),
            read(port::fs_rights),
            read(port::gs_selector),
            read(port::gs_base_addr),
            read(port::gs_limit),
            read(port::gs_rights),
            read(port::ldtr_selector),
            read(port::ldtr_base_addr),
            read(port::ldtr_limit),
            read(port::ldtr_rights),
            read(port::tr_selector),
            read(port::tr_base_addr),
            read(port::tr_limit),
            read(port::tr_rights)
        };

        state.gpr = {
            read(port::rax), read(port::rcx), read(port::rdx), read(port::rbx),
            read(port::rsp), read(port::rbp), read(port::rsi), read(port::rdi)
        };

        state.flags = read(port::flags);

        state.cs = read(port::cs_selector);
        state.cs_base = read(port::cs_base);

        state.ds = read(port::ds_selector);
        state.ds_base = read(port::ds_base);

        state.fetch = read(port::fetch_physical_address);


        state.unsupported_byte = read(port::unsupported_byte);

        state.divide_error = read(port::divide_error);


        state.ss_selector = read(port::ss_selector);
        state.ss_base = read(port::ss_base);
        state.ss_limit = read(port::ss_limit);
        state.ds_limit = read(port::ds_limit);
        state.irq_ack = read(port::irq_ack);
        state.nmi_ack = read(port::nmi_ack);
        state.nmi_blocked = read(port::nmi_blocked);
        state.nmi_pending = read(port::nmi_pending);
        state.interrupt_shadow = read(port::interrupt_shadow);
        state.iret_complete = read(port::iret_complete);
        state.idtr_base = read(port::idtr_base);
        state.idtr_limit = read(port::idtr_limit);
        state.event_kind = read(port::event_kind);
        state.selected_vector = read(port::selected_vector);
        state.origin_ip = read(port::origin_ip);
        state.saved_ip = read(port::saved_ip);
        state.delivery_state = read(port::delivery_state);
        state.failure_reason = read(port::failure_reason);
        return state;
    }
};
}
