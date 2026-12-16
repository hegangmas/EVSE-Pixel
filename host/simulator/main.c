#include <stdio.h>
#include "pixel.h"
int main(void) {
    puts("<!doctype html><meta charset=utf-8><title>EVSE Pixel</title>"
         "<style>body{background:#101b26;color:#cfe7ec;font:16px system-ui;text-align:center;padding:5vh}"
         "main{margin:32px auto;display:grid;grid-template-columns:repeat(8,1fr);gap:2%;width:min(72vw,54vh);aspect-ratio:1}"
         "i{border-radius:50%}button{padding:10px 24px}</style>"
         "<h1>EVSE Pixel · RevA</h1>8 × 8 &nbsp; / &nbsp; OFFLINE PREVIEW<main></main>"
         "<button>Pause</button><script>const frames=[");
    for (unsigned t=0;t<1280;t+=40) {
        Frame f;
        demo_render(&f,t);
        printf("[");
        for(unsigned i=0;i<64;i++) {
            uint8_t *p=f.rgb[i/8][i%8];
            printf("'%02x%02x%02x',",p[0],p[1],p[2]);
        }
        puts("],");
    }
    puts("];let t=0,run=true;const b=document.querySelector('button');"
         "b.onclick=()=>{run=!run;b.textContent=run?'Pause':'Play'};"
         "const leds=frames[0].map(()=>document.querySelector('main').appendChild(document.createElement('i')));"
         "setInterval(()=>{if(run)frames[t++%frames.length].forEach((c,i)=>leds[i].style.background='#'+c)},40)</script>");
}
