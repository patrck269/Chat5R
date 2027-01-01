/* Several stations and their clocks, hour by hour in seconds (spec 4.1): make -C core/test time_sim && ./time_sim
 * Each station is the real link layer; channel, oscillators, losses and computers are simulated. Linux. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define MAX 6
#define DAY 86400000.0
typedef struct {
    void (*init)(uint8_t, uint32_t, uint16_t);
    int (*tick)(uint32_t, uint8_t);
    int (*frame)(uint32_t, uint8_t *, int *);
    void (*done)(uint32_t);
    void (*rx)(const uint8_t *, int, int, uint32_t, uint32_t);
    const char *(*cmd)(uint32_t, const char *);
    uint32_t (*get)(uint32_t, int);
    void (*allow)(uint8_t);
    void (*crystal)(uint32_t, uint8_t);
    void (*retune)(void);
    void (*low)(uint8_t);
    /* the world's view */
    double ppm, wander, boot;       /* oscillator; slow change of it over an hour; local ms at 0 */
    uint8_t ssid, on, ch;
    double tx_end, ref;
    uint8_t f[300];
    int n, speed, is_time;
    double host_off, host_next;     /* the computer's error against true time; next time it speaks; < 0: none */
    uint8_t host_met;
    int sent, sent_time;
    double air;
} st_t;
static st_t S[MAX];
static int N, link_ok[MAX][MAX], failures;      /* link_ok: 1 hears everything, 2 all but TIMEs, which go out at low power */
static double now, loss;
static double crystal;               /* clocks from crystals, up to so many ppm off; 0: processors' oscillators (CRYSTAL=ppm) */
static int mixed;                    /* only every other station has one (MIXED=1) */
static int watch;                   /* look at the first so many stations only; 0: all */

static double frand(void) { return rand() / (RAND_MAX + 1.0); }
static double gauss(void) { return sqrt(-2 * log(1 - frand())) * cos(6.283185 * frand()); }
static uint32_t local(const st_t *s, double t)
{
    const double d = s->boot + t * (1 + s->ppm * 1e-6) + s->wander * 1e-6 * 3600e3 / 6.283 * (1 - cos(6.283 * t / 3600e3));
    return (uint32_t)(uint64_t)fmod(d, 4294967296.0);
}
static double tod_true(double t) { return fmod(36000000.0 + t, DAY); }      /* it is ten when a scenario begins */
static double wrap(double d, double m) { d = fmod(d, m); return d > m / 2 ? d - m : d < -m / 2 ? d + m : d; }

static void load(st_t *s, int i)
{
    char cmd[200], so[64];
    void *h;
    snprintf(so, sizeof so, "/tmp/c5r_station_%d_%d.so", (int)getpid(), i);
    snprintf(cmd, sizeof cmd, "cp ./time_station.so %s", so);
    if (system(cmd) || !(h = dlopen(so, RTLD_NOW | RTLD_LOCAL))) {
        fprintf(stderr, "%s\n", dlerror());
        exit(2);
    }
    remove(so);
#define GET(x) *(void **)&s->x = dlsym(h, "st_" #x)
    GET(init); GET(tick); GET(frame); GET(done); GET(rx); GET(cmd); GET(get); GET(allow); GET(crystal); GET(retune); GET(low);
}

static void begin(int n, const double *ppm, double lost)
{
    int i, j;
    N = n;
    now = 0;
    loss = lost;
    for (i = 0; i < n; i++) {
        st_t *s = &S[i];
        s->ppm = ppm[i];
        s->wander = 30 * (frand() - .5);
        if (crystal > 0 && !(mixed && i % 2)) {
            s->ppm = (ppm[i] > 0 ? 1 : -1) * crystal * (1 - .3 * frand());
            s->wander = 0;
        }
        s->boot = floor(frand() * 20000);
        s->ssid = (uint8_t)(i + 1);
        s->on = 1;
        s->ch = 0;
        s->tx_end = -1;
        s->host_next = -1;
        s->host_off = 0;
        s->host_met = 0;
        s->sent = s->sent_time = 0;
        s->air = 0;
        s->init(s->ssid, local(s, 0), (uint16_t)rand());
        s->crystal(local(s, 0), crystal > 0 && !(mixed && i % 2));
        s->allow(1);
        s->low(0);
        for (j = 0; j < n; j++)
            link_ok[i][j] = i != j;
    }
}

