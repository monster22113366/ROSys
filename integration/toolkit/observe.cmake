set(_has_o01 OFF)
set(_has_o04 OFF)
if(EXISTS "${CMAKE_CURRENT_LIST_DIR}/telemetry/telemetry_config.json")
    set(_has_o01 ON)
endif()
if(EXISTS "${CMAKE_CURRENT_LIST_DIR}/execution_config.json")
    set(_has_o04 ON)
endif()
option(ROSYS_O01 "Build the generated O01 V1 encoder integration" ${_has_o01})
option(ROSYS_O04 "Build the generated offline O04 integration probe" ${_has_o04})
if(ROSYS_O01 OR ROSYS_O04)
    find_package(Python3 REQUIRED COMPONENTS Interpreter)
endif()
set(_out "${CMAKE_CURRENT_BINARY_DIR}/rosys_generated")
set(_tool "${CMAKE_CURRENT_LIST_DIR}")
if(ROSYS_O01)
    set(_o01 "${_out}/telemetry")
    add_custom_command(OUTPUT "${_o01}/telemetry_generated.c" "${_o01}/telemetry_generated.h" "${_o01}/schema.json"
        COMMAND "${Python3_EXECUTABLE}" -B "${_tool}/telemetry/generate.py"
          --config "${_tool}/telemetry/telemetry_config.json"
          --compile-commands "${CMAKE_BINARY_DIR}/compile_commands.json" --out "${_o01}"
        DEPENDS "${_tool}/telemetry/generate.py" "${_tool}/telemetry/protocol.py"
          "${_tool}/telemetry/telemetry_config.json" "${CMAKE_BINARY_DIR}/compile_commands.json"
          "${CMAKE_SOURCE_DIR}/app_config.h" VERBATIM)
    target_sources(${ROSYS_TARGET} PRIVATE "${_o01}/telemetry_generated.c")
    target_include_directories(${ROSYS_TARGET} PRIVATE "${_o01}" "${_tool}/telemetry")
endif()
if(ROSYS_O04)
    set(_o04 "${_out}/execution")
    add_custom_command(OUTPUT "${_o04}/rosys_execution_generated.c" "${_o04}/rosys_execution_generated.h"
        COMMAND "${Python3_EXECUTABLE}" -B "${_tool}/generate_execution.py" "${_tool}/execution_config.json" "${_o04}"
        DEPENDS "${_tool}/generate_execution.py" "${_tool}/execution_config.json" VERBATIM)
    target_sources(${ROSYS_TARGET} PRIVATE "${_o04}/rosys_execution_generated.c")
    target_include_directories(${ROSYS_TARGET} PRIVATE "${_o04}")
endif()
target_compile_definitions(${ROSYS_TARGET} PRIVATE APP_TELEMETRY_ENABLE=$<BOOL:${ROSYS_O01}>
    ROSYS_EXECUTION_ENABLE=$<BOOL:${ROSYS_O04}>)
