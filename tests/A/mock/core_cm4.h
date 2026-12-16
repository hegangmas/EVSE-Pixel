#pragma once
#include <stdint.h>
static unsigned reload;
static int SysTick_Config(unsigned n) { reload=n; return 0; }
