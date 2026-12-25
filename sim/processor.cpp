#include "arc_cpu.hpp"
#ifdef R3_HYBRID
#include "bridge.hpp"
#elif defined(R3_PRECISION)
#include <systemc>
#endif

namespace {
#if defined(R3_PRECISION)
class Backend : public sc_core::sc_module {
    sc_core::sc_clock clock{"clock", sc_core::sc_time(10, sc_core::SC_NS), 0.5,
                            sc_core::sc_time(4, sc_core::SC_NS), true};
    bool reset = true;
    void tick() {
        if (clock.read()) {
            const auto request = cpu.prepare(reset, irq, nmi, true);
            cpu.rising();
            controller.rising_edge(reset, request);
        } else {
            cpu.falling(controller.response);
        }
    }
#else
class Backend {
#endif
    r3::Cpu cpu;
    bool irq = false, nmi = false;
#ifdef R3_HYBRID
    r3::Bridge& bridge;
    r3::MemoryController& controller;
    r3::Tick time = 0;
#else
    r3::MemoryController controller;
#endif
public:
    void interrupts(bool maskable, bool nonmaskable) { irq = maskable; nmi = nonmaskable; }
    r3::MemoryController& memory() { return controller; }
    r3::Sample sample(bool trace) const { return cpu.sample(trace); }
    std::uint64_t evaluation_count() const { return cpu.evaluations; }
#ifdef R3_PRECISION
#if SC_VERSION_MAJOR < 3
    SC_HAS_PROCESS(Backend);
#endif
    Backend(sc_core::sc_module_name name, const r3::Configuration& c)
        : sc_module(name), controller(c.image, c.latency, c.ram_size) {
        SC_METHOD(tick);
        sensitive << clock;
        dont_initialize();
    }
    void advance(bool value) {
        reset = value;
        sc_core::sc_start(sc_core::sc_time(10, sc_core::SC_NS));
    }
    bool finished() const { return sc_core::sc_get_status() == sc_core::SC_STOPPED; }
    bool uses_systemc() const { return true; }
    std::uint64_t delta_count() const { return sc_core::sc_delta_count(); }
#else
    bool finished() const { return false; }
    bool uses_systemc() const { return false; }
#ifdef R3_HYBRID
    explicit Backend(r3::Bridge& b) : bridge(b), controller(b.memory) {}
    std::uint64_t entries() const { return bridge.entries; }
    std::uint64_t delta_count() const { return bridge.deltas(); }
    bool platform_reset() {
        bridge.reach(time);
        const bool value = bridge.inject_reset;
        bridge.inject_reset = false;
        return value;
    }
    void flush() {
        bridge.sync(time);
        if (bridge.calls * 10000 != time) throw std::runtime_error("Clock drift");
    }
    void advance(bool reset) {
        if (reset) bridge.sync(time);
        bridge.reach(time + 4000);
        const auto request = cpu.prepare(reset, irq || bridge.inject_irq, nmi, false);
        if (reset || controller.response.valid || controller.producing(request))
            bridge.sync(time + 4000);
        cpu.rising();
        bridge.edge(reset, request);
        bridge.reach(time + 9000);
        cpu.falling(controller.response);
        time += 10000;
        bridge.reach(time);
    }
#else
    explicit Backend(const r3::Configuration& c) : controller(c.image, c.latency, c.ram_size) {
        controller.storage.direct = true;
    }
    std::uint64_t delta_count() const { return 0; }
    void advance(bool reset) {
        const auto request = cpu.prepare(reset, irq, nmi, false);
        cpu.rising();
        controller.rising_edge(reset, request);
        cpu.falling(controller.response);
    }
#endif
#endif
};
}

#ifdef R3_HYBRID
int drive_native(int argc, char** argv, r3::Bridge& bridge) {
    Backend backend(bridge);
    return r3::run(backend, r3::configure(argc, argv), "hybrid");
}
#else
#ifdef R3_PRECISION
int sc_main(int argc, char** argv)
#else
int main(int argc, char** argv)
#endif
{
    try {
        const auto config = r3::configure(argc, argv);
#ifdef R3_PRECISION
        Backend backend("processor", config);
        return r3::run(backend, config, "systemc");
#else
        Backend backend(config);
        return r3::run(backend, config, "standalone");
#endif
    } catch (const std::exception& e) {
        std::cerr << "Arc simulation failed: " << e.what() << '\n';
        return 1;
    }
}
#endif
