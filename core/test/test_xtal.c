/* c5r_xtal.c against a simulated oscillator: rate wander as measured (1/f, about 100 ppm from second to second), ADC
 * noise, gaps, looks without the tone, tone generator restarted. SPDX-License-Identifier: Apache-2.0 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include "../c5r_xtal.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif
static double rnd(void) { return rand() / (RAND_MAX + 1.0); }
static double gauss(void) { return sqrt(-2 * log(rnd() + 1e-12)) * cos(2 * M_PI * rnd()); }
static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static double real_us, raw_us, flick[12], phase0;        /* true time, processor's time */
static double rate_now(double mean)
{
    double r = mean;
    int i;
    for (i = 0; i < 12; i++)
        r += flick[i];
    return r;
}
static void run(double us, double mean)     /* in 10 ms steps */
{
    while (us > 0) {
        const double s = us < 10000 ? us : 10000;
        int i;
        for (i = 0; i < 12; i++)            /* time constants 0.1 s to 200 s, 28 ppm each: about 100 ppm together */
            if (rnd() < s / (100000.0 * pow(2, i)))
                flick[i] = 28e-6 * gauss();
        real_us += s;
        raw_us += s * (1 - rate_now(mean));
        us -= s;
    }
}
static int look(double amp, double noise)
{
    uint16_t ring[C5R_XTAL_RING], ph = 0;
    const uint8_t newest = (uint8_t)(rand() % 64);
    const double f = C5R_XTAL_WORD * 26.0 / 268435456.0;     /* turns per us */
    int i;
    for (i = 0; i < 64; i++) {
        const double v = 2045 + amp * cos(2 * M_PI * (f * (real_us - i * 48.8) + phase0)) + noise * gauss();
        ring[(newest - i + 64) % 64] = (uint16_t)lrint(v);
    }
    if (!c5r_xtal_phase(ring, newest, &ph))
        return 0;
    c5r_xtal_look((uint32_t)fmod(raw_us, 4294967296.0), (uint32_t)(raw_us / 10000), ph);
    return 1;
}
static uint32_t ms(void) { return c5r_xtal_ms((uint32_t)fmod(raw_us, 4294967296.0), (uint32_t)(raw_us / 10000)); }

/* gap: an interruption of that many s about every 2 minutes, the tone restarted by it if `re`; returns the largest error */
static double hours(double h, double mean, double gap, int re, int fake, int start_rate)
{
    double worst = 0, t0, m0;
    uint32_t prev = 0;
    int i;
    c5r_xtal = (c5r_xtal_t){.rate = (int16_t)start_rate};
    real_us = raw_us = 0;
    for (i = 0; i < 12; i++) flick[i] = 28e-6 * gauss();
    if (fake == 2)          /* a busy channel delays every other look at the start */
        for (i = 0; i < 40; i++) { run(c5r_xtal_next() * 10000.0 + (i & 1) * 3e6 * rnd(), mean); look(67, 1.2); }
    for (i = 0; i < 30; i++) { run(c5r_xtal_next() * 10000.0, mean); look(67, 1.2); }
    CHECK(fabs(c5r_xtal.rate / 1048576.0 - mean) < 7e-4, "rate %.0f ppm, learned %.0f", mean * 1e6, c5r_xtal.rate / 1.048576);
    CHECK(c5r_xtal.good >= 20, "rate %.0f ppm: not settled, good %d", mean * 1e6, c5r_xtal.good);
    t0 = real_us; m0 = ms(); prev = ms();
    while (real_us - t0 < h * 3.6e9) {
        double e;
        uint32_t n;
        run(c5r_xtal_next() * 10000.0 + 10000.0 * (rand() % 3), mean);
        if (gap > 0 && rnd() < 1 / 120.0) {
            run(gap * 1e6 * (0.5 + rnd()), mean);
            if (re) { phase0 = rnd(); c5r_xtal_lost(); }
        }
        if (fake == 1 && rnd() < 0.05) CHECK(!look(0, 120) || rnd() < 0.5, "noise taken for the tone");
        else look(67, 1.2);
        n = ms();
        CHECK((int32_t)(n - prev) >= 0, "went back");
        prev = n;
        e = (double)n - m0 - (real_us - t0) / 1000;
        if (fabs(e) > worst) worst = fabs(e);
    }
    return worst;
}

int main(void)
{
    static const struct { double h, mean, gap; int re, fake, start; double most; const char *what; } T[] = {
        {3, 0.0038, 0, 0, 0, 0, 3, "3800 ppm slow, undisturbed"},
        {3, 0.0011, 0, 0, 1, 0, 3, "1100 ppm slow, 5 % of the looks without tone"},
        {3, -0.008, 0, 0, 0, 0, 3, "8000 ppm fast"},
        {3, 0.0038, 0, 0, 0, 8000, 3, "a wrong rate at the start"},
        {3, 0.0038, 0, 0, 2, 0, 3, "a busy channel at the start"},
        {3, 0.0038, 10, 1, 0, 0, 60, "every 2 minutes 10 s without, tone restarted"},
        {3, 0.0038, 60, 1, 0, 0, 250, "every 2 minutes 60 s without, tone restarted"},
    };
    unsigned i, k;
    for (i = 0; i < sizeof T / sizeof *T; i++) {
        double w = 0, e;
        for (k = 0; k < 4; k++) {
            srand(k + 1);
            e = hours(T[i].h, T[i].mean, T[i].gap, T[i].re, T[i].fake, T[i].start);
            if (e > w) w = e;
        }
        printf("%-50s at most %.1f ms off in %.0f h\n", T[i].what, w, T[i].h);
        CHECK(w <= T[i].most, "%s: %.1f ms", T[i].what, w);
    }
    {   /* an app runs for 1 to 200 minutes: nobody asks for the time, the last rate holds (200 ppm is 12 ms a minute) */
        static const int MIN[5] = {1, 30, 71, 72, 200};
        for (k = 0; k < 5; k++) {
            double e;
            hours(0.05, 0.0038, 0, 0, 0, 0);
            e = ms() - real_us / 1000;
            run(MIN[k] * 60e6, 0.0038);
            e = ms() - real_us / 1000 - e;
            printf("%d minutes unasked: %+.0f ms\n", MIN[k], e);
            CHECK(fabs(e) < 30 + 15 * MIN[k], "%d minutes unasked: %.0f ms", MIN[k], e);
        }
    }
    printf(fails ? "xtal: %d FAILED\n" : "xtal: all checks passed\n", fails);
    return fails != 0;
}
