#!/usr/bin/env python3
"""Collect the user's commits from every Repo in the Scope, group them into Commit sessions, and
measure each Repo's hours from the Claude sessions that ran inside it.

Usage: collect.py [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--repo PATH ...]
                  [--idle-hours 2] [--gap-hours 2] [--lead-hours 0.5]

`--repo` (repeatable) narrows this run to those Repos; each must already be in the Scope.
Prints JSON to stdout. On an empty Scope or a `--repo` outside it, prints {"error": ...} and
exits 1. Read-only: runs `git rev-parse`, `git worktree`, `git log`, `git status`, and reads the
Claude session transcripts under $CLAUDE_CONFIG_DIR/projects (default ~/.claude/projects).

Hours: a Repo's Measured hours on a day are the time covered by its Claude sessions' message
timestamps, with every gap over `--idle-hours` removed and overlapping sessions counted once.
They are shared out over that day's Commit sessions by sqrt(changed lines) in 0.5 h units
(`hours_source: "claude"`). A day with commits but no Claude session falls back to the commit
estimate — (last - first commit) + `--lead-hours` — marked `hours_source: "commits"`. Commits
still decide which work item a row maps to; Claude sessions only decide the hours.
"""
import argparse
import datetime as dt
import json
import math
import os
import pathlib
import subprocess
import sys

import config


def run(args, cwd=None):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def scope_repos(only):
    """Split the Scope (or the `only` subset of it) into usable Repos and missing ones."""
    scope = config.load()["scope"]
    if not scope:
        return None, {"error": "empty_scope",
                      "message": "Scope is empty; add Repos or import them from Herdr first."}
    if only:
        wanted = []
        outside = []
        for path in only:
            root = config.repo_root(path) or os.path.realpath(os.path.expanduser(path))
            (wanted if root in scope else outside).append(root)
        if outside:
            return None, {"error": "not_in_scope", "repos": outside}
        scope = [r for r in scope if r in wanted]
    usable, missing = [], []
    for repo in scope:
        root = config.repo_root(repo)
        if root == repo:
            usable.append(repo)
            continue
        if not os.path.exists(repo):
            reason = "path does not exist"
        elif root is None:
            reason = "not a git repository"
        else:
            reason = f"no longer a repository root (now {root})"
        missing.append({"repo": repo, "reason": reason})
    return (usable, missing), None


# Generated or vendored files that would swamp a line count without reflecting effort.
IGNORED_SUFFIXES = ("package-lock.json", "yarn.lock", "pnpm-lock.yaml", "packages.lock.json",
                    ".min.js", ".min.css", ".map", ".Designer.cs", "ModelSnapshot.cs")


def changed_lines(repo, sha):
    total = 0
    for line in run(["git", "show", "--numstat", "--format=", sha], cwd=repo).splitlines():
        added, deleted, path = line.split("\t", 2)
        if added == "-" or path.endswith(IGNORED_SUFFIXES):
            continue  # binary or generated
        total += int(added) + int(deleted)
    return total


def round_half(h):
    return max(0.5, round(h * 2) / 2)


def commits(repo, since, until):
    email = run(["git", "config", "user.email"], cwd=repo).strip()
    # --since filters on committer date; the author-date check below is the real filter.
    out = run([
        "git", "log", "--all", "--no-merges", "--source", f"--author={email}",
        f"--since={since} 00:00", f"--until={until} 23:59:59",
        "--date=iso-strict", "--format=%H%x1f%h%x1f%aI%x1f%S%x1f%s",
    ], cwd=repo)
    lo = dt.date.fromisoformat(since)
    hi = dt.date.fromisoformat(until)
    result = []
    for line in out.splitlines():
        full, short, ad, ref, subject = line.split("\x1f", 4)
        t = dt.datetime.fromisoformat(ad).astimezone()
        if not (lo <= t.date() <= hi):
            continue
        if ref.startswith("refs/remotes/"):
            # refs/remotes/<remote>/<branch> -> <branch>, so local and pushed commits group together
            ref = ref.split("/", 3)[-1]
        ref = ref.removeprefix("refs/heads/")
        result.append({"hash": short, "time": t.isoformat(timespec="minutes"),
                       "ref": ref, "subject": subject, "lines": changed_lines(repo, full)})
    result.sort(key=lambda c: c["time"])
    return email, result


def sessions(cs, gap_h, lead_h):
    """Split one ref's commits on the same day into sessions where consecutive gaps <= gap_h."""
    out = []
    for c in cs:
        t = dt.datetime.fromisoformat(c["time"])
        cur = out[-1] if out else None
        if cur and cur["_day"] == t.date() and (t - cur["_last"]).total_seconds() <= gap_h * 3600:
            cur["commits"].append(c)
            cur["_last"] = t
        else:
            out.append({"_day": t.date(), "_first": t, "_last": t, "commits": [c]})
    for s in out:
        span = (s["_last"] - s["_first"]).total_seconds() / 3600
        s["date"] = s["_day"].isoformat()
        s["start"] = s["_first"].strftime("%H:%M")
        s["end"] = s["_last"].strftime("%H:%M")
        s["estimated_hours"] = round_half(span + lead_h)
        s["lines"] = sum(c["lines"] for c in s["commits"])
        for k in ("_day", "_first", "_last"):
            del s[k]
    return out


def projects_dir():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return pathlib.Path(base) / "projects"


