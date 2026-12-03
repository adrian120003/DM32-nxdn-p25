#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Experimental RX-only STQC integration for the patched DM32 RadioFoundry tree.
A saved RX-only FM channel named S followed by 15 raw tone symbols (0..4)
selects an exact 7-tone + 8-tone match. No encoder or radio transmission.
"""
from pathlib import Path
import sys
import subprocess
import tempfile

HEADER = r"""
#ifndef DM32_STQC_RX_H
#define DM32_STQC_RX_H
#include <stdint.h>
#include <stdbool.h>
#include <string.h>

typedef struct {
    int32_t a[5], b[5];
    int64_t energy;
    uint8_t samples, silence, run, len;
    int8_t tone;
    bool bad, armed, paired;
    char raw[8], match[15];
} stqc_rx_t;

static inline bool stqc_name(const char *name)
{
    if (name[0] != 'S') return false;
    for (unsigned i = 1; i <= 15; ++i)
        if (name[i] < '0' || name[i] > '4') return false;
    return name[16] == 0;
}

static inline void stqc_reset(stqc_rx_t *s, const char *name)
{
    memset(s, 0, sizeof *s);
    s->tone = -1;
    s->silence = 27;
    memcpy(s->match, name + 1, 15);
}

static inline void stqc_finish_tone(stqc_rx_t *s)
{
    if (s->tone < 0) return;
    if (s->run < 6 || s->run > 14 || s->len >= sizeof s->raw)
        s->bad = true;
    else
        s->raw[s->len++] = (char)('0' + s->tone);
    s->tone = -1;
    s->run = 0;
}

static inline bool stqc_block(stqc_rx_t *s, int k)
{
    if (k < 0) {
        if (s->silence < 27) ++s->silence;
        if (s->silence == 3) stqc_finish_tone(s);
        if (s->silence == 15) {
            bool hit = !s->bad && s->paired && s->len == 8 &&
                       !memcmp(s->raw, s->match + 7, 8);
            s->armed = !s->bad && s->len == 7 &&
                       !memcmp(s->raw, s->match, 7);
            s->len = 0;
            s->bad = s->paired = false;
            return hit;
        }
        if (s->silence == 27) s->armed = false;
        return false;
    }
    if (s->silence >= 15) {
        s->paired = s->armed && s->silence <= 26;
        s->armed = false;
    } else if (s->silence >= 3 && s->len) {
        s->bad = true;
    }
    s->silence = 0;
    if (s->tone != k) {
        stqc_finish_tone(s);
        s->tone = (int8_t)k;
    }
    if (s->run < 255) ++s->run;
    return false;
}

static inline bool stqc_feed(stqc_rx_t *s, const int16_t *pcm, unsigned count)
{
    /* 8 kHz, 80 samples, Goertzel 2*cos(w) in Q14; no floating point on MCU. */
    static const int32_t c[5] = {23532,19323,13812,5253,-2699};
    bool hit = false;
    while (count--) {
        int32_t x = *pcm++ / 64;
        s->energy += (int64_t)x * x;
        for (unsigned i = 0; i < 5; ++i) {
            int32_t v = x + (int32_t)(((int64_t)c[i] * s->a[i]) / 16384) - s->b[i];
            s->b[i] = s->a[i]; s->a[i] = v;
        }
        if (++s->samples != 80) continue;
        int64_t best = 0, next = 0;
        int k = -1;
        for (unsigned i = 0; i < 5; ++i) {
            int64_t a = s->a[i], b = s->b[i];
            int64_t p = a*a + b*b - (c[i]*a*b)/16384;
            if (p > best) { next = best; best = p; k = (int)i; }
            else if (p > next) next = p;
            s->a[i] = s->b[i] = 0;
        }
        if (s->energy < 1280 || best < 20*s->energy || best < 3*next) k = -1;
        s->samples = 0; s->energy = 0;
        if (stqc_block(s, k)) hit = true;
    }
    return hit;
}
#endif
"""

TEST = r"""
#include "stqc_rx.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>
static void tone(stqc_rx_t *s, char ch, unsigned ms, unsigned *hits)
{
    static const unsigned hz[] = {980,1197,1446,1795,2105};
    int16_t samples[80];
    for (unsigned j = 0; j < ms/10; ++j) {
        for (unsigned i=0; i<80; ++i)
            samples[i] = ch == '-' ? 0 : (int16_t)(12000*sin(6.283185307179586*hz[ch-'0']*(j*80+i)/8000.0));
        *hits += stqc_feed(s, samples, 80);
    }
}
static unsigned call(const char *name, const char *a, const char *b, unsigned gap)
{
    stqc_rx_t s; unsigned hits=0;
    stqc_reset(&s,name);
    while (*a) tone(&s,*a++,100,&hits);
    tone(&s,'-',gap,&hits);
    while (*b) tone(&s,*b++,100,&hits);
    tone(&s,'-',200,&hits);
    return hits;
}
int main(void)
{
    const char *name="S012301203210321";
    assert(stqc_name(name));
    assert(!stqc_name("ordinary"));
    assert(call(name,"0123012","03210321",200)==1);
    assert(call(name,"0123013","03210321",200)==0);
    assert(call(name,"0123012","03210320",200)==0);
    assert(call(name,"0123012","03210321",400)==0);
    assert(call(name,"0123012","",200)==0);
    puts("STQC synthetic RX tests passed");
}
"""

def replace_once(text, old, new):
    if text.count(old) != 1:
        raise RuntimeError("STQC integration anchor missing or ambiguous: " + old[:120])
    return text.replace(old, new, 1)

def integrate(tree):
    path = tree / "core/radio/radio_sm.c"
    text = path.read_text()
    (path.parent / "stqc_rx.h").write_text(HEADER)
    anchor = "static bool mdc_rx_wanted(const radio_sm_t *sm)"
    text = replace_once(text, anchor, """#include "radio/stqc_rx.h"
