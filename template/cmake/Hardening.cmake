include_guard(GLOBAL)

option(
    PROJECT_ENABLE_STL_HARDENING
    "Enable ABI-compatible standard library hardening assertions"
    ON
)
option(
    PROJECT_ENABLE_HARDENING
    "Enable OpenSSF compiler and linker hardening flags"
    OFF
)

add_library(project_hardening INTERFACE)

if(PROJECT_ENABLE_STL_HARDENING)
    target_compile_definitions(
        project_hardening
        INTERFACE
            _GLIBCXX_ASSERTIONS
            _LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_EXTENSIVE
    )
endif()

if(PROJECT_ENABLE_HARDENING)
    set(PROJECT_HARDENING_COMPILE_FLAGS
        -U_FORTIFY_SOURCE
        -D_FORTIFY_SOURCE=3
        -fstack-protector-strong
        -fstack-clash-protection
        -ftrivial-auto-var-init=zero
        -fstrict-flex-arrays=3
    )

    if(CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64)$")
        list(APPEND PROJECT_HARDENING_COMPILE_FLAGS -fcf-protection=full)
    elseif(CMAKE_SYSTEM_PROCESSOR MATCHES "^(aarch64|arm64)$")
        list(
            APPEND PROJECT_HARDENING_COMPILE_FLAGS
            -mbranch-protection=standard
        )
    endif()

    target_compile_options(
        project_hardening
        INTERFACE
            $<$<COMPILE_LANGUAGE:CXX>:${PROJECT_HARDENING_COMPILE_FLAGS}>
            $<$<STREQUAL:$<TARGET_PROPERTY:TYPE>,EXECUTABLE>:-fPIE>
    )

    target_link_options(
        project_hardening
        INTERFACE
            -Wl,-z,relro,-z,now,-z,noexecstack
            $<$<STREQUAL:$<TARGET_PROPERTY:TYPE>,EXECUTABLE>:-pie>
    )
endif()
