#pragma once

#include <array>
#include <cstdint>
#include <fstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace r3 {

struct MemoryRequest {
    bool valid = false;

    std::uint32_t address = 0;
    std::uint16_t wdata = 0;
    std::uint8_t enables = 0;

    bool write = false;
};

struct MemoryResponse {
    bool ready = true;
    bool valid = false;
    bool fault = false;

    std::uint16_t rdata = 0;
};

class PhysicalMemory {
public:
    static constexpr std::uint32_t rom_base = 0xFFFFFFF0u;

    explicit PhysicalMemory(
        const std::string& image,
        std::size_t ram_size = 1024 * 1024
    )
        : ram_(ram_size, 0)
    {
        if (ram_size == 0 || ram_size > rom_base) {
            throw std::runtime_error("Invalid RAM capacity");
        }

        std::ifstream input(image, std::ios::binary);

        if (!input) {
            throw std::runtime_error("Cannot open ROM image");
        }

        input.read(
            reinterpret_cast<char*>(rom_.data()),
            static_cast<std::streamsize>(rom_.size())
        );

        if (input.gcount() != 16 ||
            input.peek() != std::char_traits<char>::eof()) {
            throw std::runtime_error("ROM image must be 16 bytes");
        }
    }

    void load_ram(const char* path) {
        std::ifstream input(path, std::ios::binary);
        if (!input.read(reinterpret_cast<char*>(ram_.data()), ram_.size()) ||
            input.peek() != std::char_traits<char>::eof())
            throw std::runtime_error("Incorrect RAM fixture size");
    }

    void initialize_ram(
        std::uint32_t address,
        std::uint8_t value
    )
    {
        ram_.at(address) = value;
    }

    std::uint8_t inspect_ram(std::uint32_t address) const
    {
        return ram_.at(address);
    }

    bool direct = false;
    mutable std::uint64_t direct_checks = 0;
    std::uint64_t direct_stores = 0;

    // RAM is permanently read/write. No cached pointer survives a call.
    bool eligible(const MemoryRequest& r) const {
        return direct && r.enables >= 1 && r.enables <= 3 &&
            std::uint64_t(r.address) + ((r.enables & 2u) != 0) < ram_.size();
    }

    void snapshot(const std::string& path) const {
        std::ofstream out(path, std::ios::binary);
        out.write(reinterpret_cast<const char*>(ram_.data()), ram_.size());
        out.close();
        if (!out) throw std::runtime_error("RAM snapshot failed");
    }

    MemoryResponse evaluate(const MemoryRequest& request) const
    {
        MemoryResponse response;

        response.ready = false;
        response.valid = true;

        if (request.enables == 0 || request.enables > 3) {
            response.fault = true;
            return response;
        }

        if (eligible(request)) {
            ++direct_checks;
            if (!request.write) {
                const auto* p = ram_.data() + request.address;
                if (request.enables & 1) response.rdata = p[0];
                if (request.enables & 2) response.rdata |= std::uint16_t(p[1]) << 8;
            }
            return response;
        }

        Region first_region = Region::invalid;

        for (unsigned lane = 0; lane < 2; ++lane) {
            if ((request.enables & (1u << lane)) == 0) {
                continue;
            }

            const std::uint64_t address =
                static_cast<std::uint64_t>(request.address) + lane;

            const Region region = identify(address);

            if (region == Region::invalid ||
                (request.write && region != Region::ram)) {
                response.fault = true;
                return response;
            }

            if (first_region == Region::invalid) {
                first_region = region;
            } else if (first_region != region) {
                response.fault = true;
                return response;
            }
        }

        if (!request.write) {
            for (unsigned lane = 0; lane < 2; ++lane) {
                if ((request.enables & (1u << lane)) == 0) {
                    continue;
                }

                const std::uint64_t address =
                    static_cast<std::uint64_t>(request.address) + lane;

                const auto value = read_byte(address);

                response.rdata |= static_cast<std::uint16_t>(
                    static_cast<std::uint16_t>(value) << (8 * lane)
                );
            }
        }

        return response;
    }

    void complete_write(const MemoryRequest& request)
    {
        if (request.write && eligible(request)) {
            auto* p = ram_.data() + request.address;
            if (request.enables & 1) p[0] = std::uint8_t(request.wdata);
            if (request.enables & 2) p[1] = std::uint8_t(request.wdata >> 8);
            ++direct_stores;
            return;
        }
        if (!request.write || evaluate(request).fault) {
            throw std::runtime_error("Invalid write completion");
        }

        for (unsigned lane = 0; lane < 2; ++lane) {
            if ((request.enables & (1u << lane)) == 0) {
                continue;
            }

            const std::size_t index =
                static_cast<std::size_t>(request.address) + lane;

            ram_.at(index) = static_cast<std::uint8_t>(
                request.wdata >> (8 * lane)
            );
        }
    }

private:
    enum class Region {
        invalid,
        ram,
        rom
    };

