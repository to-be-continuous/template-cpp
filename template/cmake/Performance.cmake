include_guard(GLOBAL)

option(
    PROJECT_ENABLE_PROFILING
    "Enable debug symbols, frame pointers, and build ID for profiling"
    OFF
)
option(
    PROJECT_ENABLE_TIME_TRACE
    "Enable compiler timing reports for build analysis"
    OFF
)
option(
    PROJECT_ENABLE_VEC_REPORT
    "Enable compiler loop vectorization diagnostics"
    OFF
)
option(
    PROJECT_ENABLE_LAYOUT_ALIGN
    "Align functions and loops to 64-byte cache line boundaries"
    OFF
)
option(
    PROJECT_ENABLE_BOLT_RELOCS
    "Emit linker relocations required by BOLT post-link optimization"
    OFF
)

set(PROJECT_PGO_MODE "OFF" CACHE STRING "Profile-guided optimization mode")
set_property(CACHE PROJECT_PGO_MODE PROPERTY STRINGS "OFF" "GENERATE" "USE")

set(PROJECT_PGO_PROFILE_DIR
    "${CMAKE_BINARY_DIR}/pgo-profiles"
    CACHE PATH
    "Directory for raw Clang or GCC PGO profile data"
)
set(PROJECT_PGO_PROFILE_FILE
    "${CMAKE_BINARY_DIR}/default.profdata"
    CACHE FILEPATH
    "Merged Clang PGO profile data file"
)

set(_PROJECT_PGO_MODES "OFF" "GENERATE" "USE")
if(NOT PROJECT_PGO_MODE IN_LIST _PROJECT_PGO_MODES)
    message(
        FATAL_ERROR
        "Invalid PROJECT_PGO_MODE '${PROJECT_PGO_MODE}'. Expected OFF, GENERATE, or USE."
    )
endif()
unset(_PROJECT_PGO_MODES)

add_library(project_performance INTERFACE)

if(PROJECT_ENABLE_PROFILING)
    target_compile_options(
        project_performance
        INTERFACE
            $<$<COMPILE_LANGUAGE:CXX>:-g;-fno-omit-frame-pointer;-mno-omit-leaf-frame-pointer>
    )
    target_link_options(project_performance INTERFACE -Wl,--build-id)
endif()

if(PROJECT_ENABLE_TIME_TRACE)
    target_compile_options(
        project_performance
        INTERFACE
            $<$<AND:$<COMPILE_LANGUAGE:CXX>,$<CXX_COMPILER_ID:Clang>>:-ftime-trace>
            $<$<AND:$<COMPILE_LANGUAGE:CXX>,$<CXX_COMPILER_ID:GNU>>:-ftime-report>
    )
endif()

if(PROJECT_ENABLE_VEC_REPORT)
    set(PROJECT_CLANG_VEC_FLAGS
        -Rpass=loop-vectorize
        -Rpass-missed=loop-vectorize
        -Rpass-analysis=loop-vectorize
    )
    set(PROJECT_GCC_VEC_FLAGS -fopt-info-vec-all -fopt-info-vec-missed)

    target_compile_options(
        project_performance
        INTERFACE
            $<$<AND:$<COMPILE_LANGUAGE:CXX>,$<CXX_COMPILER_ID:Clang>>:${PROJECT_CLANG_VEC_FLAGS}>
            $<$<AND:$<COMPILE_LANGUAGE:CXX>,$<CXX_COMPILER_ID:GNU>>:${PROJECT_GCC_VEC_FLAGS}>
    )
endif()

if(PROJECT_ENABLE_LAYOUT_ALIGN)
    target_compile_options(
        project_performance
        INTERFACE
            $<$<COMPILE_LANGUAGE:CXX>:-falign-functions=64;-falign-loops=64>
    )
endif()

if(PROJECT_PGO_MODE STREQUAL "GENERATE")
    target_compile_options(
        project_performance
        INTERFACE
            "$<$<AND:$<COMPILE_LANGUAGE:CXX>,$<CXX_COMPILER_ID:Clang>>:-fprofile-generate=${PROJECT_PGO_PROFILE_DIR}>"
            "$<$<AND:$<COMPILE_LANGUAGE:CXX>,$<CXX_COMPILER_ID:GNU>>:-fprofile-generate=${PROJECT_PGO_PROFILE_DIR}>"
    )
    target_link_options(
        project_performance
        INTERFACE
            "$<$<CXX_COMPILER_ID:Clang>:-fprofile-generate=${PROJECT_PGO_PROFILE_DIR}>"
            "$<$<CXX_COMPILER_ID:GNU>:-fprofile-generate=${PROJECT_PGO_PROFILE_DIR}>"
    )
elseif(PROJECT_PGO_MODE STREQUAL "USE")
    target_compile_options(
        project_performance
        INTERFACE
            "$<$<AND:$<COMPILE_LANGUAGE:CXX>,$<CXX_COMPILER_ID:Clang>>:-fprofile-use=${PROJECT_PGO_PROFILE_FILE}>"
            "$<$<AND:$<COMPILE_LANGUAGE:CXX>,$<CXX_COMPILER_ID:GNU>>:-fprofile-use=${PROJECT_PGO_PROFILE_DIR};-fprofile-correction>"
    )
    target_link_options(
        project_performance
        INTERFACE
            "$<$<CXX_COMPILER_ID:Clang>:-fprofile-use=${PROJECT_PGO_PROFILE_FILE}>"
            "$<$<CXX_COMPILER_ID:GNU>:-fprofile-use=${PROJECT_PGO_PROFILE_DIR};-fprofile-correction>"
    )
endif()

if(PROJECT_ENABLE_BOLT_RELOCS)
    target_link_options(project_performance INTERFACE -Wl,--emit-relocs)
endif()
