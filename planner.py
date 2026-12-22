#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["icalendar", "recurring-ical-events"]
# ///
"""Render a year's planner as a PDF and replace it under the handwriting on a reMarkable.

  ./planner.py --demo   render out/demo.pdf from made-up data; needs no config
  ./planner.py          render out/<year>.pdf from config.toml
  ./planner.py --sync   render it, then upload it to the reMarkable cloud with rmapi
"""
import argparse
import base64
import calendar
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import icalendar
import recurring_ical_events

HERE = Path(__file__).resolve().parent
CHROMIUM = os.environ.get("CHROMIUM", "chromium")

# Blank pages for collections and an appendix. Handwriting is keyed to a page's
# position in the PDF, so never change these for a planner already in use.
COLLECTIONS = APPENDIX = 20

# How many days past today show a forecast.
OUTLOOK = 9
# The hour from which a day's forecast stops changing. It shifts a little all
# day, and each change would send the whole planner to the tablet again.
FREEZE = 6
# Copies of the planner kept from before each upload.
BACKUPS = 30

# WMO weather code -> icon in icons/.
WMO = {
    0: "clear-day", 1: "clear-day", 2: "partly-cloudy-day", 3: "overcast", 45: "fog", 48: "fog",
    51: "drizzle", 53: "drizzle", 55: "drizzle", 56: "sleet", 57: "sleet",
    61: "rain", 63: "rain", 65: "rain", 66: "sleet", 67: "sleet",
    71: "snow", 73: "snow", 75: "snow", 77: "snow", 80: "rain", 81: "rain", 82: "rain", 85: "snow", 86: "snow",
    95: "thunderstorms-rain", 96: "thunderstorms-rain", 99: "thunderstorms-rain",
}


def icon(code, is_day=1):
    name = WMO.get(code, "overcast")
    return name if is_day else name.replace("-day", "-night")


def forecasts(config, first, days):
    """Each day's high, low and hours from 7am, keyed by ISO date."""
    q = urllib.parse.urlencode({
        "latitude": config["latitude"], "longitude": config["longitude"], "timezone": "auto",
        "temperature_unit": config.get("units", "fahrenheit"), "forecast_days": 16,
        "hourly": "temperature_2m,precipitation_probability,weather_code,is_day",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min",
    })
    with urllib.request.urlopen(f"https://api.open-meteo.com/v1/forecast?{q}", timeout=20) as r:
        w = json.load(r)
    h, d, found = w["hourly"], w["daily"], {}
    for n in range(days):
        day = (first + dt.timedelta(n)).isoformat()
        i, start = d["time"].index(day), h["time"].index(f"{day}T07:00")
        found[day] = {
            "icon": icon(d["weather_code"][i]),
            "hi": round(d["temperature_2m_max"][i]), "lo": round(d["temperature_2m_min"][i]),
            "hourly": [{
                "hour": dt.datetime.fromisoformat(h["time"][j]).strftime("%-I%p").lower(),
                "icon": icon(h["weather_code"][j], h["is_day"][j]),
                "temp": round(h["temperature_2m"][j]), "pop": h["precipitation_probability"][j] or 0,
            } for j in range(start, start + 12)],
        }
    return found


def events_between(urls, first, last):
    """Each day's events from first to last across the calendars, keyed by date."""
    days = {first + dt.timedelta(n): {} for n in range((last - first).days + 1)}
    for n, url in enumerate(urls, 1):
        try:
            with urllib.request.urlopen(url.strip().replace("webcal://", "https://", 1), timeout=20) as r:
                cal = recurring_ical_events.of(icalendar.Calendar.from_ical(r.read()))
        except (OSError, ValueError) as e:
            # The number only: the URL is a secret. Stop, or the upload would erase this calendar's events.
            sys.exit(f"calendar {n}: {e}")
        for ev in cal.between(first, last + dt.timedelta(1)):
            start, title = ev["DTSTART"].dt, str(ev.get("SUMMARY", "Busy"))
            end = ev["DTEND"].dt if "DTEND" in ev else start
            if isinstance(start, dt.datetime):
                start, end = start.astimezone(), end.astimezone()
                key, time = (1, start.timestamp(), title), start.strftime("%-I:%M %p")
                # An event that ends at midnight does not run into the next day.
                d0, d1 = start.date(), max(start, end - dt.timedelta(microseconds=1)).date()
            else:
                key, time = (0, 0, title), None
                d0, d1 = start, max(start, end - dt.timedelta(1))  # an all-day DTEND is exclusive
            for i in range((d1 - d0).days + 1):
                if d0 + dt.timedelta(i) in days:
                    # Keyed so the same event in two calendars shows once.
                    days[d0 + dt.timedelta(i)][key] = {"time": time, "title": title}
    return {day: [found[k] for k in sorted(found)] for day, found in days.items()}


