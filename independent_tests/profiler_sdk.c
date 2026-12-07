#include <assert.h>
#include <stdio.h>
#include "rosys_prof.h"

static uint32_t now, ctx;
uint32_t rosys_prof_port_cycles(void) { return ++now; }
uint32_t rosys_prof_port_ipsr(void) { return ctx; }
uint32_t rosys_prof_port_lock(void) { return 0; }
void rosys_prof_port_unlock(uint32_t key) { (void)key; }

int main(void) {
    rosys_prof_record_t records[8];
    rosys_prof_init(1,1000000);
    for (int i=0; i<5; ++i) ROSYS_PROF_MARK(legs);
    assert(rosys_prof_header()->dropped==1);
    assert(rosys_prof_drain(records,2)==2);
    ROSYS_PROF_CLOCK(0x12345678);
    assert(rosys_prof_drain(records,8)==2);
    ROSYS_PROF_CLOCK(0x12345678);
    assert(rosys_prof_drain(records,8)==3);
    assert(records[0].type==ROSYS_PROF_EV_OVERFLOW);
    assert(records[1].type==ROSYS_PROF_EV_CLOCK);
    assert(records[2].type==ROSYS_PROF_EV_CLOCK_DATA);
    assert(records[2].cycles==0x12345678);
    rosys_prof_init(1,1000000);
    ROSYS_PROF_BEGIN(legs); ROSYS_PROF_BEGIN(legs); ROSYS_PROF_BEGIN(legs);
    ROSYS_PROF_END(legs); ROSYS_PROF_END(legs); ROSYS_PROF_END(legs);
    assert(rosys_prof_header()->stack_overflow==1);
    assert(rosys_prof_header()->mismatched==0);
    assert(rosys_prof_stats()[ROSYS_PROF_ID_legs].total_cycles==8);
    rosys_prof_init(1,1000000);
    ROSYS_PROF_BEGIN(legs); ctx=19; ROSYS_PROF_END(legs);
    assert(rosys_prof_header()->mismatched==1);
    assert(rosys_prof_stats()[ROSYS_PROF_ID_legs].count==0);
    puts("PASS CLOCK atomic group, bounded legacy recursion, mismatched IPSR");
}
