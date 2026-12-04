/* ROSYS_PROF_ENABLE=0: instrumentation must compile to nothing. */
#include "rosys_prof.h"
volatile int sink;
int work(int x) { ROSYS_PROF_BEGIN(legs); sink = x * 3; ROSYS_PROF_END(legs); ROSYS_PROF_TICK(); return sink; }
