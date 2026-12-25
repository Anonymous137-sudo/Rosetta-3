cmake_minimum_required(VERSION 3.20)

project(
    Rosetta3Simulation
    LANGUAGES CXX
)

if(NOT APPLE)
    message(FATAL_ERROR "R3-009A requires macOS")
endif()

if(NOT CMAKE_OSX_ARCHITECTURES STREQUAL "arm64")
    message(FATAL_ERROR "R3-009A requires arm64")
endif()

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

find_package(
    verilator
    REQUIRED
    HINTS "$ENV{VERILATOR_ROOT}"
)

set(
    R3_RTL
    "${CMAKE_CURRENT_SOURCE_DIR}/x86_reset_state.sv"
    "${CMAKE_CURRENT_SOURCE_DIR}/x86_reset_rom.sv"
    "${CMAKE_CURRENT_SOURCE_DIR}/x86_alu16.sv"
    "${CMAKE_CURRENT_SOURCE_DIR}/x86_decode16.sv"
    "${CMAKE_CURRENT_SOURCE_DIR}/x86_execute16.sv"
    "${CMAKE_CURRENT_SOURCE_DIR}/x86_sequencer16.sv"
    "${CMAKE_CURRENT_SOURCE_DIR}/x86_observe16.sv"
)

set(
    R3_VERILATOR_ARGUMENTS
    --timescale-override
    1ns/1ps
    --pins-bv
    65
)

if(R3_BACKEND STREQUAL "systemc")

    find_package(SystemCLanguage CONFIG REQUIRED)

    if(DEFINED SystemC_CXX_STANDARD)
        if(NOT SystemC_CXX_STANDARD EQUAL 17)
            message(
                FATAL_ERROR
                "SystemC must use the selected C++17 ABI"
            )
        endif()
    endif()

    add_executable(
        r3_systemc
        systemc_main.cpp
    )

    target_link_libraries(
        r3_systemc
        PRIVATE
        SystemC::systemc
    )

    verilate(
        r3_systemc
        SYSTEMC
        PREFIX Vx86_observe16
        TOP_MODULE x86_observe16
        SOURCES ${R3_RTL}
        VERILATOR_ARGS ${R3_VERILATOR_ARGUMENTS}
    )

elseif(R3_BACKEND STREQUAL "standalone")

    add_executable(
        r3_standalone
        standalone_main.cpp
    )

    verilate(
        r3_standalone
        PREFIX Vx86_observe16
        TOP_MODULE x86_observe16
        SOURCES ${R3_RTL}
        VERILATOR_ARGS ${R3_VERILATOR_ARGUMENTS}
    )

else()

    message(
        FATAL_ERROR
        "R3_BACKEND must be systemc or standalone"
    )

endif()
