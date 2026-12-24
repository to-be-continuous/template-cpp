include_guard(GLOBAL)

option(PROJECT_ENABLE_COVERAGE "Enable GCC/Clang coverage instrumentation" OFF)

add_library(project_coverage INTERFACE)

if(PROJECT_ENABLE_COVERAGE)
    target_compile_options(project_coverage INTERFACE --coverage -O0 -g)
    target_link_options(project_coverage INTERFACE --coverage)
endif()
