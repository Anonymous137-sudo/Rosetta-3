#pragma once
#include <circt/Dialect/Arc/Runtime/ArcRuntime.h>
#include <cstdint>
#include <cstring>
#include <memory>
#include <stdexcept>

namespace r3 {
template<class T, unsigned Bits, bool Input> struct Port {
    std::size_t offset;
};
}
#include "ports.hpp"

namespace r3 {
// Port storage is owned by CIRCT. Offsets and widths come from this exact build.
class ArcModel {
    std::unique_ptr<ArcState, decltype(&arcRuntimeDeleteInstance)> instance{
        nullptr, &arcRuntimeDeleteInstance};
    std::uint8_t* state = nullptr;
public:
    std::uint64_t evaluations = 0;
    ArcModel() {
        if (arcRuntimeGetAPIVersion() != ARC_RUNTIME_API_VERSION ||
            port::model.numStateBytes != port::bytes)
            throw std::runtime_error("Arc runtime ABI mismatch");
        instance.reset(arcRuntimeAllocateInstance(&port::model, nullptr));
        if (!instance)
            throw std::runtime_error("Arc model allocation failed");
        state = instance->modelState;
        arcRuntimeOnInitialized(instance.get());
    }
    template<class T, unsigned B>
    T read(Port<T,B,false> p) const {
        T value;
        std::memcpy(&value, state + p.offset, sizeof value);
        if constexpr (B < 8*sizeof(T)) value &= (std::uint64_t(1)<<B)-1;
        return value;
    }
    template<class T, unsigned B>
    void write(Port<T,B,true> p, std::uint64_t value) {
        const T bits = static_cast<T>(value);
        std::memcpy(state + p.offset, &bits, sizeof bits);
    }
    template<auto evaluate = port::evaluate>
    void eval() {
        arcRuntimeOnEval(instance.get());
        evaluate(state);
        ++evaluations;
    }
};
}
