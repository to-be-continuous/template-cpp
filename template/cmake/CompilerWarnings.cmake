include_guard(GLOBAL)

option(PROJECT_WARNINGS_AS_ERRORS "Treat compiler warnings as errors" ON)

add_library(project_warnings INTERFACE)

set(PROJECT_COMMON_WARNINGS
    -Wall
    -Wextra
    -Wpedantic
    -Wshadow
    -Wnon-virtual-dtor
    -Wold-style-cast
    -Wcast-align
    -Wunused
    -Woverloaded-virtual
    -Wconversion
    -Wsign-conversion
    -Wnull-dereference
    -Wdouble-promotion
    -Wformat=2
    -Wimplicit-fallthrough
    -Werror=return-type
    -Werror=date-time
    "-ffile-prefix-map=${CMAKE_SOURCE_DIR}=."
)

set(PROJECT_GCC_WARNINGS
    -Wmisleading-indentation
    -Wduplicated-cond
    -Wduplicated-branches
    -Wlogical-op
    -Wuseless-cast
    -Wsuggest-override
)

set(PROJECT_CLANG_WARNINGS -Wdangling -Wdangling-gsl)

target_compile_options(
    project_warnings
    INTERFACE
        $<$<COMPILE_LANGUAGE:CXX>:${PROJECT_COMMON_WARNINGS}>
        $<$<AND:$<COMPILE_LANGUAGE:CXX>,$<CXX_COMPILER_ID:GNU>>:${PROJECT_GCC_WARNINGS}>
        $<$<AND:$<COMPILE_LANGUAGE:CXX>,$<CXX_COMPILER_ID:Clang>>:${PROJECT_CLANG_WARNINGS}>
        $<$<AND:$<COMPILE_LANGUAGE:CXX>,$<BOOL:${PROJECT_WARNINGS_AS_ERRORS}>>:-Werror>
)