    Region identify(std::uint64_t address) const
    {
        if (address < ram_.size()) {
            return Region::ram;
        }

        if (address >= rom_base && address <= 0xFFFFFFFFULL) {
            return Region::rom;
        }

        return Region::invalid;
    }

    std::uint8_t read_byte(std::uint64_t address) const
    {
        switch (identify(address)) {
            case Region::ram:
                return ram_.at(
                    static_cast<std::size_t>(address)
                );

            case Region::rom:
                return rom_.at(
                    static_cast<std::size_t>(address - rom_base)
                );

            default:
                throw std::runtime_error("Unmapped byte read");
        }
    }

    std::vector<std::uint8_t> ram_;
    std::array<std::uint8_t, 16> rom_{};
};

struct MemoryStatistics {
    std::uint64_t accepted = 0;
    std::uint64_t completed = 0;
    std::uint64_t writes = 0;
    std::uint64_t faults = 0;
    std::uint64_t cancelled = 0;

    std::uint64_t read_bytes = 0;
    std::uint64_t write_bytes = 0;

    std::uint64_t rising_edges = 0;
};


class MemoryController {
public:
    PhysicalMemory storage;
    MemoryStatistics statistics;
    MemoryResponse response;

    MemoryController(
        const std::string& image,
        unsigned latency,
        std::size_t ram_size
    )
        : storage(image, ram_size),
          latency_(latency)
    {
        if (latency_ == 0 || latency_ > 1000) {
            throw std::runtime_error("Invalid response latency");
        }
    }

    // Test injection counts word responses only. A rejected write never
    // reaches complete_write, even when earlier words have committed.
    unsigned fault_word = 0, word_count = 0;
    std::ofstream journal;
    bool producing(const MemoryRequest& r) const {
        return pending_ ? remaining_ == 1 :
            (response.ready && r.valid && latency_ == 1);
    }

    void rising_edge(
        bool reset,
        const MemoryRequest& request
    )
    {
        ++statistics.rising_edges;
        if (journal.is_open()) {
            const auto& r = pending_ ? saved_ : request;
            const char kind = reset ? (pending_ ? 'X' : 'R') :
                response.valid ? 'C' :
                (!pending_ && response.ready && request.valid ? 'A' : '-');
            if (kind != '-') {
                journal << statistics.rising_edges << ',' << kind;
                if (kind != 'R')
                    journal << ',' << r.address << ',' << r.write << ','
                            << unsigned(r.enables) << ',' << r.wdata;
                if (kind == 'C') journal << ',' << response.fault << ',' << response.rdata;
                journal << '\n';
            }
        }
        
        if (reset) {
            if (pending_) {
                ++statistics.cancelled;
            }

            pending_ = false;
            remaining_ = 0;
            response = MemoryResponse{};

            return;
        }

        if (response.valid) {
            if (!pending_) {
                throw std::runtime_error(
                    "Orphan memory response"
                );
            }

            const std::uint64_t bytes =
                static_cast<std::uint64_t>(
                    (saved_.enables & 1u) != 0
                ) +
                static_cast<std::uint64_t>(
                    (saved_.enables & 2u) != 0
                );

            if (response.fault) {
                ++statistics.faults;
            } else if (saved_.write) {
                storage.complete_write(saved_);

                ++statistics.writes;
                statistics.write_bytes += bytes;
            } else {
                statistics.read_bytes += bytes;
            }

            ++statistics.completed;

            response = MemoryResponse{};
            pending_ = false;

            return;
        }

        if (!pending_ && response.ready && request.valid) {
            saved_ = request;
            pending_ = true;
            remaining_ = latency_;

            ++statistics.accepted;

            response.ready = false;
        }

        if (pending_ && remaining_ != 0) {
            --remaining_;

            if (remaining_ == 0) {
                response = storage.evaluate(saved_);
                if (fault_word && saved_.enables == 3 && ++word_count == fault_word)
                    response.fault = true;
            }
        }
    }

    bool pending() const
    {
        return pending_;
    }

    bool pending_write() const
    {
        return pending_ && saved_.write;
    }

private:
    unsigned latency_;
    unsigned remaining_ = 0;

    bool pending_ = false;

    MemoryRequest saved_;
};

} // namespace r3
