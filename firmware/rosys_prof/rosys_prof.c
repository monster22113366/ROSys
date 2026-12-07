#include "rosys_prof.h"
#if ROSYS_PROF_ENABLE
#include "rosys_prof_port.h"

#ifndef ROSYS_PROF_CAPACITY
#define ROSYS_PROF_CAPACITY 512u      /* records; power of two */
#endif
#ifndef ROSYS_PROF_MAX_DEPTH
#define ROSYS_PROF_MAX_DEPTH 16u
#endif
_Static_assert((ROSYS_PROF_CAPACITY & (ROSYS_PROF_CAPACITY - 1u)) == 0u, "capacity must be a power of two");
_Static_assert(ROSYS_PROF_CAPACITY <= 65535u, "capacity fits the header");
_Static_assert(sizeof(rosys_prof_record_t) == 8u, "wire record is 8 bytes");

const char *const rosys_prof_zone_names[ROSYS_PROF_ZONE_COUNT] = {
#define ROSYS_PROF_ZONE(name) #name,
#include "rosys_prof_zones.def"
#undef ROSYS_PROF_ZONE
};

typedef struct { uint16_t zone; uint32_t start; uint32_t child; uint8_t ctx; } frame_t;

static rosys_prof_record_t s_ring[ROSYS_PROF_CAPACITY];
static uint32_t s_head, s_tail;              /* head: producer (any context, locked); tail: drain */
static uint32_t s_pending_drops, s_epoch, s_last;
static frame_t s_stack[ROSYS_PROF_MAX_DEPTH];
static uint32_t s_depth, s_suppressed_depth;
static int s_sync_pending;
static rosys_prof_stat_t s_stats[ROSYS_PROF_ZONE_COUNT];
static rosys_prof_header_t s_header;
static uint32_t s_packet_seq;

static int push_locked(uint32_t cycles, uint16_t zone, uint8_t type, uint8_t arg) {
    if (s_head - s_tail >= ROSYS_PROF_CAPACITY)
        return 0;
    rosys_prof_record_t *r = &s_ring[s_head & (ROSYS_PROF_CAPACITY - 1u)];
    r->cycles = cycles; r->zone = zone; r->type = type; r->arg = arg;
    s_head++;
    s_header.written++;
    return 1;
}

/* Reserve the whole record group, including pending diagnostics. */
static int reserve_locked(uint32_t cycles, uint32_t count) {
    if (cycles < s_last) {
        s_epoch++;
        s_sync_pending = 1;
    }
    s_last = cycles;
    const uint32_t needed = count + (s_pending_drops != 0u) + (s_sync_pending != 0);
    if (needed > ROSYS_PROF_CAPACITY - (s_head - s_tail)) {
        s_pending_drops += count;
        s_header.dropped += count;
        return 0;
    }
    if (s_sync_pending) {
        push_locked(cycles, (uint16_t)s_epoch, ROSYS_PROF_EV_SYNC, (uint8_t)(s_epoch >> 16));
        s_sync_pending = 0;
    }
    if (s_pending_drops) {
        push_locked(cycles, (uint16_t)(s_pending_drops > 0xFFFFu ? 0xFFFFu : s_pending_drops), ROSYS_PROF_EV_OVERFLOW, 0u);
        s_pending_drops = 0u;
    }
    return 1;
}

static void record_locked(uint32_t cycles, uint16_t zone, uint8_t type, uint8_t arg) {
    if (reserve_locked(cycles, 1u))
        push_locked(cycles, zone, type, arg);
}

static uint8_t ipsr8(void) { uint32_t v = rosys_prof_port_ipsr(); return (uint8_t)(v > 255u ? 255u : v); }