def xkcd(num=None):
    """The latest comic, or a given one."""
    try:
        with urllib.request.urlopen(f"https://xkcd.com/{f'{num}/' if num else ''}info.0.json", timeout=20) as r:
            c = json.load(r)
        with urllib.request.urlopen(c["img"], timeout=20) as r:
            img = f"data:{r.headers.get_content_type()};base64,{base64.b64encode(r.read()).decode()}"
    except (OSError, ValueError, KeyError) as e:
        # Decoration only: a planner without the comic beats no planner.
        print(f"xkcd: {e}", file=sys.stderr)
        return None
    return {"img": img, "num": c["num"]}


def save_today(now, state, config, events):
    """Save what today's page shows, because its weather and comic cannot be fetched again later."""
    today = now.date()
    mine, before = state / f"{today}.json", state / f"{today - dt.timedelta(1)}.json"
    page = json.loads(mine.read_text()) if mine.exists() else {}
    page["events"] = events
    if page.get("weather_hour", -1) < FREEZE:
        page["outlook"] = forecasts(config, today, OUTLOOK + 1)
        page["weather"], page["weather_hour"] = page["outlook"][str(today)], now.hour
    if comic := xkcd():
        page["comic_num"] = comic["num"]
        # xkcd posts three times a week: a comic runs only on the day it is new.
        seen = before.exists() and json.loads(before.read_text()).get("comic_num") == comic["num"]
        page["comic"] = None if seen else comic
    state.mkdir(parents=True, exist_ok=True)
    mine.write_text(json.dumps(page))
    return page


def collect(now, state, config):
    """The whole year, as planner.html wants it."""
    today, year = now.date(), now.year
    first, last = dt.date(year, 1, 1), dt.date(year, 12, 31)
    # The month grids show a few days on either side of the year.
    ev = events_between(config.get("calendars", []), first - dt.timedelta(6), last + dt.timedelta(6))
    outlook = save_today(now, state, config, ev[today])["outlook"]
    saved = {p.stem: json.loads(p.read_text()) for p in state.glob(f"{year}-??-??.json")}
    days = [first + dt.timedelta(n) for n in range((last - first).days + 1)]
    return {
        "year": year, "today": str(today), "collections": COLLECTIONS, "appendix": APPENDIX,
        "months": [{"name": calendar.month_name[m], "weeks": [[{
            "date": str(d), "day": d.day, "in_month": d.month == m, "today": d == today, "events": ev.get(d, []),
        } for d in week] for week in calendar.Calendar(firstweekday=6).monthdatescalendar(year, m)]}
            for m in range(1, 13)],
        # A past day is drawn from its saved page. One without (ahead, or before the planner began) is its events.
        "days": [{"iso": str(d), "date": d.strftime("%A, %B %-d"), "month": d.month, "events": ev[d],
                  **({"weather": outlook[str(d)]} if str(d) in outlook else {}),
                  **saved.get(str(d), {})} for d in days],
    }


def pages_in(pdf):
    return len(re.findall(rb"/Type\s*/Page\b", pdf))


def render(data, out, width):
    """Print planner.html to out, and end the PDF with a stamp naming what was printed."""
    data = {**data, "icon_base": (HERE / "icons").as_uri()}
    # "</" escaped so a calendar title can't close the <script> tag.
    blob = json.dumps(data).replace("</", "<\\/")
    html = (HERE / "planner.html").read_text().replace("__WIDTH__", str(int(width))).replace("__DATA__", blob)
    out.parent.mkdir(parents=True, exist_ok=True)
    page = out.with_suffix(".html")
    page.write_text(html)
    subprocess.run([CHROMIUM, "--headless", "--disable-gpu", "--no-pdf-header-footer", "--generate-pdf-document-outline",
                    f"--print-to-pdf={out.resolve()}", page.resolve().as_uri()], check=True, capture_output=True)
    expected = 1 + 12 + COLLECTIONS + len(data["days"]) + APPENDIX
    if (n := pages_in(out.read_bytes())) != expected:
        sys.exit(f"{out} has {n} pages, expected {expected}: something overflowed its page")
    # Two prints of one page differ byte for byte, so this is what tells whether anything changed.
    with out.open("ab") as f:
        f.write(f"\n%planner {hashlib.sha256(html.encode()).hexdigest()}\n".encode())