def claude_activity(repos, since, until):
    """{repo: {date: [(time, branch), ...]}} from every Claude session line written inside a Repo.

    A line belongs to the Repo its `cwd` is in, so linked worktrees and subdirectories count for
    the main Repo. A cwd that no longer exists (a removed worktree) is matched by path prefix.
    """
    lo = dt.date.fromisoformat(since)
    hi = dt.date.fromisoformat(until)
    floor = dt.datetime.combine(lo, dt.time.min).timestamp()
    owner = {}

    def repo_of(cwd):
        if cwd not in owner:
            real = os.path.realpath(cwd)
            root = config.repo_root(real) if os.path.isdir(real) else None
            if root is None:
                inside = [r for r in repos if real == r or real.startswith(r + os.sep)]
                root = max(inside, key=len) if inside else None
            owner[cwd] = root if root in repos else None
        return owner[cwd]

    found = {}
    root_dir = projects_dir()
    if not root_dir.is_dir():
        return found
    for path in root_dir.rglob("*.jsonl"):
        try:
            if path.stat().st_mtime < floor:
                continue  # last written before the range, so nothing in it can be inside
            lines = path.open(encoding="utf-8", errors="replace")
        except OSError:
            continue
        with lines:
            for line in lines:
                if '"timestamp"' not in line or '"cwd"' not in line:
                    continue
                try:
                    d = json.loads(line)
                    t = dt.datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00"))
                    cwd = d["cwd"]
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                if t.tzinfo is None or not isinstance(cwd, str):
                    continue
                t = t.astimezone()
                if not (lo <= t.date() <= hi):
                    continue
                repo = repo_of(cwd)
                if repo:
                    found.setdefault(repo, {}).setdefault(t.date().isoformat(), []).append(
                        (t, d.get("gitBranch") or ""))
    return found


def measure(events, idle_h):
    """One day's events -> Measured hours, the spans they cover and the branches seen."""
    spans = []
    for t in sorted(t for t, _ in events):
        if spans and (t - spans[-1][1]).total_seconds() <= idle_h * 3600:
            spans[-1][1] = t
        else:
            spans.append([t, t])
    hours = sum((b - a).total_seconds() for a, b in spans) / 3600
    return {"hours": round_half(hours),
            "spans": [{"start": a.strftime("%H:%M"), "end": b.strftime("%H:%M")}
                      for a, b in spans],
            "branches": sorted({b for _, b in events if b})}


def share_hours(day_sessions, hours):
    """Hand a day's Measured hours to its Commit sessions: 0.5 h units, weight sqrt(lines)."""
    units = round(hours * 2)
    weights = [math.sqrt(max(s["lines"], 0)) for s in day_sessions]
    if sum(weights) == 0:
        weights = [1.0] * len(day_sessions)
    ideal = [units * w / sum(weights) for w in weights]
    given = [math.floor(x) for x in ideal]
    by_remainder = sorted(range(len(ideal)), key=lambda i: ideal[i] - given[i], reverse=True)
    for i in by_remainder[:units - sum(given)]:
        given[i] += 1
    for s, u in zip(day_sessions, given):
        s["estimated_hours"] = u * 0.5
        s["hours_source"] = "claude"


def main():
    ap = argparse.ArgumentParser()
    today = dt.date.today().isoformat()
    ap.add_argument("--since", default=today)
    ap.add_argument("--until", default=None)
    ap.add_argument("--repo", action="append", default=[])
    ap.add_argument("--idle-hours", type=float, default=2.0)
    ap.add_argument("--gap-hours", type=float, default=2.0)
    ap.add_argument("--lead-hours", type=float, default=0.5)
    a = ap.parse_args()
    until = a.until or a.since

    found, error = scope_repos(a.repo)
    if error:
        json.dump(error, sys.stdout, ensure_ascii=False, indent=2)
        print()
        sys.exit(1)
    repos, missing = found
    report = {"since": a.since, "until": until, "idle_hours": a.idle_hours,
              "gap_hours": a.gap_hours, "lead_hours": a.lead_hours, "repos": [],
              "missing_repos": missing}
    activity = claude_activity(repos, a.since, until)
    for root in sorted(repos):
        entry = {"repo": root}
        try:
            email, cs = commits(root, a.since, until)
            branch = run(["git", "branch", "--show-current"], cwd=root).strip()
            dirty = run(["git", "status", "--short"], cwd=root).splitlines()
        except RuntimeError as e:
            entry["error"] = str(e)
            report["repos"].append(entry)
            continue
        by_ref = {}
        for c in cs:
            by_ref.setdefault(c["ref"], []).append(c)
        groups = [{"ref": ref, "sessions": sessions(v, a.gap_hours, a.lead_hours)}
                  for ref, v in by_ref.items()]
        by_day = {}
        for g in groups:
            for s in g["sessions"]:
                s["hours_source"] = "commits"
                by_day.setdefault(s["date"], []).append(s)
        measured = []
        for date, events in sorted(activity.get(root, {}).items()):
            m = {"date": date, **measure(events, a.idle_hours), "has_commits": date in by_day}
            if date in by_day:
                share_hours(by_day[date], m["hours"])
            measured.append(m)
        entry.update({
            "author": email,
            "current_branch": branch,
            "uncommitted": dirty,
            "groups": groups,
            "activity": measured,
        })
        report["repos"].append(entry)
    json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
    print()


if __name__ == "__main__":
    main()