void rosys_prof_init(int dwt_ready, uint32_t clock_hz) {
    uint32_t key = rosys_prof_port_lock();
    s_head = s_tail = s_pending_drops = s_epoch = s_depth = s_suppressed_depth = s_packet_seq = 0u;
    s_sync_pending = 0;
    dwt_ready = dwt_ready && clock_hz != 0u;
    for (unsigned i = 0; i < ROSYS_PROF_ZONE_COUNT; ++i) {
        rosys_prof_stat_t z = {0u, 0u, UINT32_MAX, 0u, 0u, 0u};
        s_stats[i] = z;
    }
    rosys_prof_header_t h = {ROSYS_PROF_MAGIC, ROSYS_PROF_VERSION, 0u, (uint8_t)(dwt_ready != 0), 0u, clock_hz,
                             ROSYS_PROF_ZONE_COUNT, ROSYS_PROF_CAPACITY, 0u, 0u, 0u, 0u, 0u};
    s_header = h;
    s_last = dwt_ready ? rosys_prof_port_cycles() : 0u;
    rosys_prof_port_unlock(key);
    if (!dwt_ready || ROSYS_PROF_ZONE_COUNT == 0u)
        return;
    /* Overhead calibration: time an empty pair without recording it. */
    uint32_t best = UINT32_MAX;
    for (unsigned k = 0; k < 8u; ++k) {
        uint32_t t0 = rosys_prof_port_cycles();
        uint32_t key2 = rosys_prof_port_lock();
        volatile uint32_t sink = rosys_prof_port_cycles() + rosys_prof_port_ipsr();
        (void)sink;
        rosys_prof_port_unlock(key2);
        key2 = rosys_prof_port_lock();
        sink = rosys_prof_port_cycles() + rosys_prof_port_ipsr();
        rosys_prof_port_unlock(key2);
        uint32_t d = rosys_prof_port_cycles() - t0;
        if (d < best) best = d;
    }
    s_header.pair_overhead_cycles = best;
    s_header.enabled = 1u;
}

void rosys_prof_begin(uint16_t zone) {
    if (!s_header.enabled || zone >= ROSYS_PROF_ZONE_COUNT) return;
    uint32_t key = rosys_prof_port_lock();
    const uint32_t now = rosys_prof_port_cycles();
    const uint8_t ctx = ipsr8();
    if (s_depth < ROSYS_PROF_MAX_DEPTH && s_suppressed_depth == 0u) {
        s_stack[s_depth].ctx = ctx;
        s_stack[s_depth].zone = zone; s_stack[s_depth].start = now; s_stack[s_depth].child = 0u;
        s_depth++;
        if (s_depth > s_header.depth_max) s_header.depth_max = (uint8_t)s_depth;
    } else {
        s_header.stack_overflow++;
        s_suppressed_depth++;
    }
    record_locked(now, zone, ROSYS_PROF_EV_BEGIN, ctx);
    rosys_prof_port_unlock(key);
}

void rosys_prof_end(uint16_t zone) {
    if (!s_header.enabled || zone >= ROSYS_PROF_ZONE_COUNT) return;
    uint32_t key = rosys_prof_port_lock();
    const uint32_t now = rosys_prof_port_cycles();
    const uint8_t ctx = ipsr8();
    record_locked(now, zone, ROSYS_PROF_EV_END, ctx);
    if (s_suppressed_depth) {
        s_suppressed_depth--;
    } else if (s_depth == 0u || s_stack[s_depth - 1u].zone != zone || s_stack[s_depth - 1u].ctx != ctx) {
        s_header.mismatched++;
        s_stats[zone].incomplete++;
    } else {
        frame_t f = s_stack[--s_depth];
        const uint32_t d = now - f.start;            /* modular: valid for d < 2^32 */
        rosys_prof_stat_t *s = &s_stats[zone];
        s->count++;
        s->total_cycles += d;
        s->self_cycles += d - (f.child > d ? d : f.child);
        if (d < s->min_cycles) s->min_cycles = d;
        if (d > s->max_cycles) s->max_cycles = d;
        if (s_depth) s_stack[s_depth - 1u].child += d;
    }
    rosys_prof_port_unlock(key);
}

