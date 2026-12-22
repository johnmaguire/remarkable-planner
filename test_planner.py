#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["icalendar", "recurring-ical-events"]
# ///
"""Self-check: ./test_planner.py. It needs Chromium, but neither rmapi nor a reMarkable."""
import datetime as dt
import json
import os
import tempfile
import time
import zipfile
from pathlib import Path

import planner

os.environ["TZ"] = "America/Detroit"
time.tzset()


def day(data, iso):
    return next(d for d in data["days"] if d["iso"] == iso)


def refused(f, *args):
    try:
        f(*args)
    except SystemExit as e:
        return str(e)
    raise AssertionError("expected a refusal")


tmp = tempfile.TemporaryDirectory()
root = Path(tmp.name)
real = planner.forecasts, planner.xkcd

# A saved day keeps its weather and events after the calendar and forecast move on.
temp = [40]
planner.forecasts = lambda config, first, n: {str(first + dt.timedelta(i)): {"hi": temp[0]} for i in range(n)}
planner.xkcd = lambda: {"img": "data:,", "num": 7}
ics = root / "a.ics"
EVENT = ("BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:1\nDTSTART:20261123T{}0000Z\nDTEND:20261123T{}0000Z\n"
         "SUMMARY:{}\nEND:VEVENT\nEND:VCALENDAR\n")
ics.write_text(EVENT.format(17, 18, "Lunch"))
config, state = {"calendars": [ics.as_uri()]}, root / "state"
planner.collect(dt.datetime(2026, 11, 23, 2), state, config)
temp[0] = 50
planner.collect(dt.datetime(2026, 11, 23, 7), state, config)
temp[0] = 60
planner.collect(dt.datetime(2026, 11, 23, 13), state, config)
ics.write_text(EVENT.format(17, 18, "Changed"))
data = planner.collect(dt.datetime(2026, 11, 24, 7), state, config)
past = day(data, "2026-11-23")
assert past["events"] == [{"time": "12:00 PM", "title": "Lunch"}], past
assert past["weather"]["hi"] == 50, "the forecast stays from FREEZE on, and not before"
assert past["comic"] and not day(data, "2026-11-24")["comic"], "comic repeated"
assert day(data, "2026-12-03")["weather"] and "weather" not in day(data, "2026-12-04")
# A dead calendar stops the run, and does not print its URL.
message = refused(planner.events_between, [(root / "secret.ics").as_uri()], dt.date(2026, 1, 1), dt.date(2026, 1, 2))
assert message.startswith("calendar 1:"), message
planner.forecasts, planner.xkcd = real
print("collect ok")

# The demo prints to the expected pages; render() refuses any other count.
pdf = root / "2026.pdf"
planner.render(planner.demo(), pdf, 954)
assert planner.pages_in(pdf.read_bytes()) == 418
print("render ok")

# sync against a stand-in rmapi that keeps the "cloud" in a folder.
fake = root / "bin/rmapi"
fake.parent.mkdir()
fake.write_text(f"""#!/bin/sh
cd {root}/cloud 2>/dev/null || exit 1
echo "$*" >> {root}/calls
case "$1" in
  ls) [ "$2" = / ] && {{ [ -d Planner ] && printf '[d]\\tPlanner\\n'; exit 0; }}; [ -f Planner/2026.rmdoc ] && printf '[f]\\t2026\\n'; exit 0;;
  mkdir) mkdir Planner;;
  get) cp Planner/2026.rmdoc "$OLDPWD/2026.rmdoc";;
  put) cp "$3" {root}/uploaded.pdf;;
esac
""")
fake.chmod(0o755)
os.environ["PATH"] = f"{fake.parent}:{os.environ['PATH']}"
backups = root / "backups"


def put_in_cloud(body):
    with zipfile.ZipFile(root / "cloud/Planner/2026.rmdoc", "w") as z:
        z.writestr("id.content", json.dumps({}))
        z.writestr("id.pdf", body)


def calls():
    log = root / "calls"
    found = [line.split()[0] for line in log.read_text().splitlines()] if log.exists() else []
    log.unlink(missing_ok=True)
    return found


assert "rmapi ls failed" in refused(planner.sync, pdf, "/Planner", backups)
(root / "cloud").mkdir()
planner.sync(pdf, "/Planner", backups)
assert calls() == ["ls", "mkdir", "ls", "put"] and not backups.exists()
put_in_cloud(pdf.read_bytes())
planner.sync(pdf, "/Planner", backups)
assert calls() == ["ls", "ls", "get"], "an unchanged planner was uploaded"
put_in_cloud(pdf.read_bytes() + b"%planner something else\n")
planner.sync(pdf, "/Planner", backups)
assert calls() == ["ls", "ls", "get", "put"] and len(list(backups.iterdir())) == 1
put_in_cloud(pdf.read_bytes() + b"/Type /Page \n%planner one page more\n")
assert "419 pages" in refused(planner.sync, pdf, "/Planner", backups)
assert "put" not in calls(), "a different page count was uploaded"
print("sync ok")