/* the computer of station s: sets the time when it has just been connected, measures and corrects at once, after 30 and
 * 60 s, 2 and 3 minutes, then every 5 minutes
 * (round trips of 11 to 92 ms, the shortest of 8 counts) */
static void computer(st_t *s)
{
    char line[40];
    if (!s->host_met) {
        snprintf(line, sizeof line, "!CLOCK TOD %u", (unsigned)fmod(tod_true(now - 5 - 40 * frand()) + s->host_off + DAY, DAY));
        s->cmd(local(s, now), line);
        s->host_met = 1;
    }
    {
        double best = 1e9, e = 0;
        int k;
        for (k = 0; k < 8; k++) {
            const double there = 5 + 40 * frand() * frand(), back = 5 + 40 * frand() * frand();
            if (there + back < best) {
                best = there + back;
                e = tod_true(now) + s->host_off + (back - there) / 2 - (double)s->get(local(s, now), 1);
            }
        }
        e = wrap(e, DAY);
        snprintf(line, sizeof line, "!CLOCK BY %d", (int)lround(e));
        s->cmd(local(s, now), line);
    }
    s->host_next = now + (s->host_met < 3 ? 30e3 : s->host_met < 5 ? 60e3 : 300e3);
    s->host_met += s->host_met < 9;
}

static void step(void)
{
    int i, j;
    for (i = 0; i < N; i++) {
        st_t *s = &S[i];
        if (s->tx_end >= 0 && now >= s->tx_end) {
            s->tx_end = -1;
            s->done(local(s, now));
            for (j = 0; j < N; j++) {
                st_t *r = &S[j];
                if (j == i || !r->on || r->ch != s->ch || !link_ok[i][j] || (link_ok[i][j] == 2 && s->is_time) || r->tx_end >= 0 || frand() < loss)
                    continue;
                if (getenv("TRACE"))
                    printf("%9.1f s: %d -> %d, %d bytes, clocks %u %u, age %u %u\n", now / 1e3, i + 1, j + 1, s->n, s->get(local(s, now), 0), r->get(local(r, now), 0),
                           s->get(local(s, now), 2), r->get(local(r, now), 2));
                r->rx(s->f, s->n, s->speed, local(r, s->ref + 2.5 * gauss()), local(r, now));
            }
        }
    }
    for (i = 0; i < N; i++) {
        st_t *s = &S[i];
        uint8_t b = 0;
        if (!s->on || s->tx_end >= 0)
            continue;
        for (j = 0; j < N; j++)
            b |= (uint8_t)(S[j].on && S[j].ch == s->ch && link_ok[j][i] && S[j].tx_end >= 0);
        if (s->host_next >= 0 && now >= s->host_next)
            computer(s);
        if (s->tick(local(s, now), b)) {
            s->ref = now + 48;
            s->n = s->frame(local(s, s->ref), s->f, &s->speed);
            s->tx_end = now + 18 + (88 + 16 * s->n + 44) / 2.4;
            s->is_time = s->get(local(s, now), 5) != 0;
            s->sent_time += s->is_time;
            s->sent++;
            s->air += s->tx_end - now;
        }
    }
    now += 10;
}

