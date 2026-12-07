#include <cstdint>

#if STRESS_BUILD
constexpr unsigned workspace_words = 8192;
#else
constexpr unsigned workspace_words = 3072;
#endif
static volatile std::uint32_t planner_workspace[workspace_words] __attribute__((section(".workspace")));
extern "C" int planner_tick(unsigned value) {
    unsigned index = value & 255;
    planner_workspace[workspace_words-1] = value * 3u + planner_workspace[index];
    planner_workspace[index] = planner_workspace[workspace_words-1] ^ 17u;
    return static_cast<int>(planner_workspace[index]);
}
