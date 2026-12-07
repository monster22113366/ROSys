#pragma once
#ifndef APP_TELEMETRY_ENABLE
#define APP_TELEMETRY_ENABLE 0
#endif
#define APP_WHEEL_ENABLE 0
#define APP_RC_ENABLE_DEFAULT 0
#define APP_CHASSIS_IGNORE_LEGS 0
#define APP_CTRL_HZ 500u
#define APP_CTRL_TASK_NUM 1u
#define APP_DIV_TICK 1u
typedef enum { APP_TASK_TICK = 0, APP_TASK_CYCLE_END } app_ctrl_task_t;
