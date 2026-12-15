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

Work items: `tickets` maps a ticket to what the Platform says about it, and the output gains
`ticket_summary`, one entry per ticket that has mapped rows, in first-row order:

  "tickets": {"57379": {"subject": "...", "estimate": 16.0, "spent": 7.5,
                        "status": "New", "status_id": 1, "assigned_to_me": true}},
  "keep_status": ["57400"]                 # tickets the user said not to move

  -> {"ticket": "57379", "subject": "...", "estimate": 16.0, "spent": 7.5, "this_run": 4.5,
      "after": 12.0, "over_estimate": false, "status": "New",
      "status_change": "apply", "status_to": {"id": 7, "name": "開發處理中"}}

`this_run` is the ticket's hours in this timesheet after Top-up; `after` = spent + this_run.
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


def allocate_day(rows, shortfall_units):
    eligible = [r for r in rows if r.get("allocatable", True) and not r.get("locked", False)]
    if shortfall_units <= 0 or not eligible:
        return
    weights = [math.sqrt(max(r.get("lines", 0), 0)) for r in eligible]
    if sum(weights) == 0:
        weights = [1.0] * len(eligible)
    total_w = sum(weights)
    ideal = [shortfall_units * w / total_w for w in weights]
    units = [math.floor(x) for x in ideal]
    leftover = shortfall_units - sum(units)
    by_remainder = sorted(range(len(eligible)), key=lambda i: ideal[i] - units[i], reverse=True)
    for i in by_remainder[:leftover]:
        units[i] += 1
    for r, u in zip(eligible, units):
        r["added_hours"] = u * UNIT
        r["hours"] = r["base_hours"] + r["added_hours"]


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
            "estimate": info.get("estimate"), "spent": info.get("spent"), "this_run": 0.0})
        s["this_run"] += r["hours"]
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
        r["base_hours"] = float(r["hours"])
        r["added_hours"] = 0.0

    days = {}
    for r in rows:
        days.setdefault(r["date"], []).append(r)

    summary = {}
    for date, day_rows in sorted(days.items()):
        already = float(logged.get(date, 0))
        # Unmapped rows are never sent, so they do not count toward the day's total.
        planned = sum(r["base_hours"] for r in day_rows if r.get("allocatable", True))
        shortfall = target - already - planned
        allocate_day(day_rows, math.floor(max(shortfall, 0) / UNIT + 1e-9))
        final = sum(r["hours"] for r in day_rows if r.get("allocatable", True))
        summary[date] = {"logged": already, "before": planned, "after": final,
                         "total_after": already + final, "over_target": already + planned > target}

    # Likewise the Status change; rows.json may carry its own, null included.
    change = data["status_change"] if "status_change" in data \
        else config.load().get("status_change")
    json.dump({**data, "target_hours": target, "status_change": change, "days": summary,
               "rows": rows, "ticket_summary": ticket_summary(data, rows, change)},
              sys.stdout, ensure_ascii=False, indent=2)
    print()


if __name__ == "__main__":
    main()
