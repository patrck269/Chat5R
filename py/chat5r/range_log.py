"""Range test messages (sent by the Android app) into a CSV file.

Text: RANGE <n> <lat>,<lon> <accuracy>m   or   RANGE <n> NOFIX
"""
import csv
import datetime
import re

HEADER = ("time", "from", "to", "n", "lat", "lon", "accuracy_m")
_TEXT = re.compile(r"RANGE ([0-9]+) (?:(-?[0-9]{1,2}\.[0-9]{5}),(-?[0-9]{1,3}\.[0-9]{5}) ([0-9]+)m|NOFIX)")


def parse(text):
    """(n, lat, lon, accuracy_m) as written, the last three "" without a position; None for other text."""
    m = _TEXT.fullmatch(text)
    if not m:
        return None
    n, lat, lon, accuracy = m.groups(default="")
    if lat and (abs(float(lat)) > 90 or abs(float(lon)) > 180):
        return None
    return n, lat, lon, accuracy


class RangeLog:
    """Link event handler that appends range messages to the file at path and passes every event on."""

    def __init__(self, path, on_event):
        self.path = path
        self.on_event = on_event
        self.file = open(path, "a", newline="", encoding="utf-8")
        if self.file.tell() == 0:
            self._write(HEADER)

    def _write(self, row):
        csv.writer(self.file).writerow(row)
        self.file.flush()

    def __call__(self, e):
        fields = parse(e["text"]) if e["type"] == "msg" else None
        if fields:
            now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
            try:
                self._write((now, e["from"], e["to"], *fields))
            except OSError as err:  # e.g. disk full: this is the receiver's thread, it must go on
                self.on_event({"type": "log", "text": f"range log {self.path}: {err}"})
        self.on_event(e)
