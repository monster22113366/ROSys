#include "app_config.h"
#include <stdint.h>

extern int planner_tick(unsigned value);
static volatile uint32_t state[512];
static volatile uint8_t dma_area[1792] __attribute__((section(".dma")));

#if APP_TELEMETRY_ENABLE
#include "telemetry_generated.h"
#include "telemetry_system.h"
volatile telemetry_system_t telemetry_system;
static telemetry_values_t snapshot;
static uint8_t payload[TELEMETRY_FRAME_MAX];
static volatile size_t payload_size;
void telemetry_sample_group(uint8_t slot) {
    telemetry_snapshot(slot, &snapshot);
    payload_size = telemetry_encode(slot, &snapshot, payload);
}
#endif

#if ROSYS_EXECUTION_ENABLE
#include "rosys_execution_generated.h"
#endif

void Reset_Handler(void) {
    unsigned step = 0;
    for (;;) {
        state[step & 511u] = (uint32_t)planner_tick(step);
        dma_area[step % sizeof dma_area] = (uint8_t)state[step & 511u];
#if APP_TELEMETRY_ENABLE
        telemetry_system.schema_tag = TELEMETRY_SCHEMA_TAG;
        telemetry_sample_task(APP_TASK_CYCLE_END);
#endif
#if ROSYS_EXECUTION_ENABLE
        rosys_execution_probe(ROSYS_EXECUTION_ZONE_CONTROL);
#endif
        ++step;
    }
}
