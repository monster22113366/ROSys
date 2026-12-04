/* Port layer. Default: CMSIS Cortex-M7 using the project's existing bsp_dwt reader.
 * Host tests define ROSYS_PROF_PORT_HOST and provide the three functions themselves. */
#ifndef ROSYS_PROF_PORT_H
#define ROSYS_PROF_PORT_H
#include <stdint.h>

#ifdef ROSYS_PROF_PORT_HOST
uint32_t rosys_prof_port_cycles(void);
uint32_t rosys_prof_port_ipsr(void);
uint32_t rosys_prof_port_lock(void);
void rosys_prof_port_unlock(uint32_t state);
#else
#include "stm32h7xx.h"
#include "bsp_dwt.h"
static inline uint32_t rosys_prof_port_cycles(void) { return bsp_dwt_now(); }
static inline uint32_t rosys_prof_port_ipsr(void) { return __get_IPSR(); }
static inline uint32_t rosys_prof_port_lock(void) { uint32_t s = __get_PRIMASK(); __disable_irq(); return s; }
static inline void rosys_prof_port_unlock(uint32_t s) { __set_PRIMASK(s); }
#endif
#endif
