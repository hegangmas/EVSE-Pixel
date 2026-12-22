"""Pipeline upgrade checks: true-cosine wave, supersampling, temporal
accumulation. Compiles the real firmware sources with host cc."""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

HARNESS = r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "fx_util.h"
#include "temporal.h"
#include "aurora.h"
#include "lava.h"

int main(void) {
    /* True cosine: phase semantics and monotonic segments. */
    assert(fx_wave_i8(0) <= -126);
    assert(fx_wave_i8(64) >= -2 && fx_wave_i8(64) <= 2);
    assert(fx_wave_i8(128) >= 126);
    assert(fx_wave_i8(192) >= -2 && fx_wave_i8(192) <= 2);
    assert(fx_wave_i8(256) == fx_wave_i8(0));
    for (unsigned ph = 0; ph < 128; ph++)
        assert(fx_wave_i8(ph + 1) >= fx_wave_i8(ph));
    for (unsigned ph = 128; ph < 255; ph++)
        assert(fx_wave_i8(ph + 1) <= fx_wave_i8(ph));
    /* Cosine shape: quarter point of rising segment ~ -90 (triangle
       smoothstep would give ~-64). */
    int q = fx_wave_i8(32);
    assert(q < -80 && q > -100);

    /* Temporal accumulation converges to a constant frame. */
    TemporalState st;
    temporal_reset(&st);
    Frame f;
    memset(&f, 0, sizeof f);
    temporal_apply(&st, &f, 2); /* seed black */
    memset(&f, 200, sizeof f);
    int prev = 0;
    for (int i = 0; i < 30; i++) {
        Frame g;
        memset(&g, 200, sizeof g);
        temporal_apply(&st, &g, 2);
        assert(g.rgb[0][0][0] >= prev); /* monotone approach */
        prev = g.rgb[0][0][0];
    }
    assert(prev >= 199 && prev <= 200);

    /* Switching effect reseeds: no ghost of previous effect. */
    Frame h;
    memset(&h, 50, sizeof h);
    temporal_apply(&st, &h, 3);
    assert(h.rgb[0][0][0] == 50 && h.rgb[7][7][2] == 50);

    /* Supersampled field effects render sane, non-degenerate frames. */
    Frame a, l;
    memset(&a, 0, sizeof a);
    memset(&l, 0, sizeof l);
    aurora_render(&a, 5000);
    lava_render(&l, 5000);
    long sa = 0, sl = 0;
    for (int i = 0; i < 192; i++) {
        sa += ((unsigned char *)a.rgb)[i];
        sl += ((unsigned char *)l.rgb)[i];
    }
    assert(sa / 192 > 10 && sa / 192 < 120);
    assert(sl / 192 > 10 && sl / 192 < 120);
    printf("pipeline OK aurora_mean=%ld lava_mean=%ld\n", sa / 192, sl / 192);
    return 0;
}
"""


def test_pipeline_harness():
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "harness.c"
        src.write_text(HARNESS)
        exe = Path(td) / "harness"
        cmd = [
            "cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
            "-I", str(ROOT / "firmware/effects"),
            "-I", str(ROOT / "firmware/services/scheduler"),
            "-I", str(ROOT / "shared"),
            str(src),
            str(ROOT / "firmware/effects/fx_util.c"),
            str(ROOT / "firmware/effects/aurora.c"),
            str(ROOT / "firmware/effects/lava.c"),
            "-o", str(exe),
        ]
        subprocess.run(cmd, check=True)
        out = subprocess.run([str(exe)], check=True, capture_output=True,
                             text=True).stdout
    assert "pipeline OK" in out
