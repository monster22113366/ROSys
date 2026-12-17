static volatile unsigned counter;

void Reset_Handler(void) {
    for (;;) {
        counter += BOARD_FAMILY;
    }
}
