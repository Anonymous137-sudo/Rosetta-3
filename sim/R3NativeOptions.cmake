# ROSETTA 3
# R3-010C
# Native compilation and Verilator experiment configuration.
#
# Included exclusively by staged R3-010C builds.

if(NOT APPLE)
    message(FATAL_ERROR "R3-010C requires macOS")
endif()

if(NOT CMAKE_OSX_ARCHITECTURES STREQUAL "arm64")
    message(FATAL_ERROR "R3-010C requires native ARM64")
endif()

if(NOT CMAKE_CXX_COMPILER_ID STREQUAL "AppleClang")
    message(FATAL_ERROR "R3-010C requires Apple Clang")
endif()

include("${CMAKE_CURRENT_SOURCE_DIR}/R3Experiment.cmake")

if(R3_BACKEND STREQUAL "systemc")
    set(R3_NATIVE_EXTRA ${R3_SYSTEMC_EXTRA})
elseif(R3_BACKEND STREQUAL "standalone")
    set(R3_NATIVE_EXTRA ${R3_STANDALONE_EXTRA})
else()
    message(FATAL_ERROR "Unknown R3-010C backend")
endif()

foreach(R3_FLAG IN LISTS R3_NATIVE_EXTRA)

    if(R3_FLAG MATCHES "^-Ofast$")
        message(FATAL_ERROR "Unsafe optimization requested")
    endif()

    if(R3_FLAG MATCHES "^-ffast-math$")
        message(FATAL_ERROR "Unsafe floating point requested")
    endif()

endforeach()

if(R3_NATIVE_EXTRA)

    add_compile_options(
        ${R3_NATIVE_EXTRA}
    )

    add_link_options(
        ${R3_NATIVE_EXTRA}
    )

endif()

list(
    APPEND
    R3_ARGUMENTS
    --stats
)

if(R3_VERILATOR_EXTRA)

    list(
        APPEND
        R3_ARGUMENTS
        ${R3_VERILATOR_EXTRA}
    )

endif()

message(
    STATUS
    "R3-010C backend = ${R3_BACKEND}"
)

message(
    STATUS
    "R3-010C optimization = ${R3_OPT_LEVEL}"
)

message(
    STATUS
    "R3-010C native flags = ${R3_NATIVE_EXTRA}"
)

message(
    STATUS
    "R3-010C Verilator flags = ${R3_VERILATOR_EXTRA}"
)
