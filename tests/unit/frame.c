#include "pixel.h"
#include <assert.h>
#include <string.h>
int main(void) {
    Frame f,g;
    uint8_t pwm[192];
    for(unsigned i=0;i<192;i++) ((unsigned char*)&f)[i]=i;
    frame_pack(&f,pwm);
    for(unsigned i=0;i<192;i++) assert(pwm[i]==(i%16)*12+i/16);
    demo_render(&f,0);
    demo_render(&g,400);
    assert(memcmp(&f,&g,sizeof f));
    demo_render(&g,1280);
    assert(!memcmp(&f,&g,sizeof f));
}
