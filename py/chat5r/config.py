"""Settings kept out of the repository, in the untracked local.env at its root (also read by
tools/wsl-build.sh and tools/esp32-build.sh). The operator's callsign: $CHAT5R_CALL, else
C5R_CALL in local.env, else N0CALL."""
import os
import pathlib

LOCAL_ENV = pathlib.Path(__file__).resolve().parents[2] / "local.env"


def _local(key):
    try:
        for line in LOCAL_ENV.read_text().splitlines():
            k, _, value = line.partition("=")
            if k.strip() == key and value.strip():
                return value.strip().strip("\"'")
    except OSError:
        pass
    return None


def setting(key):
    """Environment variable `key`, else that key in local.env, else None."""
    return os.environ.get(key) or _local(key)


def callsign() -> str:
    return (os.environ.get("CHAT5R_CALL") or _local("C5R_CALL") or "N0CALL").upper()
