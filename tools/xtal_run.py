"""Milliseconds of a K1 with the crystal clock against the USB frames: python tools/xtal_run.py RADIO MINUTES [LOG]

Receives only. Needs a probe build with ENABLE_C5R_XTAL: "!UCK <radio ms> <USB ms> .." every 10 s, "!XT".
The USB frames come from the PC's crystal, which the method itself does not use.
"""
import re
import sys
import time

import shift_lib as S

r = S.Radio(sys.argv[1])
end = time.monotonic() + float(sys.argv[2]) * 60
out = open(sys.argv[3] if len(sys.argv) > 3 else f"build/xtal-run-{sys.argv[1]}.txt", "a")
n = 0
while time.monotonic() < end:
    time.sleep(1)
    lines = r.drain("!")
    n += 1
    if n % 30 == 1:
        lines.append(r.cmd("!XT", ("!XT",), 3))
    if n % 600 == 2:
        lines += [r.cmd("!STK", ("!STK",), 3), r.cmd("!STAT", ("!STAT",), 3)]
    for q in lines:
        if not re.match(r"!(LRS|REG|RADIO)", q):
            print(time.strftime("%H:%M:%S"), q, file=out, flush=True)
r.close()
