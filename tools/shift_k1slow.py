"""Slow carrier FSK received by a K1 as linear baseband: AF output 4 (REG_47) with the AFC off
(REG_73<4>) puts carrier minus tuned frequency on PA4 as a tone, sampled by the MCU's ADC
(!CSCAP). Radio 7 sends +1000 Hz off radio 6's frequency; the decoding runs on the PC on exactly
what the MCU sampled.

  python tools/shift_k1slow.py DRIVES LNA/GAIN COUNT [M:BAUD:SPACING] [REG_43]
DRIVES: comma list of REG_36:PA[:rr=vvvv], the last written after key-up (33=902C, 33=9044:
transmit/receive switches set wrong on purpose = weaker).
"""
import sys
import threading
import time

import numpy as np

import shift_k1rx as K
import shift_lib as S
import shift_modem as M

OFS = 1000
US = 50           # ADC interval; the pin has no anti-alias filter
OVR = "47=6442 2B=0700 73=4691"


def decode(x, md, msg, ofs=OFS, us=US):
    fs = 1e6 / us
    y = S.channel((x - x.mean()).astype(np.complex64), fs=fs, ofs=ofs, decim=4)
    d = M.decode(y, fs / 4, md, ppm=(-2000, 4000), fspan=400)
    es, n0 = M.snr(d["e"], M.encode(msg, md))
    return bool(d["ok"] and np.array_equal(d["bits"], msg)), 10 * np.log10(es / n0 / d["T"]), \
        float(np.mean(d["e"].argmax(1) != M.encode(msg, md))), d


def main():
    drives, cnt = sys.argv[1].split(","), int(sys.argv[3])
    lna, _, g = sys.argv[2].partition("/")
    m, baud, sp = (int(v) for v in (sys.argv[4] if len(sys.argv) > 4 else "4:50:50").split(":"))
    r43 = sys.argv[5] if len(sys.argv) > 5 else "3028"
    K.GAIN = int(g, 16) if g else None
    md = M.Mode(m, round(1e6 / baud), float(sp))
    msg = M.message(md)
    tx, rx = S.Radio("7"), S.Radio("6")
    t_id = time.monotonic()
    try:
        rx.cs(f"!CSLNA {lna}")
        base, step = tx.load_fsk(M.encode(msg, md), m, sp, OFS // 10)
        for i in range(cnt):
            for dr in drives:
                v, pa, txo = (dr + "::").split(":")[:3]
                tx.power(int(v, 16), int(pa))
                h = threading.Thread(target=tx.tx, args=(6, md.sym_us, base, step, 1, txo))
                ov = OVR + f" 43={r43}" + (f" 7E=B03E 13={g}" if g else "")
                threading.Timer(0.35, h.start).start()
                x = rx.capture(US, int((md.seconds + 1.0) * 1e6 / US), "A", ov)[:, 0].astype(np.float32) / 4
                h.join()
                np.save(S.OUT / f"k1slow_{m}_{baud}_{dr.replace(':', '_').replace('=', '')}_{sys.argv[2].replace('/', '_')}_{i}.npy", x)
                ok, cn, ser, d = decode(x, md, msg)
                print(f"{dr} LNA {sys.argv[2]} {m}-FSK {baud} Bd: decoded {ok}  C/N0 {cn:5.1f} dB-Hz  raw symbol errors {ser:.3f}  "
                      f"audio rms {x[2000:].std():.1f}  offset {d['f0'] + OFS:.0f} Hz  lost {rx.lost}", flush=True)
                time.sleep(max(0.5, md.seconds))
                if time.monotonic() - t_id > 400:
                    tx.power()
                    S.ident(tx)
                    t_id = time.monotonic()
    finally:
        tx.power()
        S.ident(tx)
        rx.cs("!CSLNA 3")
        K.reg(rx, 0x7E, 0x303E)
        K.reg(rx, 0x13, 0x03DF)
        rx.cmd(f"!RADIO {S.FREQ} W 1 3", ("!RADIO", "!ERR"))
        tx.close()
        rx.close()


if __name__ == "__main__":
    main()
