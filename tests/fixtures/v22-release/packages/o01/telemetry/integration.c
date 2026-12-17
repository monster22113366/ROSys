#include "telemetry_system.h"

/* The application may supply its own system storage and sampling callback. */
__attribute__((weak)) volatile telemetry_system_t telemetry_system;

__attribute__((weak)) void telemetry_sample_group(uint8_t slot) {
    (void)slot;
}
