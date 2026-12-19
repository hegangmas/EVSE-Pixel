#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "matrix.h"

static void check_frame(const Frame *f) {
    unsigned lit = 0;
    for (unsigned y = 0; y < 8; ++y) {
        for (unsigned x = 0; x < 8; ++x) {
            if (f->rgb[y][x][1] > 10u) ++lit;
        }
    }
    assert(lit > 0u);
}

int main(int argc, char **argv) {
    Frame a, b;
    /* Determinism check */
    matrix_render(&a, 0u);
    matrix_render(&b, 0u);
    assert(memcmp(&a, &b, sizeof a) == 0);
    check_frame(&a);

    /* Continuity check: consecutive 16ms frames must not jump by full-on->off on head */
    int max_delta = 0;
    for (uint32_t t = 0; t < 10000u; t += 17u) {
        matrix_render(&a, t);
        matrix_render(&b, t + 17u);
        check_frame(&b);
        for (unsigned y = 0; y < 8; ++y) {
            for (unsigned x = 0; x < 8; ++x) {
                for (unsigned c = 0; c < 3; ++c) {
                    int d = (int)b.rgb[y][x][c] - (int)a.rgb[y][x][c];
                    if (d < 0) d = -d;
                    if (d > max_delta) max_delta = d;
                }
            }
        }
    }
    /* Smoothness invariant: at ~60 FPS, max single-channel step should be well below 100 */
    fprintf(stderr, "matrix max 17ms channel step: %d\n", max_delta);
    assert(max_delta < 100);

    if (argc > 1 && strcmp(argv[1], "--html") == 0) {
        puts("<!doctype html><html><head><meta charset='utf-8'><title>EVSE-Pixel Matrix 60 FPS Preview</title>");
        puts("<style>body{background:#090b0a;color:#9df5c1;font-family:monospace;display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:100vh;margin:0}");
        puts("#g{display:grid;grid-template-columns:repeat(8,36px);gap:10px;padding:24px;background:#0e1210;border-radius:16px;box-shadow:0 0 40px #000}");
        puts(".p{width:36px;height:36px;border-radius:8px;background:#020403}</style></head><body>");
        puts("<h3>EVSE-Pixel Matrix Rain · 60 FPS C-Kernel Preview (Cool-Green White-Head)</h3><div id='g'></div><script>");
        puts("const F=[");
        for (unsigned i = 0; i < 360u; ++i) {
            matrix_render(&a, (i * 1000u) / 60u);
            fputs("[", stdout);
            for (unsigned y = 0; y < 8; ++y) {
                for (unsigned x = 0; x < 8; ++x) {
                    printf("'%02x%02x%02x',", a.rgb[y][x][0], a.rgb[y][x][1], a.rgb[y][x][2]);
                }
            }
            puts("],");
        }
        puts("];const g=document.getElementById('g'),c=[];for(let i=0;i<64;i++){const d=document.createElement('div');d.className='p';g.appendChild(d);c.push(d)}");
        puts("let f=0;setInterval(()=>{const p=F[f++%F.length];for(let i=0;i<64;i++){const h='#'+p[i];c[i].style.background=h;c[i].style.boxShadow='0 0 12px '+h}},1000/60);");
        puts("</script></body></html>");
    }
    return 0;
}