/* run to `until` (minutes); largest differences between stations that are on, from `from` minutes on, seen every second */
typedef struct { double shared, tod, err; } worst_t;
static worst_t run(double until, double from)
{
    worst_t w = {0, 0, 0};
    while (now < until * 60e3) {
        step();
        if (now >= from * 60e3 && fmod(now, 1000) < 5) {
            double lo = 1e18, hi = -1e18, tl = 1e18, th = -1e18, t0 = -1;
            uint32_t c0 = 0;
            int i, first = 1;
            for (i = 0; i < (watch ? watch : N); i++) {
                const st_t *s = &S[i];
                double c, t;
                if (!s->on)
                    continue;
                if (first)
                    c0 = s->get(local(s, now), 0);
                c = (int32_t)(s->get(local(s, now), 0) - c0);
                t = s->get(local(s, now), 1);
                if (t < DAY) {
                    if (t0 < 0)
                        t0 = t;
                    t = wrap(t - t0, DAY);
                    if (t < tl) tl = t;
                    if (t > th) th = t;
                    if (fabs(wrap(t0 + t - tod_true(now), DAY)) > w.err)
                        w.err = fabs(wrap(t0 + t - tod_true(now), DAY));
                }
                first = 0;
                if (c < lo) lo = c;
                if (c > hi) hi = c;
            }
            if (hi - lo > w.shared) w.shared = hi - lo;
            if (th - tl > w.tod && tl < 1e17) w.tod = th - tl;
        }
    }
    return w;
}
static int sent(void) { int i, k = 0; for (i = 0; i < N; i++) k += S[i].sent; return k; }
static double air(void) { int i; double k = 0; for (i = 0; i < N; i++) k += S[i].air; return k; }
static void expect(int ok, const char *what)
{
    if (!ok) {
        failures++;
        printf("    *** FAILED: %s\n", what);
    }
}
/* A computer connects `off` ms beside everybody's time of day, at the last of n stations, which may (`may`) or may not send a
 * TIME nobody asked for; a CQ every `chat` minutes by turns (0: none). Seconds until all are within 100 ms of the computer for
 * the first time, -1: not within an hour; *own: transmissions of its station in the hour; *out: % of the time after that in
 * which somebody is further off, *far: by how much at most, ms. */
static double settle(int n, const double *ppm, double lost, int may, double off, int chat, int *own, double *out, double *far)
{
    double good = -1, t0;
    int bad = 0;
    int i, k, first;
    begin(n, ppm, lost);
    for (i = 0; i < n; i++) S[i].cmd(local(&S[i], 0), "!CLOCK TOD 36000000");
    run(1, 1); S[0].cmd(local(&S[0], now), "!CQ hello"); run(6, 6); S[0].cmd(local(&S[0], now), "!CQ hello");
    run(10 + 3 * frand(), 1e9);
    S[n - 1].allow((uint8_t)may);
    S[n - 1].host_off = off; S[n - 1].host_next = now;
    first = S[n - 1].sent;
    t0 = now;
    for (k = 1; k <= 3600; k++) {
        double e = 0;
        if (chat && k % (60 * chat) == 0) {
            i = k / (60 * chat) % n;
            S[i].cmd(local(&S[i], now), "!CQ hi");
        }
        run((t0 + k * 1e3) / 60e3, 1e9);
        for (i = 0; i < n; i++) e = fmax(e, fabs(wrap(S[i].get(local(&S[i], now), 1) - tod_true(now) - off, DAY)));
        if (good < 0 && e < 100) good = k, *far = 0;
        else if (good >= 0) bad += e >= 100, *far = fmax(*far, e);
    }
    *own = S[n - 1].sent - first;
    *out = good < 0 ? 100 : 100. * bad / (3601 - good);
    return good;
}
/* Station 0 with a computer 30 s behind, 1 near it, 2 and 3 far: they hear what station 0 says; `mode` 2: but not its TIMEs,
 * 1: those too, 0: there is no computer. 1 and the far ones hear each other only if `meet`. Results from 20 minutes after it on, two hours long. */
