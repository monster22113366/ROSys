/* Host tests for firmware/rosys_prof. Build: tests/prof/run.sh */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "rosys_prof.h"

static uint32_t g_cycles, g_ipsr, g_locked, g_lock_calls;
uint32_t rosys_prof_port_cycles(void) { return g_cycles; }
uint32_t rosys_prof_port_ipsr(void) { return g_ipsr; }
uint32_t rosys_prof_port_lock(void) { g_lock_calls++; uint32_t s = g_locked; g_locked = 1; return s; }
void rosys_prof_port_unlock(uint32_t s) { g_locked = s; }

#define CHECK(c) do { if (!(c)) { fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, #c); exit(1); } } while (0)
static int g_tests;
#define TEST(name) static void name(void)
#define RUN(name) do { name(); g_tests++; printf("ok %s\n", #name); } while (0)

static uint32_t drain_all(rosys_prof_record_t *out, uint32_t max) { return rosys_prof_drain(out, max); }

TEST(disabled_until_dwt_ready) {
    rosys_prof_init(0, 100000000u);
    ROSYS_PROF_BEGIN(legs); ROSYS_PROF_END(legs);
    rosys_prof_record_t r[4];
    CHECK(drain_all(r, 4) == 0);
    CHECK(rosys_prof_header()->enabled == 0);
    CHECK(rosys_prof_stats()[ROSYS_PROF_ID_legs].count == 0);
}

TEST(nesting_and_self_time) {
    g_cycles = 1000; rosys_prof_init(1, 100000000u);
    g_cycles = 2000; ROSYS_PROF_BEGIN(legs);
    g_cycles = 2100; ROSYS_PROF_BEGIN(kin);
    g_cycles = 2400; ROSYS_PROF_END(kin);
    g_cycles = 3000; ROSYS_PROF_END(legs);
    const rosys_prof_stat_t *s = rosys_prof_stats();
    CHECK(s[ROSYS_PROF_ID_legs].count == 1 && s[ROSYS_PROF_ID_legs].total_cycles == 1000);
    CHECK(s[ROSYS_PROF_ID_legs].self_cycles == 700);
    CHECK(s[ROSYS_PROF_ID_kin].total_cycles == 300 && s[ROSYS_PROF_ID_kin].self_cycles == 300);
    CHECK(rosys_prof_header()->depth_max == 2);
    rosys_prof_record_t r[8];
    uint32_t n = drain_all(r, 8);
    CHECK(n == 4 && r[0].type == ROSYS_PROF_EV_BEGIN && r[3].type == ROSYS_PROF_EV_END && r[1].zone == ROSYS_PROF_ID_kin);
}

TEST(interrupt_preemption) {
    g_cycles = 0; rosys_prof_init(1, 100000000u);
    g_ipsr = 0;  g_cycles = 100; ROSYS_PROF_BEGIN(legs);
    g_ipsr = 38; g_cycles = 150; ROSYS_PROF_BEGIN(can_isr);   /* FDCAN IRQ preempts */
    g_cycles = 190; ROSYS_PROF_END(can_isr);
    g_ipsr = 0;  g_cycles = 300; ROSYS_PROF_END(legs);
    const rosys_prof_stat_t *s = rosys_prof_stats();
    CHECK(s[ROSYS_PROF_ID_legs].total_cycles == 200);          /* inclusive wall time */
    CHECK(s[ROSYS_PROF_ID_legs].self_cycles == 160);           /* instrumented ISR removed */
    rosys_prof_record_t r[8]; uint32_t n = drain_all(r, 8);
    CHECK(n == 4 && r[1].arg == 38 && r[0].arg == 0);
}

TEST(wraparound) {
    g_cycles = 0xFFFFFF00u; rosys_prof_init(1, 100000000u);
    ROSYS_PROF_BEGIN(legs);
    g_cycles = 0x00000100u; ROSYS_PROF_END(legs);              /* crossed 2^32 */
    CHECK(rosys_prof_stats()[ROSYS_PROF_ID_legs].total_cycles == 0x200);
    rosys_prof_record_t r[8]; uint32_t n = drain_all(r, 8);
    CHECK(n == 3 && r[1].type == ROSYS_PROF_EV_SYNC && r[1].zone == 1);   /* epoch announced */
}

TEST(overflow_drops_are_counted_not_faked) {
    g_cycles = 10; rosys_prof_init(1, 100000000u);
    for (int i = 0; i < 300; ++i) { g_cycles += 10; ROSYS_PROF_BEGIN(kin); g_cycles += 5; ROSYS_PROF_END(kin); }
    const rosys_prof_header_t *h = rosys_prof_header();
    CHECK(h->dropped == 600 - 512);
    CHECK(rosys_prof_stats()[ROSYS_PROF_ID_kin].count == 300);   /* on-target stats unaffected */
    rosys_prof_record_t r[600]; uint32_t n = drain_all(r, 600);
    CHECK(n == 512);
    g_cycles += 10; ROSYS_PROF_MARK(legs);
    n = drain_all(r, 4);
    CHECK(n == 2 && r[0].type == ROSYS_PROF_EV_OVERFLOW && r[0].zone == 88 && r[1].type == ROSYS_PROF_EV_MARK);
}

