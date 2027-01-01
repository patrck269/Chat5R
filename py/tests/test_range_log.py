"""--range-log with events as the links deliver them; no radio, port or soundcard."""
import argparse
import csv
import datetime

import pytest

from chat5r import cli, links, range_log


def msg(text, to="CQ"):
    return {"type": "msg", "from": "N0CALL-1", "to": to, "id": 7, "text": text}


def rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


@pytest.fixture
def connect(monkeypatch, tmp_path):
    """Starts the program's link with --range-log; returns its event input, the events shown, the file."""
    path = tmp_path / "range.csv"
    def link(port, baud, on_event, call):
        on_event.keep_time = lambda: None
        return on_event

    monkeypatch.setattr(links, "SerialLink", link)

    def start():
        ap = argparse.ArgumentParser()
        cli.add_link_args(ap)
        shown = []
        a = ap.parse_args(["--link", "serial:NONE", "--range-log", str(path)])
        return cli.make_link(a, shown.append), shown, path

    return start


def test_position_and_nofix(connect):
    event, shown, path = connect()
    events = [msg("RANGE 12 12.34567,-98.76543 8m"), msg("RANGE 13 NOFIX", "N0CALL-0")]
    for e in events:
        event(e)
        # on disk after every message, while the program still has the file open
        assert rows(path)[-1][3] == e["text"].split()[1]
    header, first, second = rows(path)
    assert header == ["time", "from", "to", "n", "lat", "lon", "accuracy_m"]
    assert first[1:] == ["N0CALL-1", "CQ", "12", "12.34567", "-98.76543", "8"]
    assert second[1:] == ["N0CALL-1", "N0CALL-0", "13", "", "", ""]
    assert datetime.datetime.fromisoformat(first[0]).utcoffset() is not None
    assert shown == events


@pytest.mark.parametrize("text", [
    "RANGE", "RANGE 1", "RANGE x NOFIX", "RANGE 1 NOFIX ", "range 1 NOFIX", "a RANGE 1 NOFIX",
    "RANGE 1 12.34567,-98.76543", "RANGE 1 12,34567,-98,76543 8m", "RANGE 1 12.3456,-98.76543 8m",
    "RANGE 1 12.34567,-98.76543 8.5m", "RANGE 1 91.00000,0.00000 8m", "RANGE 1 0.00000,180.00001 8m",
    "RANGE \u0661 NOFIX", "RANGE 1 NOFIX\n", "hello",
])
def test_other_text_is_only_shown(connect, text):
    event, shown, path = connect()
    event(msg(text))
    assert len(rows(path)) == 1
    assert shown == [msg(text)]


def test_only_received_messages_count(connect):
    event, shown, path = connect()
    event({"type": "queued", "id": 7, "to": "CQ", "text": "RANGE 1 NOFIX"})
    event({"type": "ack", "id": 7})
    assert len(rows(path)) == 1
    assert len(shown) == 2


def test_second_run_appends_without_a_second_header(connect):
    connect()[0](msg("RANGE 1 NOFIX"))
    connect()[0](msg("RANGE 2 NOFIX"))
    path = connect()[2]
    assert [r[3] for r in rows(path)] == ["n", "1", "2"]


def test_write_error_does_not_stop_reception(connect, monkeypatch):
    event, shown, _ = connect()

    def full(row):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(event, "_write", full)
    event(msg("RANGE 1 NOFIX"))
    assert [e["type"] for e in shown] == ["log", "msg"]
    assert "No space left" in shown[0]["text"]
