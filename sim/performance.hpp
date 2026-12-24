#pragma once

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <stdexcept>

#include <sys/resource.h>

namespace r3 {

class PerformanceCounters {
public:
    using Clock = std::chrono::steady_clock;

    std::uint64_t cycles = 0;
    std::uint64_t resets = 0;
    std::uint64_t useful_cycles = 0;
    std::uint64_t stalled_cycles = 0;
    std::uint64_t halted_cycles = 0;
    std::uint64_t stopped_cycles = 0;

    std::uint64_t commits = 0;

    std::uint64_t memory_transactions = 0;
    std::uint64_t read_bytes = 0;
    std::uint64_t write_bytes = 0;

    std::uint64_t kernel_entries = 0;
    std::uint64_t systemc_delta_cycles = 0;
    std::uint64_t memory_process_activations = 0;
    std::uint64_t rtl_evaluations = 0;

    double advance_seconds = 0.0;
    double observation_seconds = 0.0;

    void begin()
    {
        initial_usage_ = read_usage();
        start_ = Clock::now();
    }

    void finish()
    {
        const auto stop = Clock::now();

        final_usage_ = read_usage();

        wall_seconds_ =
            std::chrono::duration<double>(
                stop - start_
            ).count();

        cpu_seconds_ =
            cpu_time(final_usage_) -
            cpu_time(initial_usage_);

        if (wall_seconds_ <= 0.0) {
            throw std::runtime_error(
                "Invalid performance measurement interval"
            );
        }
    }

    void account_cycle(
        bool reset,
        bool commit,
        bool waiting_for_memory,
        bool was_halted,
        bool was_stopped
    )
    {
        ++cycles;

        if (commit) {
            ++commits;
        }

        if (reset) {
            ++resets;
        } else if (was_halted) {
            ++halted_cycles;
        } else if (was_stopped) {
            ++stopped_cycles;
        } else if (waiting_for_memory) {
            ++stalled_cycles;
        } else {
            ++useful_cycles;
        }
    }

    void validate() const
    {
        const auto accounted =
            resets +
            useful_cycles +
            stalled_cycles +
            halted_cycles +
            stopped_cycles;

        if (accounted != cycles) {
            throw std::runtime_error(
                "Cycle classification mismatch"
            );
        }

        if (commits > cycles) {
            throw std::runtime_error(
                "Unexpected scalar retirement count"
            );
        }
    }

    void print() const
    {
        validate();

        const auto non_reset_cycles = cycles - resets;

        const auto bytes = read_bytes + write_bytes;

        const double ipc =
            non_reset_cycles != 0
            ? static_cast<double>(commits) /
              static_cast<double>(non_reset_cycles)
            : 0.0;

        const double cpu_utilization =
            100.0 * cpu_seconds_ / wall_seconds_;

        std::cout
            << std::setprecision(15)
            << "R3_OPT001 "
            << "cycles=" << cycles
            << " reset_cycles=" << resets
            << " active_cycles=" << useful_cycles
            << " stalled_cycles=" << stalled_cycles
            << " halted_cycles=" << halted_cycles
            << " stopped_cycles=" << stopped_cycles
            << " commits=" << commits
            << " non_reset_ipc=" << ipc
            << " transactions=" << memory_transactions
            << " read_bytes=" << read_bytes
            << " write_bytes=" << write_bytes
            << " wall_seconds=" << wall_seconds_
            << " cpu_seconds=" << cpu_seconds_
            << " cpu_percent=" << cpu_utilization
            << " cycles_per_second="
            << static_cast<double>(cycles) / wall_seconds_
            << " commits_per_second="
            << static_cast<double>(commits) / wall_seconds_
            << " transactions_per_second="
            << static_cast<double>(memory_transactions) /
               wall_seconds_
            << " guest_bytes_per_second="
            << static_cast<double>(bytes) / wall_seconds_
            << " peak_rss_bytes=" << final_usage_.ru_maxrss
            << " kernel_entries=" << kernel_entries
            << " delta_cycles=" << systemc_delta_cycles
            << " memory_activations="
            << memory_process_activations
            << " rtl_evaluations=" << rtl_evaluations
            << " advance_seconds=" << advance_seconds
            << " observation_seconds=" << observation_seconds;

        if (commits != 0) {
            std::cout
                << " cpu_ns_per_commit="
                << cpu_seconds_ * 1.0e9 /
                   static_cast<double>(commits);
        }

        std::cout << '\n';
    }

private:
    Clock::time_point start_{};

    struct rusage initial_usage_ {};
    struct rusage final_usage_ {};

    double wall_seconds_ = 0.0;
    double cpu_seconds_ = 0.0;

    static struct rusage read_usage()
    {
        struct rusage usage {};

        if (getrusage(RUSAGE_SELF, &usage) != 0) {
            throw std::runtime_error(
                "Unable to read host resource usage"
            );
        }

        return usage;
    }

    static double cpu_time(const struct rusage& usage)
    {
        return
            static_cast<double>(usage.ru_utime.tv_sec) +
            static_cast<double>(usage.ru_utime.tv_usec) * 1.0e-6 +
            static_cast<double>(usage.ru_stime.tv_sec) +
            static_cast<double>(usage.ru_stime.tv_usec) * 1.0e-6;
    }
};

} // namespace r3