void rosys_prof_mark(uint16_t zone) {
    if (!s_header.enabled || zone >= ROSYS_PROF_ZONE_COUNT) return;
    uint32_t key = rosys_prof_port_lock();
    record_locked(rosys_prof_port_cycles(), zone, ROSYS_PROF_EV_MARK, ipsr8());
    rosys_prof_port_unlock(key);
}

void rosys_prof_tick(void) {
    if (!s_header.enabled) return;
    uint32_t key = rosys_prof_port_lock();
    const uint32_t now = rosys_prof_port_cycles();
    if (reserve_locked(now, 1u))
        push_locked(now, (uint16_t)s_epoch, ROSYS_PROF_EV_SYNC, (uint8_t)(s_epoch >> 16));
    rosys_prof_port_unlock(key);
}

void rosys_prof_clock(uint64_t external_us) {
    if (!s_header.enabled) return;
    uint32_t key = rosys_prof_port_lock();
    const uint32_t now = rosys_prof_port_cycles();
    if (reserve_locked(now, 2u)) {
        push_locked(now, 0u, ROSYS_PROF_EV_CLOCK, 0u);
        push_locked((uint32_t)external_us, (uint16_t)(external_us >> 32), ROSYS_PROF_EV_CLOCK_DATA, (uint8_t)(external_us >> 48));
    }
    rosys_prof_port_unlock(key);
}

static uint16_t crc16(const uint8_t *p, uint32_t n) {
    uint16_t crc = 0xFFFFu;
    for (uint32_t i = 0; i < n; ++i) {
        crc ^= (uint16_t)p[i] << 8;
        for (unsigned b = 0; b < 8u; ++b) crc = (uint16_t)((crc << 1) ^ ((crc & 0x8000u) ? 0x1021u : 0u));
    }
    return crc;
}
static void put32(uint8_t *p, uint32_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24); }

uint32_t rosys_prof_packet(uint8_t *buf, uint32_t cap) {
    if (buf == 0 || cap < 30u) return 0u;
    uint32_t max = (cap - 22u) / 8u;
    if (max > 0xFFFFu) max = 0xFFFFu;
    rosys_prof_record_t *recs = (rosys_prof_record_t *)0;
    uint32_t n = 0u;
    uint8_t *p = buf + 20;
    while (n < max) {
        rosys_prof_record_t r;
        if (rosys_prof_drain(&r, 1u) != 1u) break;
        put32(p, r.cycles); p[4] = (uint8_t)r.zone; p[5] = (uint8_t)(r.zone >> 8); p[6] = r.type; p[7] = r.arg;
        p += 8; n++;
    }
    (void)recs;
    if (n == 0u) return 0u;
    buf[0] = 'R'; buf[1] = 'P'; buf[2] = 'R'; buf[3] = 'F';
    buf[4] = ROSYS_PROF_VERSION; buf[5] = 0u; buf[6] = (uint8_t)n; buf[7] = (uint8_t)(n >> 8);
    put32(buf + 8, s_packet_seq++); put32(buf + 12, s_header.clock_hz); put32(buf + 16, s_header.dropped);
    const uint16_t crc = crc16(buf + 4, 16u + 8u * n);
    p[0] = (uint8_t)crc; p[1] = (uint8_t)(crc >> 8);
    return 22u + 8u * n;
}

uint32_t rosys_prof_drain(rosys_prof_record_t *out, uint32_t max) {
    uint32_t n = 0u;
    if (out == 0) return 0u;
    while (n < max) {
        uint32_t key = rosys_prof_port_lock();
        if (s_tail == s_head) { rosys_prof_port_unlock(key); break; }
        out[n++] = s_ring[s_tail & (ROSYS_PROF_CAPACITY - 1u)];
        s_tail++;
        rosys_prof_port_unlock(key);
    }
    return n;
}

const rosys_prof_header_t *rosys_prof_header(void) { return &s_header; }
const rosys_prof_stat_t *rosys_prof_stats(void) { return s_stats; }
#endif