static stqc_rx_t stqc_decoder;
static bool stqc_active;
static uint32_t stqc_hz;
static uint32_t stqc_alarm_ms;

static bool stqc_channel(const radio_sm_t *sm)
{
    return sm->view.ch.rx_only && stqc_name(sm->view.ch.name);
}

""" + anchor)
    text = replace_once(text,
        "ch->ani_type != CODEPLUG_ANI_MDC1200 || !(ch->ani_opts & CODEPLUG_ANI_DECODE)",
        "(!stqc_channel(sm) && (ch->ani_type != CODEPLUG_ANI_MDC1200 || !(ch->ani_opts & CODEPLUG_ANI_DECODE)))")
    text = replace_once(text, "static void mdc_rx_stop(radio_sm_t *sm)\n{",
        "static void mdc_rx_stop(radio_sm_t *sm)\n{\n\tstqc_active = false;")
    text = replace_once(text, "\tif (!mdc_rx_wanted(sm)) {",
        """    bool stqc = stqc_channel(sm);
    if (stqc_active && (!stqc || stqc_hz != sm->view.ch.rx_hz ||
        memcmp(stqc_decoder.match, sm->view.ch.name + 1, 15)))
        mdc_rx_stop(sm);
    if (stqc && stqc_alarm_ms && now_ms - stqc_alarm_ms < 2000u) {
        mdc_rx_stop(sm);
        return;
    }
    if (stqc_alarm_ms && now_ms - stqc_alarm_ms >= 2000u)
        stqc_alarm_ms = 0;
    if (!mdc_rx_wanted(sm)) {""")
    text = replace_once(text, "\t\tmdc1200_dec_init(dec);",
        """        if (stqc) {
            stqc_reset(&stqc_decoder, sm->view.ch.name);
            stqc_hz = sm->view.ch.rx_hz;
        } else {
            mdc1200_dec_init(dec);
        }""")
    text = replace_once(text, "\tuint16_t max, n;\n\tint16_t *buf = aprs_rx_samples(&max);",
        """    if (stqc && !stqc_active) {
        stqc_reset(&stqc_decoder, sm->view.ch.name);
        stqc_hz = sm->view.ch.rx_hz;
        stqc_active = true;
    }
    uint16_t max, n;
    int16_t *buf = aprs_rx_samples(&max);""")
    text = replace_once(text, "\t\tmdc1200_packet_t p;",
        """        if (stqc) {
            if (stqc_feed(&stqc_decoder, buf, n)) {
                mdc_rx_stop(sm);
                stqc_alarm_ms = now_ms ? now_ms : 1;
#if CONFIG_BEEP
                /* Local speaker only; release FM capture before the beep. */
                beep_play(BEEP_EMERGENCY, beep_level_now(sm), beep_shared_now());
#endif
                changed(sm);
                return;
            }
            continue;
        }
        mdc1200_packet_t p;""")
    path.write_text(text)

def test():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)
        (p / "stqc_rx.h").write_text(HEADER)
        (p / "test.c").write_text(TEST)
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                        str(p/"test.c"), "-lm", "-o", str(p/"test")], check=True)
        subprocess.run([str(p/"test")], check=True)

if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--test":
        test()
    elif len(sys.argv) == 2:
        integrate(Path(sys.argv[1]))
    else:
        raise SystemExit("usage: stqc_integration.py --test | TREE")
