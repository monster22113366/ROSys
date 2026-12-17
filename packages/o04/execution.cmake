set(_o04 "${ROSYS_GENERATED_DIR}/execution")
add_custom_command(OUTPUT "${_o04}/rosys_execution_generated.c" "${_o04}/rosys_execution_generated.h"
    COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_CURRENT_LIST_DIR}/execution/generate_runtime.py" "${CMAKE_CURRENT_LIST_DIR}/execution_config.json" "${_o04}"
    DEPENDS "${CMAKE_CURRENT_LIST_DIR}/execution/generate_runtime.py" "${CMAKE_CURRENT_LIST_DIR}/execution_config.json" VERBATIM)
target_sources("${ROSYS_TARGET}" PRIVATE "${_o04}/rosys_execution_generated.c")
target_include_directories("${ROSYS_TARGET}" PRIVATE "${_o04}")
target_link_options("${ROSYS_TARGET}" PRIVATE "LINKER:--undefined=rosys_execution_probe")
target_compile_definitions("${ROSYS_TARGET}" PRIVATE ROSYS_EXECUTION_ENABLE=1)
