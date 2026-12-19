#include "rgb3.h"
#include <stdio.h>
int main(void) {
    for (unsigned b=0;b<=100;b++)
        for (unsigned led=0;led<64;led++)
            for (unsigned c=0;c<3;c++)
                for (unsigned v=0;v<256;v++)
                    putchar(rgb3_pwm(v,b,led,c));
    return ferror(stdout);
}
