cmake_minimum_required(VERSION 3.20)
project(rosys_integration LANGUAGES C CXX)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
set(CMAKE_C_FLAGS "${CMAKE_C_FLAGS} -mcpu=cortex-m7 -mthumb -ffreestanding -fno-builtin -Os -ffunction-sections -fdata-sections")
set(CMAKE_CXX_FLAGS "${CMAKE_CXX_FLAGS} -mcpu=cortex-m7 -mthumb -ffreestanding -fno-exceptions -fno-rtti -Os -ffunction-sections -fdata-sections")
option(ROSYS_STRESS_BUILD "Use the larger controller workspace" OFF)
add_executable(controller app_ctrl.c planner.cpp)
set_target_properties(controller PROPERTIES SUFFIX ".elf")
target_include_directories(controller PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")
target_compile_definitions(controller PRIVATE STRESS_BUILD=$<BOOL:${ROSYS_STRESS_BUILD}>)
target_link_options(controller PRIVATE -mcpu=cortex-m7 -mthumb -nostdlib -Wl,--gc-sections
    "-T${CMAKE_CURRENT_SOURCE_DIR}/memory.ld" "-Wl,-Map=${CMAKE_CURRENT_BINARY_DIR}/controller.map")
set_property(TARGET controller APPEND PROPERTY LINK_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/memory.ld")
# ROSYS_OBSERVATION_TARGET controller