TEST(mismatch_and_bad_zone) {
    g_cycles = 0; rosys_prof_init(1, 100000000u);
    ROSYS_PROF_END(legs);                                       /* empty stack */
    ROSYS_PROF_BEGIN(legs); ROSYS_PROF_END(kin);                /* wrong zone */
    rosys_prof_begin(999); rosys_prof_end(999);                 /* ignored */
    CHECK(rosys_prof_header()->mismatched == 2);
    CHECK(rosys_prof_stats()[ROSYS_PROF_ID_kin].incomplete == 1);
    CHECK(rosys_prof_stats()[ROSYS_PROF_ID_legs].count == 0);
}

TEST(lock_is_balanced) {
    g_locked = 0; rosys_prof_init(1, 1u);
    ROSYS_PROF_BEGIN(legs); ROSYS_PROF_END(legs); ROSYS_PROF_TICK(); ROSYS_PROF_CLOCK(5u);
    rosys_prof_record_t r[8]; drain_all(r, 8);
    CHECK(g_locked == 0);
}

static uint16_t crc16(const uint8_t *p, uint32_t n) {
    uint16_t crc = 0xFFFFu;
    for (uint32_t i = 0; i < n; ++i) { crc ^= (uint16_t)p[i] << 8; for (int b = 0; b < 8; ++b) crc = (uint16_t)((crc << 1) ^ ((crc & 0x8000u) ? 0x1021u : 0u)); }
    return crc;
}

TEST(packet_and_clock) {
    g_cycles = 50; rosys_prof_init(1, 100000000u);
    g_cycles = 60; ROSYS_PROF_CLOCK(0x0123456789ABull);
    uint8_t buf[256]; uint32_t len = rosys_prof_packet(buf, sizeof buf);
    CHECK(len == 22 + 16);
    CHECK(memcmp(buf, "RPRF", 4) == 0 && buf[4] == 1 && buf[6] == 2);
    uint16_t crc = (uint16_t)(buf[len - 2] | buf[len - 1] << 8);
    CHECK(crc == crc16(buf + 4, len - 6));
    CHECK(buf[20 + 6] == ROSYS_PROF_EV_CLOCK && buf[28 + 6] == ROSYS_PROF_EV_CLOCK_DATA);
    CHECK(rosys_prof_packet(buf, sizeof buf) == 0);
}

/* Scenario for the Python host analysis: 500 Hz control tick for 1.2 s at 100 MHz with nested
 * zones, CAN ISR preemption, a forced overflow burst, a CYCCNT wrap and clock syncs. */
static void scenario(const char *path) {
    FILE *f = fopen(path, "wb");
    CHECK(f != NULL);
    uint8_t buf[4096];
    g_cycles = 0xFF000000u; g_ipsr = 0; rosys_prof_init(1, 100000000u);
    for (int tick = 0; tick < 600; ++tick) {
        uint32_t base = 0xFF000000u + (uint32_t)tick * 200000u;   /* wraps after ~84 ticks */
        g_ipsr = 54; g_cycles = base; ROSYS_PROF_BEGIN(ctrl_tick);
        if (tick % 50 == 0) ROSYS_PROF_CLOCK(5000000ull + (uint64_t)tick * 2000ull);
        g_cycles = base + 500; ROSYS_PROF_BEGIN(legs);
        g_cycles = base + 900; ROSYS_PROF_BEGIN(kin);
        g_cycles = base + 900 + 1500 + (uint32_t)(tick % 7) * 100; ROSYS_PROF_END(kin);
        if (tick % 3 == 0) { g_ipsr = 38; g_cycles += 200; ROSYS_PROF_BEGIN(can_isr); g_cycles += 800; ROSYS_PROF_END(can_isr); g_ipsr = 54; }
        g_cycles = base + 30000; ROSYS_PROF_END(legs);
        g_cycles = base + 32000; ROSYS_PROF_END(ctrl_tick);
        ROSYS_PROF_TICK();
        if (tick >= 400 && tick < 470) continue;                 /* consumer stalls → ring overflows */
        uint32_t len;
        while ((len = rosys_prof_packet(buf, sizeof buf)) != 0) CHECK(fwrite(buf, 1, len, f) == len);
    }
    uint32_t len;
    while ((len = rosys_prof_packet(buf, sizeof buf)) != 0) fwrite(buf, 1, len, f);
    fclose(f);
    const rosys_prof_header_t *h = rosys_prof_header();
    const rosys_prof_stat_t *s = rosys_prof_stats();
    FILE *j = fopen(".scenario_target_stats.json", "w");
    fprintf(j, "{\"dropped\":%u,\"zones\":{", h->dropped);
    for (unsigned z = 0; z < ROSYS_PROF_ZONE_COUNT; ++z)
        fprintf(j, "%s\"%s\":{\"count\":%u,\"total\":%llu,\"self\":%llu,\"min\":%u,\"max\":%u}", z ? "," : "", rosys_prof_zone_names[z],
                s[z].count, (unsigned long long)s[z].total_cycles, (unsigned long long)s[z].self_cycles, s[z].min_cycles, s[z].max_cycles);
    fprintf(j, "}}\n");
    fclose(j);
}

int main(int argc, char **argv) {
    if (argc == 3 && strcmp(argv[1], "--scenario") == 0) { scenario(argv[2]); return 0; }
    RUN(disabled_until_dwt_ready); RUN(nesting_and_self_time); RUN(interrupt_preemption); RUN(wraparound);
    RUN(overflow_drops_are_counted_not_faked); RUN(mismatch_and_bad_zone); RUN(lock_is_balanced); RUN(packet_and_clock);
    printf("%d host tests passed\n", g_tests);
    return 0;
}
