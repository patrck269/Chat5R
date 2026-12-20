"""The operator's callsign: $CHAT5R_CALL, else C5R_CALL in the untracked local.env at the
repository root (also read by tools/wsl-build.sh and tools/esp32-build.sh), else N0CALL."""
import os
import pathlib

LOCAL_ENV = pathlib.Path(__file__).resolve().parents[2] / "local.env"


def callsign() -> str:
    call = os.environ.get("CHAT5R_CALL")
    if call:
        return call.upper()
    try:
        for line in LOCAL_ENV.read_text().splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "C5R_CALL" and value.strip():
                return value.strip().strip("\"'").upper()
    except OSError:
        pass
    return "N0CALL"
