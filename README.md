# remarkable-planner

A planner for the reMarkable that updates itself: the weather, your calendar,
and the latest xkcd appear on each day's page. Your annotations exist on a
separate layer, so they don't get overwritten. It works through reMarkable's
cloud. No SSH access, root or mods (e.g. xovi) necessary.

This is a small, readable starting point, not a finished product. It goes with
the blog post [Turning my reMarkable into a living planner](https://www.johnmaguire.me/blog/live-updating-remarkable-planner/),
which explains the idea.

<p>
  <img src="docs/index.png" width="24%" alt="Index page with a calendar of the year and a numbered list of collections">
  <img src="docs/month.png" width="24%" alt="Month page with weather and events in each day's cell">
  <img src="docs/day.png" width="24%" alt="Day page with weather, events, Todo and Notes areas, and a comic">
  <img src="docs/collection.png" width="24%" alt="Blank dotted collection page">
</p>

## Try it without a reMarkable

You need [uv](https://docs.astral.sh/uv/) and Chromium or Chrome.

```sh
./planner.py --demo
```

This makes `out/demo.pdf` from made-up data. If your browser isn't called
`chromium`, name it, for example
`CHROMIUM="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"`.

## Set it up

1. Install [rmapi](https://github.com/ddvk/rmapi). While
   [#89](https://github.com/ddvk/rmapi/pull/89) is open, I suggest the build
   from [my fork](https://github.com/johnmaguire/rmapi/releases): without that
   fix, rmapi can report success for an upload that never reached the cloud.
2. Run `rmapi` once and pair it with a code from
   <https://my.remarkable.com/device/remarkable>.
3. Copy `config.example.toml` to `config.toml` and fill it in. Set `page_width`
   for your tablet now, because it can't change once you've written in the
   planner.
4. Run `./planner.py` and look at the PDF in `out/`.
5. Run `./planner.py --sync` to upload it.

Then run `--sync` every hour on a machine that's always on. With cron:

```
0 * * * * cd /path/to/remarkable-planner && ./planner.py --sync
```

Cron's `PATH` is short, so you may need to set it to include `uv`, `rmapi` and
your browser. Set the machine's time zone to yours, too.

Close and reopen the planner on the tablet to pick up a new version.

## How it works

A PDF on the reMarkable is several files: the PDF, a page list, and one file of
pen strokes per page. `rmapi put --content-only` replaces the PDF and leaves
the rest alone. Each run:

1. Fetches the weather, your calendars and the latest xkcd.
2. Saves today's page in `state/`, because past weather can't be fetched again.
3. Prints the whole year to a PDF, with past days drawn from `state/`.
4. Downloads the planner from the cloud, and stops if nothing changed.
5. Keeps that download in `state/backups/`, then replaces the PDF.

Back up `state/`. Without it, past days lose their weather and comics.

## Changing the design

Just modify `planner.html`. Pen strokes stay at a fixed place on a numbered
page, so once you've written in the planner:

- **Never add, remove or reorder PDF pages.** `--sync` refuses a PDF with a
  different number of pages, but it can't detect a new order.
- **Keep every box where it is.** Content can change inside a box, but the box
  can't move or resize. To change the layout, start the new one on a date after
  the last day you've written on, and keep drawing earlier days the old way.

Adding pages by hand on the tablet is fine.

Run `./test_planner.py` after a change.

## Credits

- Weather from [Open-Meteo](https://open-meteo.com/) (CC BY 4.0, free for
  non-commercial use)
- Comics from [xkcd](https://xkcd.com/) (CC BY-NC 2.5). The one shown above is
  [Exploits of a Mom](https://xkcd.com/327/).
- Icons adapted from [Meteocons](https://github.com/basmilius/weather-icons) by
  Bas Milius (MIT, see `icons/LICENSE`)
