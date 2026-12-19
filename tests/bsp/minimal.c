#include "board.h"
int main(void) {
    board_init();
    for (;;) __asm__ volatile("wfi");
}
