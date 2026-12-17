set(_o01 "${ROSYS_GENERATED_DIR}/telemetry")
set(_telemetry "${CMAKE_CURRENT_LIST_DIR}")
add_custom_command(OUTPUT "${_o01}/telemetry_generated.c" "${_o01}/telemetry_generated.h" "${_o01}/schema.json"
    COMMAND "${Python3_EXECUTABLE}" -B "${_telemetry}/generate_package.py"
      --config "${_telemetry}/telemetry_config.json" --out "${_o01}"
    DEPENDS "${_telemetry}/generate_package.py" "${_telemetry}/generate.py" "${_telemetry}/protocol.py"
      "${_telemetry}/telemetry_config.json" VERBATIM)
target_sources("${ROSYS_TARGET}" PRIVATE "${_o01}/telemetry_generated.c" "${_telemetry}/integration.c")
target_include_directories("${ROSYS_TARGET}" PRIVATE "${_o01}" "${_telemetry}")
set_property(SOURCE "${_o01}/telemetry_generated.c" APPEND PROPERTY INCLUDE_DIRECTORIES "${_telemetry}")
target_link_options("${ROSYS_TARGET}" PRIVATE "LINKER:--undefined=telemetry_encode")
target_compile_definitions("${ROSYS_TARGET}" PRIVATE APP_TELEMETRY_ENABLE=1)