typedef struct { double near_off, far_apart, far_tod, times[4], jumps; } far_t;
static far_t far_run(int mode, int meet, int chat)
{
    far_t r = {0, 0, 0, {0, 0, 0, 0}, 0};
    double ppm[4], last = 0;
    int i, k, before[4] = {0, 0, 0, 0};
    for (i = 0; i < 4; i++) ppm[i] = 8000 * (frand() - .5);
    begin(4, ppm, 0);
    for (i = 2; i < 4; i++) { link_ok[1][i] = link_ok[i][1] = meet; link_ok[0][i] = mode == 2 ? 2 : 1; }
    S[0].low(mode == 2);
    for (i = 0; i < 4; i++) S[i].cmd(local(&S[i], 0), "!CLOCK TOD 36000000");
    run(1, 1); S[0].cmd(local(&S[0], now), "!CQ hello"); run(2, 2); S[2].cmd(local(&S[2], now), "!CQ hello"); run(3, 3); S[1].cmd(local(&S[1], now), "!CQ hello");
    run(6, 6); S[0].cmd(local(&S[0], now), "!CQ hello"); run(20, 20);
    if (mode) { S[0].host_off = -30000; S[0].host_next = now; }
    for (k = 1; k <= 140 * 60; k++) {
        double d;
        if (chat && k % 120 == 0) { i = k / 120 % 4; S[i].cmd(local(&S[i], now), "!CQ hi"); }
        run(20 + k / 60., 1e9);
        d = fmod(S[0].get(local(&S[0], now), 0) - now + 8589934592.0, 4294967296.0);
        if (k > 1200 && fabs(d - last) > 1000) r.jumps++;
        last = d;
        if (k == 1200) for (i = 0; i < 4; i++) before[i] = S[i].sent_time;
        if (k < 1200) continue;
        for (i = 0; i < 2 && mode; i++) r.near_off = fmax(r.near_off, fabs(wrap(S[i].get(local(&S[i], now), 1) - tod_true(now) + 30000, DAY)));
        r.far_apart = fmax(r.far_apart, fabs((double)(int32_t)(S[2].get(local(&S[2], now), 0) - S[3].get(local(&S[3], now), 0))));
        r.far_tod = fmax(r.far_tod, fabs(wrap((double)S[2].get(local(&S[2], now), 1) - S[3].get(local(&S[3], now), 1), DAY)));
    }
    for (i = 0; i < 4; i++) r.times[i] = (S[i].sent_time - before[i]) / 2.;
    return r;
}
static int up(const void *a, const void *b) { const double x = *(const double *)a, y = *(const double *)b; return (x > y) - (x < y); }

static void greet(void) { S[0].cmd(local(&S[0], now), "!CQ hello"); }

static const double P2[] = {-1500, 2300}, P4[] = {-3900, 1200, 300, 3500}, P6[] = {500, -4100, 2200, 3900, -900, 1500};

