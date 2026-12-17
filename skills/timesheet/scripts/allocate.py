#!/usr/bin/env python3
"""Top up each day's timesheet to the target hours by spreading the shortfall over that day's rows.

Usage: allocate.py <rows.json>    (prints JSON to stdout)

Input:
{
  "target_hours": 8,
  "logged": {"2026-10-01": 1.0},          # hours already in Redmine per date
  "rows": [
    {"id": "r1", "date": "2026-10-01", "hours": 2.0, "lines": 640,
     "locked": false, "allocatable": true}
  ]
}

A row receives extra hours only when allocatable (mapped to an issue) and not locked (the user set
its hours by hand). Weight = sqrt(changed lines), so one huge diff does not take the whole
shortfall; when every eligible row has 0 lines the shortfall is split evenly. Shares are whole
0.5 h units handed out by largest remainder, so a day never goes over the target.

A ticket with an estimate never gets more than estimate - spent in one run, over all its dates.
That limits the row's own hours as well as its Top-up: the part that does not fit is moved to the
same day's other rows, so `added_hours` is negative on a row that was cut. Locked rows are never
cut and use up the ticket's room first. Every date's own hours are placed before any Top-up, in
date order. Hours no row can take are left out and reported as the day's `unplaced`.

Work items: `tickets` maps a ticket to what the Platform says about it, and the output gains
`ticket_summary`, one entry per ticket that has mapped rows, in first-row order:

  "tickets": {"57379": {"subject": "...", "estimate": 16.0, "spent": 7.5,
                        "status": "New", "status_id": 1, "assigned_to_me": true}},
  "keep_status": ["57400"]                 # tickets the user said not to move

  -> {"ticket": "57379", "subject": "...", "estimate": 16.0, "spent": 7.5, "this_run": 4.5,
      "after": 12.0, "over_estimate": false, "cut": 0.0, "status": "New",
      "status_change": "apply", "status_to": {"id": 7, "name": "開發處理中"}}

`this_run` is the ticket's hours in this timesheet after Top-up; `after` = spent + this_run;
`cut` = its rows' own hours that did not fit under the estimate.
`status_change` is set only when the ticket is in the Status change's `from` status and gets
hours in this run: "apply" (move it after its time entries are created), "not_mine" (assigned
to someone else, left alone) or "kept" (listed in `keep_status`); otherwise null. The Status
change comes from the config unless rows.json carries `status_change` itself.

Any other top-level keys and row fields pass through unchanged, so the output can go straight to
render.py.
"""
import json
import math
import sys

import config

UNIT = 0.5


def open_rows(rows):
    """Rows whose hours this script may set: mapped, and not fixed by the user."""
    return [r for r in rows if r.get("allocatable", True) and not r.get("locked", False)]


def rooms(data, rows):
    """Hours each ticket can still take before its estimate; tickets without one are absent.

    Hours the user locked are taken out first, whatever their date.
    """
    room = {}
    for key, info in data.get("tickets", {}).items():
        if info.get("estimate") is not None:
            left = float(info["estimate"]) - float(info.get("spent") or 0)
            room[str(key)] = left
    for r in rows:
        key = str(r.get("ticket"))
        if r.get("allocatable", True) and r.get("locked", False) and key in room:
            room[key] -= r["base_hours"]
    return {k: max(math.floor(v / UNIT + 1e-9), 0) * UNIT for k, v in room.items()}


def take(room, r, wanted):
    """Give the row up to `wanted` hours out of its ticket's room; return what it got."""
    key = str(r.get("ticket"))
    got = min(wanted, room.get(key, math.inf))
    if key in room:
        room[key] -= got
    return got


