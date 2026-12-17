add_executable(${PROJECT_NAME} entry.c)
set_target_properties(${PROJECT_NAME} PROPERTIES OUTPUT_NAME "application-image" SUFFIX ".elf")
target_link_libraries(${PROJECT_NAME} PRIVATE board_config)
target_compile_options(${PROJECT_NAME} PRIVATE -mcpu=cortex-m7 -mthumb -ffreestanding -Os -ffunction-sections -fdata-sections)
target_link_options(${PROJECT_NAME} PRIVATE -mcpu=cortex-m7 -mthumb -nostdlib -Wl,--gc-sections
  "-T${CMAKE_CURRENT_SOURCE_DIR}/board.ld" "-Wl,-Map=${CMAKE_CURRENT_BINARY_DIR}/board-layout.map")