def verdict(old, new):
    """Whether new may replace old: "same", "replace", or "refuse"."""
    if old.rstrip().splitlines()[-1] == new.rstrip().splitlines()[-1]:
        return "same"
    return "replace" if pages_in(old) == pages_in(new) else "refuse"


def rmapi(*args, cwd=None):
    # One retry: rmapi renews its cloud token only at startup, so a command that
    # straddles the expiry fails and the next one works. stdin is closed because
    # an unpaired rmapi would otherwise wait for a one-time code.
    for attempt in (1, 2):
        r = subprocess.run(["rmapi", *args], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if r.returncode == 0:
            return r.stdout
    sys.exit(f"rmapi {args[0]} failed: {(r.stderr + r.stdout).strip()}")


def sync(pdf, folder, backups):
    """Replace the planner's PDF in the cloud. The handwriting and page list stay as they are."""
    folder, name = folder.rstrip("/"), pdf.stem
    if f"[d]\t{folder.strip('/')}" not in rmapi("ls", "/").splitlines():
        rmapi("mkdir", folder)
    if f"[f]\t{name}" in rmapi("ls", folder).splitlines():
        # A listing or download that fails stops here, so nothing is replaced without a copy of it.
        with tempfile.TemporaryDirectory() as tmp:
            rmapi("get", f"{folder}/{name}", cwd=tmp)
            copy = Path(tmp, f"{name}.rmdoc").read_bytes()
            with zipfile.ZipFile(Path(tmp, f"{name}.rmdoc")) as z:
                old = z.read(next(n for n in z.namelist() if n.endswith(".pdf")))
        what = verdict(old, pdf.read_bytes())
        if what == "same":
            print(f"{folder}/{name} is unchanged")
            return
        if what == "refuse":
            sys.exit(f"{folder}/{name} has {pages_in(old)} pages and the new PDF has {pages_in(pdf.read_bytes())}: "
                     "replacing it would move your handwriting")
        backups.mkdir(parents=True, exist_ok=True)
        (backups / f"{name}-{dt.datetime.now():%Y-%m-%dT%H%M%S}.rmdoc").write_bytes(copy)
        for extra in sorted(backups.glob(f"{name}-*.rmdoc"))[:-BACKUPS]:
            extra.unlink()
    rmapi("put", "--content-only", str(pdf), folder)
    print(f"uploaded {folder}/{name}")


def demo():
    """A year of made-up data as of one autumn day, through the same code as a real one."""
    global forecasts, xkcd
    now = dt.datetime(2026, 10, 14, 8)
    codes = [0, 2, 3, 61, 1, 0, 2, 80, 3, 0]

    def forecasts(config, first, days):
        found = {}
        for day in (first + dt.timedelta(n) for n in range(days)):
            n = day.toordinal()
            hi, code = 62 - (day - now.date()).days // 4 + n * 7 % 9, codes[n % len(codes)]
            wet = code in (61, 80)
            found[str(day)] = {"icon": icon(code), "hi": hi, "lo": hi - 14 - n % 4, "hourly": [{
                "hour": dt.time(h).strftime("%-I%p").lower(), "icon": icon(code if wet and 11 <= h <= 15 else 3 if wet else code),
                "temp": hi - abs(15 - h) * 2, "pop": 60 if wet and 11 <= h <= 15 else 0,
            } for h in range(7, 19)]}
        return found

    fetch, xkcd = xkcd, lambda: None
    config = {"calendars": [(HERE / "demo/calendar.ics").as_uri()]}
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp)
        for n in range(45, 0, -1):
            save_today(now - dt.timedelta(n), state, config, [])
        # The saved pages above stand in for past weather; their events come from the calendar.
        for p in state.iterdir():
            page = json.loads(p.read_text())
            del page["events"]
            p.write_text(json.dumps(page))
        xkcd = lambda: fetch(327)
        return collect(now, state, config)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="render made-up data; needs no config")
    mode.add_argument("--sync", action="store_true", help="upload the planner with rmapi after rendering it")
    p.add_argument("--width", type=int, help="page width, instead of the config's page_width")
    a = p.parse_args()
    if a.demo:
        out = HERE / "out/demo.pdf"
        render(demo(), out, a.width or 954)
    else:
        if not (HERE / "config.toml").exists():
            sys.exit("no config.toml: copy config.example.toml and fill it in, or try --demo")
        config, now = tomllib.loads((HERE / "config.toml").read_text()), dt.datetime.now()
        out = HERE / f"out/{now.year}.pdf"
        render(collect(now, HERE / "state", config), out, a.width or config.get("page_width", 954))
        if a.sync:
            sync(out, config.get("folder", "/Planner"), HERE / "state/backups")
    print(out)


if __name__ == "__main__":
    main()
