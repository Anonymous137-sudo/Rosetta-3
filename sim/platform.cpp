#include <systemc>
#include "bridge.hpp"
#include "memory_sim.hpp"
#include <cstdlib>
#include <algorithm>

using namespace sc_core;
using r3::Tick;

static std::string option(const char* name, const char* fallback) {
    const char* value = std::getenv(name);
    return value ? value : fallback;
}

static void check(bool ok, const char* what) {
    if (!ok) throw std::runtime_error(what);
}

struct Platform final : sc_module {
    r3::Bridge bus;
    sc_event_queue events{"events"};
    const bool reset_test, irq_test;
#if SC_VERSION_MAJOR < 3
    SC_HAS_PROCESS(Platform);
#endif
    Platform(sc_module_name name, const r3::Configuration& c,
             Tick q, bool fast, const std::string& test)
        : sc_module(name),
          bus(c.image,c.latency,c.ram_size,q,fast,option("R3_PROFILE","0")=="1"),
          reset_test(test=="reset"), irq_test(test=="irq") {
        SC_METHOD(deliver);
        sensitive << events.default_event();
        dont_initialize();
        if (test=="boundary") bus.schedule={bus.window-1,bus.window,bus.window+1};
        else if (irq_test) bus.schedule={std::stoull(option("R3_IRQ_PS","0"))};
        else if (reset_test) bus.schedule={std::stoull(option("R3_RESET_PS","0"))};
        else check(test=="none","Unknown event test");
        for (auto t : bus.schedule) {
            check(t>0,"Invalid event timestamp");
            events.notify(sc_time::from_value(t));
        }
    }
    void deliver() {
        check(bus.markers<bus.schedule.size(),"Extra callback");
        auto t=bus.schedule[bus.markers++];
        check(t==sc_time_stamp().value(),"Wrong event timestamp");
        // No rising edge at or after this event can have been serviced.
        check(bus.calls == (t+5999)/10000,"CPU ran ahead of event");
        if (irq_test) bus.inject_irq = true;
        if (reset_test) {
            check(t%10000==0,"Unaligned platform reset");
            const auto kind=option("R3_RESET_KIND","write");
            const auto& memory=bus.memory;
            if (kind=="write")
                check(memory.pending_write(),"Expected pending store");
            else if (kind=="read")
                check(memory.pending() && !memory.pending_write(),"Expected pending read");
            else if (kind=="after_write")
                check(!memory.pending() && memory.statistics.writes==1,
                      "Expected a completed store");
            else
                throw std::runtime_error("Unknown reset kind");
            bus.inject_reset=true;
        }
        std::cout << "R3_EVENT ps=" << t << " edges=" << bus.calls << '\n';
    }
};

Tick r3::Bridge::deltas() const { return sc_delta_count(); }

void r3::Bridge::sync(Tick target) {
    check(target>=last,"Platform time reversal");
    if (target==last) return;
    std::chrono::steady_clock::time_point start;
    if (profile) start=std::chrono::steady_clock::now();
    while (last<target) {
        const auto to=std::min(target,deadline);
        check(to>last && to-last<=window,"Invalid synchronization interval");
        ++entries;
        ++barriers;
        sc_start(sc_time::from_value(to-last),SC_RUN_TO_TIME);
        check(sc_time_stamp().value()==to && sc_get_status()!=SC_STOPPED,
              "Premature SystemC stop");
        unsigned guard=0;
        while (sc_pending_activity_at_current_time()) {
            check(++guard<=1024,"Nonconverging SystemC deltas");
            ++entries;
            sc_start(SC_ZERO_TIME);
        }
        last=to;
        if (markers<schedule.size()) check(schedule[markers]>last,"Missed event");
        deadline=(last/window+1)*window;
        if (markers<schedule.size()) deadline=std::min(deadline,schedule[markers]);
    }
    if (profile) sync_ns += std::chrono::duration_cast<std::chrono::nanoseconds>(
        std::chrono::steady_clock::now()-start).count();
}

int sc_main(int argc,char** argv) {
    try {
        sc_set_time_resolution(1,SC_PS);
        const auto c=r3::configure(argc,argv);
        const auto q=std::stoull(option("R3_QUANTUM","1"));
        const auto mode=option("R3_MEMORY","conventional");
        check(q==1||q==4||q==16||q==64||q==256,"Invalid quantum");
        check(mode=="direct"||mode=="conventional","Invalid memory path");
        Platform platform("platform",c,q,mode=="direct",option("R3_TEST","none"));
        auto& bus=platform.bus;
        sc_start(SC_ZERO_TIME);
        if (!bus.schedule.empty()) bus.deadline=std::min(bus.window,bus.schedule.front());
        const int rc=drive_native(argc,argv,bus);
        if (rc) return rc;
        check(bus.markers==bus.schedule.size() && !bus.inject_reset,"Undelivered event");
        check(sc_time_stamp().value()==bus.calls*10000,"Unsynchronized end");
        std::cout << "R3_BRIDGE q=" << q
                  << " direct=" << bus.memory.storage.direct
                  << " checks=" << bus.memory.storage.direct_checks
                  << " stores=" << bus.memory.storage.direct_stores
                  << " calls=" << bus.calls << " syncs=" << bus.barriers
                  << " entries=" << bus.entries << " markers=" << bus.markers
                  << " sync_ns=" << bus.sync_ns << " service_ns=" << bus.service_ns << '\n';
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "Platform error: " << e.what() << '\n';
        return 1;
    }
}
