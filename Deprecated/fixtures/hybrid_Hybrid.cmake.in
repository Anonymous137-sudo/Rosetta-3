# This target name is retained for validate_memory.build_backend compatibility.
# The binary is in hybrid/results only and must identify as hybrid at runtime.
find_package(SystemCLanguage CONFIG REQUIRED)
if(DEFINED SystemC_CXX_STANDARD AND NOT SystemC_CXX_STANDARD EQUAL 17)
    message(FATAL_ERROR "SystemC requires the C++17 ABI")
endif()
target_compile_definitions(r3_memory_standalone PRIVATE R3_HYBRID=1)
target_link_libraries(r3_memory_standalone PRIVATE SystemC::systemc)
