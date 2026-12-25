#pragma once
#include "physical_memory.hpp"
#include <chrono>
#include <limits>
#include <vector>

namespace r3 {
using Tick = std::uint64_t; // picoseconds
struct Bridge {
    MemoryController memory;
    const Tick window;
    const bool profile;
    Tick last = 0, deadline, entries = 0, barriers = 0, service_ns = 0, sync_ns = 0;
    Tick calls = 0, markers = 0;
    std::vector<Tick> schedule;
    bool inject_reset = false, inject_irq = false;

    Bridge(const std::string& image, unsigned latency, std::size_t size,
           Tick quantum, bool fast, bool timed)
        : memory(image, latency, size), window(quantum * 10000),
          profile(timed), deadline(window) {
        memory.storage.direct = fast;
    }
    void sync(Tick t);
    Tick deltas() const;
    void reach(Tick t) {
        if (t >= deadline) sync(t);
    }
    void edge(bool reset, const MemoryRequest& r) {
        // RAM and ROM are private to this platform. Completion is the
        // only point at which a successful write can change storage.
        if (!profile) {
            memory.rising_edge(reset, r);
        } else {
            const auto start = std::chrono::steady_clock::now();
            memory.rising_edge(reset, r);
            service_ns += std::chrono::duration_cast<std::chrono::nanoseconds>(
                std::chrono::steady_clock::now() - start).count();
        }
        ++calls;
    }
};
}
int drive_native(int argc, char** argv, r3::Bridge& bridge);
