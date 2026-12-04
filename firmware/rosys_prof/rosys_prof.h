/*
 * ROSys O04 MCU profiler SDK (rosys.prof/1). Cortex-M7, DWT CYCCNT based.
 *
 * Selection is explicit: zones are listed in the project's rosys_prof_zones.def
 *   ROSYS_PROF_ZONE(name)
 * and instrumented with ROSYS_PROF_BEGIN(name) / ROSYS_PROF_END(name).
 * The .def file is expanded inside an enum and an array initialiser: it may contain only
 * ROSYS_PROF_ZONE() lines, comments and #if on macros already defined by the includer.
 *
 * ROSYS_PROF_ENABLE=0 (default): every macro expands to nothing; no code, no RAM.
 * ROSYS_PROF_ENABLE=1: begin/end write one 8-byte record into a static ring in a
 * short critical section (PRIMASK save/restore). No heap, no blocking, no printf.
 *
 * Semantics
 * - Timestamps are raw CYCCNT. The counter is never reset: rosys_prof_init() takes
 *   the existing DWT status (e.g. from bsp_dwt_init) and records nothing unless READY.
 * - The SDK tracks the 32-bit wrap with an epoch counter. This is valid while
 *   successive records are < 2^32 cycles apart (42.9 s at 100 MHz); rosys_prof_tick()
 *   called periodically emits SYNC records that keep long idle gaps decodable.
 * - Exception nesting on Cortex-M is strictly LIFO, so one global stack pairs
 *   begin/end correctly across ISRs if every zone is closed in the context that
 *   opened it. Each record carries IPSR (active exception number, 0 = thread).
 * - On-target statistics per zone: count, inclusive min/max/total (preemption by
 *   ANY interrupt included) and self total (minus instrumented child zones and
 *   minus instrumented preempting zones). Uninstrumented ISR time cannot be removed.
 * - Ring full: the record is dropped and counted. The next record that fits is
 *   preceded by an OVERFLOW record carrying the drop count. The host never
 *   fabricates an END for a dropped one; it reports the call as incomplete.
 * - A mismatched END (wrong zone or empty stack) is counted, not "repaired".
 */
#ifndef ROSYS_PROF_H
#define ROSYS_PROF_H

#include <stdint.h>

#ifndef ROSYS_PROF_ENABLE
#define ROSYS_PROF_ENABLE 0
#endif

#define ROSYS_PROF_MAGIC 0x464F5250u   /* "PROF" little endian */
#define ROSYS_PROF_VERSION 1u

typedef enum {
#define ROSYS_PROF_ZONE(name) ROSYS_PROF_ID_##name,
#include "rosys_prof_zones.def"
#undef ROSYS_PROF_ZONE
    ROSYS_PROF_ZONE_COUNT
} rosys_prof_zone_t;

typedef enum {
    ROSYS_PROF_EV_BEGIN = 1, ROSYS_PROF_EV_END = 2, ROSYS_PROF_EV_OVERFLOW = 3,
    ROSYS_PROF_EV_SYNC = 4, ROSYS_PROF_EV_MARK = 5,
    ROSYS_PROF_EV_CLOCK = 6, ROSYS_PROF_EV_CLOCK_DATA = 7
} rosys_prof_event_t;

/* 8-byte wire record (little endian). For SYNC: zone = epoch & 0xFFFF, arg = epoch >> 16.
 * For OVERFLOW: zone = dropped count (saturated at 65535), arg = 0.
 * CLOCK is always followed by CLOCK_DATA: cycles = external_us & 0xFFFFFFFF,
 * zone = (external_us >> 32) & 0xFFFF, arg = (external_us >> 48) & 0xFF. */
typedef struct {
    uint32_t cycles;
    uint16_t zone;
    uint8_t type;
    uint8_t arg;          /* BEGIN/END/MARK: IPSR (exception number, saturated to 255) */
} rosys_prof_record_t;

typedef struct {
    uint32_t count, incomplete;
    uint32_t min_cycles, max_cycles;
    uint64_t total_cycles, self_cycles;
} rosys_prof_stat_t;

typedef struct {
    uint32_t magic;
    uint8_t version, enabled, dwt_ready, depth_max;
    uint32_t clock_hz;
    uint16_t zone_count, capacity;
    uint32_t dropped, mismatched, stack_overflow;
    uint32_t pair_overhead_cycles;   /* measured cost of one empty begin/end pair */
    uint32_t written;
} rosys_prof_header_t;

#if ROSYS_PROF_ENABLE
void rosys_prof_init(int dwt_ready, uint32_t clock_hz);
void rosys_prof_begin(uint16_t zone);
void rosys_prof_end(uint16_t zone);
void rosys_prof_mark(uint16_t zone);
void rosys_prof_tick(void);
/* Pair the current CYCCNT with an external clock (e.g. the O01 telemetry µs time base). */
void rosys_prof_clock(uint64_t external_us);
/* Packet: "RPRF" | ver u8 | flags u8 | count u16 | seq u32 | clock_hz u32 | dropped u32 | count*8 B | CRC-16/CCITT-FALSE(ver..records) u16.
 * Returns bytes written (0 if nothing pending or cap < 30). */
uint32_t rosys_prof_packet(uint8_t *buf, uint32_t cap);
uint32_t rosys_prof_drain(rosys_prof_record_t *out, uint32_t max);
const rosys_prof_header_t *rosys_prof_header(void);
const rosys_prof_stat_t *rosys_prof_stats(void);
extern const char *const rosys_prof_zone_names[ROSYS_PROF_ZONE_COUNT];
#define ROSYS_PROF_BEGIN(name) rosys_prof_begin(ROSYS_PROF_ID_##name)
#define ROSYS_PROF_END(name) rosys_prof_end(ROSYS_PROF_ID_##name)
#define ROSYS_PROF_MARK(name) rosys_prof_mark(ROSYS_PROF_ID_##name)
#define ROSYS_PROF_INIT(ready, hz) rosys_prof_init((ready), (hz))
#define ROSYS_PROF_TICK() rosys_prof_tick()
#define ROSYS_PROF_CLOCK(us) rosys_prof_clock(us)
#else
#define ROSYS_PROF_BEGIN(name) ((void)0)
#define ROSYS_PROF_END(name) ((void)0)
#define ROSYS_PROF_MARK(name) ((void)0)
#define ROSYS_PROF_INIT(ready, hz) ((void)0)
#define ROSYS_PROF_TICK() ((void)0)
#define ROSYS_PROF_CLOCK(us) ((void)0)
#endif

#endif