static void scenarios(void)
{
    int i, k, n;
    worst_t w;
    printf("nobody's computer, no chat: 3 hours after one CQ\n");
    for (k = 0; k < 3; k++) {
        static const int L[] = {0, 20, 50};
        for (n = 2; n <= 6; n += 2) {
            begin(n, n == 2 ? P2 : n == 4 ? P4 : P6, L[k] / 100.0);
            run(1, 1); greet(); run(6, 6); greet();     /* the clocks' rates are learned from the second time on */
            i = sent();
            w = run(180, 20);
            printf("  %d stations, %2d %% lost: clocks apart at most %4.0f ms, %5.1f transmissions an hour, %4.1f s on air an hour\n", n, L[k], w.shared,
                   (sent() - i) / 2.9, air() / 1e3 / 3);
            expect(k || w.shared < 100, "100 ms");
        }
    }

    printf("one of four leaves after an hour, comes back after two; chat in between\n");
    begin(4, P4, 0);
    run(1, 1); greet(); run(60, 60);
    S[3].on = 0;
    w = run(120, 61);
    printf("  three left: %.0f ms\n", w.shared);
    expect(w.shared < 100, "three left");
    S[3].on = 1;
    w = run(180, 126);
    printf("  back: %.0f ms\n", w.shared);
    expect(w.shared < 100, "back");
    i = sent();
    for (k = 0; k < 60; k++) {                          /* a CQ every minute by turns */
        S[k & 3].cmd(local(&S[k & 3], now), "!CQ hi");
        run(181 + k, 1e9);
    }
    printf("  an hour of chat, 60 messages: %d transmissions\n", sent() - i);
    expect(sent() - i <= 75, "chat replaces the TIME");

    printf("nobody else on the channel\n");
    begin(2, P2, 0);
    run(1, 1); greet(); run(10, 10);
    S[1].ch = 1; S[1].retune();
    i = S[1].sent;
    run(70, 70);
    printf("  the one that has changed channel sent %d in an hour; the other one %d, the last half hour %d\n", S[1].sent - i, S[0].sent, 0);
    expect(S[1].sent == i, "no TIME for nobody");
    i = S[0].sent; run(100, 100);
    expect(S[0].sent == i, "stops after 30 minutes alone");

    printf("the millisecond counters wrap\n");
    begin(2, P2, 0);
    for (i = 0; i < 2; i++) { S[i].boot = 4294967296.0 - 1800e3 - 60e3 * i; S[i].init(S[i].ssid, local(&S[i], 0), (uint16_t)rand()); }
    run(1, 1); greet(); run(6, 6); greet();
    w = run(90, 20);
    printf("  %.0f ms\n", w.shared);
    expect(w.shared < 100, "wrap");

    printf("a computer at one station: time of day right everywhere\n");
    for (k = 0; k < 3; k++) {
        static const int L[] = {0, 30, 60};
        for (n = 2; n <= 6; n += 2) {
            begin(n, n == 2 ? P2 : n == 4 ? P4 : P6, L[k] / 100.0);
            run(1, 1); greet(); run(10, 10);
            S[n - 1].host_next = now;                   /* the highest SSID: nothing to do with rank here */
            w = run(130, 14 + 6 * k);
            printf("  %d stations, %2d %% lost: shared %4.0f ms, time of day %4.0f ms apart, %4.0f ms from true\n", n, L[k], w.shared, w.tod, w.err);
            expect(k || (w.tod < 100 && w.err < 100 && w.shared < 100), "100 ms");
        }
    }

    printf("the computer's time is behind everybody's (30 s), its station the slowest: one TIME\n");
    begin(4, P4, 0);
    for (i = 0; i < 4; i++) S[i].cmd(local(&S[i], 0), "!CLOCK TOD 36000000");
    run(1, 1); greet(); run(20, 20);
    S[0].host_off = -30000; S[0].host_next = now;
    k = sent();
    run(20.2, 20.2);
    w = run(22, 20.2);
    printf("  from 12 s on, while the oscillator of its station is being learned: %.0f ms apart, %.0f ms from the computer's\n", w.tod, fabs(w.err - 30000));
    expect(w.tod < 300 && fabs(w.err - 30000) < 300, "follow at once");
    w = run(140, 22);
    printf("  from 2 minutes on, two hours: %.0f ms apart, %.0f ms from the computer's\n", w.tod, fabs(w.err - 30000));
    expect(w.tod < 100 && fabs(w.err - 30000) < 100, "and stay");

    printf("source comes, goes and returns; old settings die\n");
    begin(4, P4, 0);
    run(1, 1); greet(); run(5, 5);
    S[2].host_next = now; run(40, 40);
    S[2].host_next = -1;
    for (i = 0, k = 0; i < 4; i++) k += S[i].get(local(&S[i], now), 2) < 7;
    run(52, 52);
    for (i = 0, n = 0; i < 4; i++) n += S[i].get(local(&S[i], now), 2) < 7;
    printf("  followers while it is there %d, 12 minutes after its last word %d\n", k, n);
    expect(k == 4 && n == 0, "expires");
    w = run(90, 52);
    printf("  40 minutes without: shared %.0f ms, time of day %.0f ms apart\n", w.shared, w.tod);
    expect(w.shared < 100 && w.tod < 100, "without a source as before");
    S[2].host_next = now; S[2].host_met = 0;
    w = run(150, 91);
    printf("  back: %.0f ms apart, %.0f from true\n", w.tod, w.err);
    expect(w.tod < 100 && w.err < 100, "returns");

    printf("two computers, 3 s apart\n");
    begin(5, P6, 0);
    run(1, 1); greet(); run(5, 5);
    S[3].host_off = 3000; S[3].host_next = now;
    run(15, 15);
    S[1].host_next = now;                               /* the lower SSID comes later */
    w = run(75, 16);
    printf("  both: %.0f ms apart, %.0f from the one with the lower SSID\n", w.tod, w.err);
    expect(w.tod < 100 && w.err < 100, "the lower one wins and stays");
    S[1].on = 0;
    w = run(100, 88);
    for (i = 0, k = 1; i < 5; i++) if (S[i].on) k &= S[i].get(local(&S[i], now), 3) == 4;
    printf("  it leaves: %.0f ms apart, %.0f from the other computer's\n", w.tod, fabs(w.err - 3000));
    expect(k && w.tod < 100 && fabs(w.err - 3000) < 100, "the other one takes over");

    printf("a chain 1 - 2 - 3 - 4 - 5, each hears only its neighbours\n");
    for (k = 0; k < 2; k++) {
        int j;
        begin(5, P6, k ? .2 : 0);
        for (i = 0; i < 5; i++) for (j = 0; j < 5; j++) link_ok[i][j] = abs(i - j) == 1;
        run(1, 1);
        for (i = 0; i < 5; i++) { S[i].cmd(local(&S[i], now), "!CQ here"); run(1 + .1 * (i + 1), 99); }
        w = run(60, 30);
        printf("  %2d %% lost: no computer, after half an hour: %.0f ms\n", k * 20, w.shared);
        expect(k || w.shared < 100, "chain");
        S[0].host_next = now;
        i = sent();
        watch = 3;
        w = run(180, 75);
        printf("    computer at one end, as far as two stations away: %.0f ms apart, %.0f from true\n", w.tod, w.err);
        expect(k || (w.tod < 100 && w.err < 100), "two away");
        watch = 0;
        w = run(300, 181);
        for (i = 0, n = 0; i < 5; i++) n += S[i].get(local(&S[i], now), 2) < 7;
        printf("    all five: %.0f ms apart, %.0f from true; %d follow at the end\n", w.tod, w.err, n);
    }
    if (crystal > 0) {
        printf("a crystal fails after an hour: its station goes on with the last rate, 300 ppm wrong\n");
        begin(4, P4, 0);
        run(1, 1); greet(); run(6, 6); greet(); run(60, 60);
        for (i = 0; i < 4; i += 2) { S[i].boot -= now * (i ? -300e-6 : 300e-6); S[i].ppm += i ? -300 : 300; if (!i) break; }
        w = run(180, 61);
        printf("  two hours after: %.0f ms apart\n", w.shared);
        expect(w.shared < 100, "failed crystal");
    }
}