def top_up(rows, units, room):
    """Hand out `units` half hours by sqrt(lines); what a full ticket cannot take goes to the
    others. Returns the units no row could take."""
    while units > 0:
        eligible = [r for r in open_rows(rows)
                    if room.get(str(r.get("ticket")), math.inf) >= UNIT]
        if not eligible:
            break
        weights = [math.sqrt(max(r.get("lines", 0), 0)) for r in eligible]
        if sum(weights) == 0:
            weights = [1.0] * len(eligible)
        total_w = sum(weights)
        ideal = [units * w / total_w for w in weights]
        shares = [math.floor(x) for x in ideal]
        leftover = units - sum(shares)
        by_remainder = sorted(range(len(eligible)), key=lambda i: ideal[i] - shares[i],
                              reverse=True)
        for i in by_remainder[:leftover]:
            shares[i] += 1
        for r, share in zip(eligible, shares):
            got = math.floor(take(room, r, share * UNIT) / UNIT + 1e-9)
            r["hours"] += got * UNIT
            units -= got
    return units


def ticket_summary(data, rows, change):
    tickets = {str(k): v for k, v in data.get("tickets", {}).items()}
    keep = {str(t) for t in data.get("keep_status", [])}
    out = {}
    for r in rows:
        if not r.get("allocatable", True) or not r.get("ticket"):
            continue
        key = str(r["ticket"])
        info = tickets.get(key, {})
        s = out.setdefault(key, {
            "ticket": key, "subject": info.get("subject") or r.get("subject"),
            "estimate": info.get("estimate"), "spent": info.get("spent"), "this_run": 0.0, "cut": 0.0})
        s["this_run"] += r["hours"]
        s["cut"] += max(r["base_hours"] - r["hours"], 0)
    for key, s in out.items():
        info = tickets.get(key, {})
        s["after"] = None if s["spent"] is None else s["spent"] + s["this_run"]
        s["over_estimate"] = (s["estimate"] is not None and s["after"] is not None
                              and s["after"] > s["estimate"])
        s["status"] = info.get("status")
        s["status_change"] = None
        if change and s["this_run"] > 0 and info.get("status_id") == change["from"]["id"]:
            s["status_change"] = ("kept" if key in keep
                                  else "apply" if info.get("assigned_to_me") else "not_mine")
            s["status_to"] = change["to"]
    return list(out.values())


def main():
    data = json.load(open(sys.argv[1]))
    # The Daily target comes from Setup unless rows.json overrides it.
    target = float(data.get("target_hours", config.load().get("target_hours", 8)))
    logged = data.get("logged", {})
    rows = data["rows"]
    for r in rows:
        r["base_hours"] = r["hours"] = float(r["hours"])
        r["added_hours"] = 0.0

    days = {}
    for r in rows:
        days.setdefault(r["date"], []).append(r)

    summary = {}
    room = rooms(data, rows)
    for date, day_rows in sorted(days.items()):
        for r in open_rows(day_rows):
            r["hours"] = take(room, r, r["base_hours"])
    for date, day_rows in sorted(days.items()):
        already = float(logged.get(date, 0))
        # Unmapped rows are never sent, so they do not count toward the day's total.
        planned = sum(r["base_hours"] for r in day_rows if r.get("allocatable", True))
        placed = sum(r["hours"] for r in day_rows if r.get("allocatable", True))
        # A day already over the target still keeps its own hours: only what was cut moves.
        shortfall = max(target - already, planned) - placed
        unplaced = top_up(day_rows, math.floor(max(shortfall, 0) / UNIT + 1e-9), room)
        for r in day_rows:
            r["added_hours"] = r["hours"] - r["base_hours"]
        final = sum(r["hours"] for r in day_rows if r.get("allocatable", True))
        summary[date] = {"logged": already, "before": planned, "after": final,
                         "total_after": already + final, "over_target": already + planned > target,
                         # With every row locked there was nothing to place in the first place.
                         "unplaced": unplaced * UNIT if open_rows(day_rows) else 0.0}

    # Likewise the Status change; rows.json may carry its own, null included.
    change = data["status_change"] if "status_change" in data \
        else config.load().get("status_change")
    json.dump({**data, "target_hours": target, "status_change": change, "days": summary,
               "rows": rows, "ticket_summary": ticket_summary(data, rows, change)},
              sys.stdout, ensure_ascii=False, indent=2)
    print()


if __name__ == "__main__":
    main()
