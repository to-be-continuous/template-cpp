include_guard(GLOBAL)

option(PROJECT_ENABLE_ASAN "Enable AddressSanitizer" OFF)
option(PROJECT_ENABLE_UBSAN "Enable UndefinedBehaviorSanitizer" OFF)
option(PROJECT_ENABLE_TSAN "Enable ThreadSanitizer" OFF)
option(PROJECT_ENABLE_FUZZER "Enable libFuzzer instrumentation" OFF)

add_library(project_sanitizers INTERFACE)

if(PROJECT_ENABLE_TSAN AND (PROJECT_ENABLE_ASAN OR PROJECT_ENABLE_FUZZER))
    message(
        FATAL_ERROR
        "ThreadSanitizer cannot be combined with AddressSanitizer or libFuzzer."
    )
endif()

set(PROJECT_SANITIZER_LIST "")

if(PROJECT_ENABLE_ASAN)
    list(APPEND PROJECT_SANITIZER_LIST address)
endif()

if(PROJECT_ENABLE_UBSAN)
    list(APPEND PROJECT_SANITIZER_LIST undefined)
endif()

if(PROJECT_ENABLE_TSAN)
    list(APPEND PROJECT_SANITIZER_LIST thread)
endif()

if(PROJECT_ENABLE_FUZZER)
    list(APPEND PROJECT_SANITIZER_LIST fuzzer-no-link)
endif()

if(PROJECT_SANITIZER_LIST)
    list(JOIN PROJECT_SANITIZER_LIST "," PROJECT_SANITIZERS_JOINED)
    target_compile_options(
        project_sanitizers
        INTERFACE
            "-fsanitize=${PROJECT_SANITIZERS_JOINED}"
            -fno-sanitize-recover=all
            -fno-omit-frame-pointer
    )
    target_link_options(
        project_sanitizers
        INTERFACE "-fsanitize=${PROJECT_SANITIZERS_JOINED}"
    )
endif()