int main(int argc, char **argv)
{
    int i, k, n;
    worst_t w;
    srand(5);
    if (getenv("CRYSTAL"))
        crystal = atof(getenv("CRYSTAL"));
    mixed = getenv("MIXED") != NULL;
    for (i = 0; i < MAX; i++)
        load(&S[i], i);

    if (argc > 2 && strcmp(argv[1], "far")) {                                     /* time_sim <stations> <% lost> [1: chain]: every 10 s, each one's time of day against the true one */
        n = atoi(argv[1]);
        begin(n, n == 2 ? P2 : n == 4 ? P4 : P6, atoi(argv[2]) / 100.0);
        if (argc > 3) { int j; for (i = 0; i < n; i++) for (j = 0; j < n; j++) link_ok[i][j] = abs(i - j) == 1; }
        run(1, 1); greet(); run(10, 10);
        k = argc > 3 ? 0 : n - 1;
        if (!getenv("NOPC"))
            S[k].host_next = now;
        for (k = 0; k < 360; k++) {
            run(10 + k / 6.0, 1e9);
            printf("%5.0f s ", now / 1e3);
            for (i = 0; i < n; i++) printf(" %7.0f/%d%u", S[i].get(local(&S[i], now), 1) < DAY ? wrap(S[i].get(local(&S[i], now), 1) - tod_true(now), DAY) : 99999., (int)S[i].get(local(&S[i], now), 2), S[i].get(local(&S[i], now), 4));
            if (getenv("NOPC"))
                for (i = 0; i < n; i++) printf(" %7d", (int)(S[i].get(local(&S[i], now), 0) - S[0].get(local(&S[0], now), 0)));
            printf("\n");
        }
        return 0;
    }
    if (argc == 3 && !strcmp(argv[1], "far")) {          /* time_sim far <runs> */
        static const char *const M[] = {"no computer", "TIMEs at full power", "TIMEs at low power"};
        const int runs = atoi(argv[2]);
        int meet, chat, mode;
        for (meet = 0; meet < 2; meet++) for (chat = 0; chat < 2; chat++) for (mode = 0; mode < 3; mode++) {
            double a[500], b[500], c[500], t[4] = {0, 0, 0, 0}, j = 0;
            for (k = 0; k < runs && k < 500; k++) {
                const far_t r = far_run(mode, meet, chat);
                a[k] = r.near_off; b[k] = r.far_apart; c[k] = r.far_tod; j += r.jumps;
                for (i = 0; i < 4; i++) t[i] += r.times[i];
            }
            qsort(a, (size_t)runs, sizeof *a, up); qsort(b, (size_t)runs, sizeof *b, up); qsort(c, (size_t)runs, sizeof *c, up);
            printf("%s, %s, %-19s: near two from the computer %5.0f ms (half) %5.0f (90 %%) | far two apart %4.0f, %5.0f, time of day %4.0f, %5.0f | TIMEs an hour: source %4.1f near %4.1f far %4.1f %4.1f | shared clock of the source jumps %4.1f an hour\n",
                   meet ? "near hears far " : "near, far apart", chat ? "CQ every 2 min" : "no chat       ", M[mode], a[runs / 2], a[runs * 9 / 10], b[runs / 2], b[runs * 9 / 10], c[runs / 2], c[runs * 9 / 10],
                   t[0] / runs, t[1] / runs, t[2] / runs, t[3] / runs, j / runs / 2);
            fflush(stdout);
        }
        return 0;
    }
    if (argc == 2) {                                    /* time_sim <runs>: how soon the others have the computer's time */
        static const double OFF[] = {-30000, 30000};
        const int runs = atoi(argv[1]);
        int may, chat, o, l, own;
        for (l = 0; l < 2; l++) for (chat = 0; chat < 2; chat++) for (o = 0; o < 2; o++) for (may = 1; may >= 0; may--) for (n = 2; n <= 6; n += 2) {
            double t[1000], f[1000], sum = 0, outs = 0, out, far = 0;
            int never = 0, m = 0;
            for (k = 0; k < runs && k < 1000; k++) {
                const double x = settle(n, n == 2 ? P2 : n == 4 ? P4 : P6, l * .3, may, OFF[o], chat * 2, &own, &out, &far);
                sum += own;
                outs += out;
                if (x < 0) never++; else { f[m] = far; t[m++] = x; }
            }
            qsort(t, (size_t)m, sizeof *t, up);
            qsort(f, (size_t)m, sizeof *f, up);
            printf("%2d %% lost, %s, 30 s %s, %s, %d stations: within 100 ms after %4.0f s (half), %4.0f (90 %%), %4.0f (all), never %d;"
                   " later outside %4.1f %% of the time, at most %4.0f ms (half), %4.0f (90 %%); sends %.0f an hour\n", l * 30,
                   chat ? "CQ every 2 min" : "no chat", o ? "ahead" : "behind", may ? "may send" : "only answers", n, t[m / 2], t[m * 9 / 10],
                   t[m - 1], never, outs / runs, f[m / 2], f[m * 9 / 10], sum / runs);
            fflush(stdout);
        }
        return 0;
    }
    if (getenv("BREAK")) {                              /* BREAK=ms: every 20 minutes one station has been busy and is up to so far off; TELL=1: it then says its time */
        const double most = atof(getenv("BREAK"));
        for (n = 2; n <= 6; n += 2) for (k = 0; k < 2; k++) {
            double out = 0, far = 0, secs = 0;
            int q;
            for (q = 0; q < 10; q++) {
                begin(n, n == 2 ? P2 : n == 4 ? P4 : P6, k * .3);
                run(1, 1); greet(); run(6, 6); greet();
                for (i = 0; i < 3 * 3600; i++) {
                    if (i % 1200 == 600) {
                        st_t *s = &S[rand() % n];
                        s->boot += most * (2 * frand() - 1);
                        if (getenv("TELL")) s->cmd(local(s, now), "!CLOCK SYNC");
                    }
                    w = run(now / 60e3 + 1 / 60., 0);
                    far = fmax(far, w.shared); out += w.shared > 100; secs++;
                }
            }
            printf("  %d stations, %2d %% lost, breaks: more than 100 ms apart %5.2f %% of the time, at most %4.0f ms; %4.1f transmissions an hour\n", n, k * 30, 100 * out / secs, far, sent() / 3.1);
        }
        return 0;
    }
    if (getenv("CRYSTAL")) {
        scenarios();
    } else for (k = 0; k < 3; k++) {
        static const char *const WHAT[3] = {"PROCESSORS' OSCILLATORS", "CRYSTALS, 5 ppm", "EVERY OTHER STATION WITH A CRYSTAL"};
        printf("\n%s\n", WHAT[k]);
        crystal = k ? 5 : 0;
        mixed = k == 2;
        scenarios();
    }
    printf(failures ? "%d FAILED\n" : "all as expected\n", failures);
    return failures != 0;
}
