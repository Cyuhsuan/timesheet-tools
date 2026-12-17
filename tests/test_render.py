"""The Timesheet table: rows.json -> allocate.py -> render.py, compared against fixed snapshots."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

from fixtures import SCRIPTS

SNAPSHOTS = pathlib.Path(__file__).parent / "snapshots"
D1, D2 = "2026-10-01", "2026-10-02"


def row(id, date, hours, lines, ticket=None, **extra):
    r = {"id": id, "date": date, "hours": hours, "lines": lines,
         "allocatable": ticket is not None, "locked": False}
    if ticket:
        r.update(ticket=ticket, activity="9 程式開發", mapping="明確票號")
    return {**r, **extra}


FULL = {
    "since": D1, "until": D2, "target_hours": 8,
    "logged": {D1: 1.0, D2: 7.5},
    "rows": [
        row("a", D1, 2.0, 400, ticket="57379", subject="開發-B1-7-0 公司治理",
            summary="新增表單定義 | 欄位驗證", basis="09:00–10:30 d26b18a…378e3fa (3)",
            sessions=[{"repo": "/w/api", "start": "09:00", "end": "10:30"}]),
        row("b", D1, 1.0, 100, ticket="57400", subject="[後台] 表單管理",
            activity="11 Code Review(審核)", mapping="主旨比對",
            summary="審核表單 PR", basis="10:00–10:45 aaa1111 (1)",
            sessions=[{"repo": "/w/web", "start": "10:00", "end": "10:45"}]),
        row("u", D1, 0.5, 50, summary="調整 CI 設定", basis="16:00 bbb2222 (1)",
            sessions=[{"repo": "/w/api", "start": "16:00", "end": "16:00"}]),
        row("c", D2, 1.0, 10, ticket="57379", subject="開發-B1-7-0 公司治理",
            summary="修正驗證錯誤", basis="11:00 ccc3333 (1)",
            sessions=[{"repo": "/w/api", "start": "11:00", "end": "11:00"}]),
    ],
    "tickets": {
        "57379": {"subject": "開發-B1-7-0 公司治理", "estimate": 4.0, "spent": 1.0,
                  "status": "New", "status_id": 1, "assigned_to_me": True},
        "57400": {"subject": "[後台] 表單管理", "estimate": None, "spent": 3.0,
                  "status": "開發處理中", "status_id": 7, "assigned_to_me": True},
    },
    "status_change": {"from": {"id": 1, "name": "New"}, "to": {"id": 7, "name": "開發處理中"}},
    "existing_entries": [{"ticket": "57379", "date": D2}],
    "missing_repos": [{"repo": "/w/gone", "reason": "path does not exist"}],
}


def run(script, path, config_home):
    # A throwaway config dir, so the user's own Daily target and Status change never leak in.
    return subprocess.run([sys.executable, str(SCRIPTS / script), str(path)],
                          env={**os.environ, "XDG_CONFIG_HOME": str(config_home)},
                          capture_output=True, text=True, check=True).stdout


def allocate(data):
    with tempfile.TemporaryDirectory() as tmp:
        rows = pathlib.Path(tmp) / "rows.json"
        rows.write_text(json.dumps(data, ensure_ascii=False))
        return json.loads(run("allocate.py", rows, tmp))


def render(data):
    with tempfile.TemporaryDirectory() as tmp:
        allocated = pathlib.Path(tmp) / "allocated.json"
        allocated.write_text(json.dumps(allocate(data), ensure_ascii=False))
        return run("render.py", allocated, tmp)


def one_ticket(info=None, **top):
    """A one-row timesheet on ticket 1, already at the Daily target so Top-up adds nothing."""
    data = {"since": D1, "until": D1, "target_hours": 2, **top,
            "rows": [row("a", D1, 2.0, 10, ticket="1", subject="列上的主旨")]}
    if info is not None:
        data["tickets"] = {"1": info}
    return data


CHANGE = FULL["status_change"]
NEW = {"estimate": 8.0, "spent": 1.0, "status": "New", "status_id": 1, "assigned_to_me": True}


class Render(unittest.TestCase):
    def assertSnapshot(self, name, text):
        path = SNAPSHOTS / name
        if os.environ.get("UPDATE_SNAPSHOTS"):
            path.write_text(text)
        self.assertEqual(text, path.read_text())

    def test_full_timesheet_matches_snapshot(self):
        self.assertSnapshot("full.md", render(FULL))

    def test_no_commits_matches_snapshot(self):
        self.assertSnapshot("empty.md", render({"since": D1, "until": D1, "rows": []}))

    def test_same_input_renders_identically(self):
        self.assertEqual(render(FULL), render(FULL))

    def test_header_has_the_eleven_columns_in_order(self):
        header = render(FULL).splitlines()[2]
        self.assertEqual([c.strip() for c in header.strip("|").split("|")],
                         ["#", "日期", "票號", "主旨", "活動", "估算", "補分配", "時數",
                          "說明", "依據", "對應方式"])


class TicketSummary(unittest.TestCase):
    """Each ticket's estimate, hours already on the Platform, and whether its status moves."""

    def summary(self, data):
        return allocate(data)["ticket_summary"]

    def test_one_entry_per_ticket_summing_its_rows_after_top_up(self):
        first, second = self.summary(FULL)
        # 57379 has 3.0 left of its estimate: 2.0 + 1.0 over the two days, so 57400 takes the Top-up
        self.assertEqual((first["ticket"], first["this_run"], first["after"]), ("57379", 3.0, 4.0))
        self.assertEqual((second["ticket"], second["this_run"], second["after"]),
                         ("57400", 5.0, 8.0))

    def test_over_estimate_only_when_an_estimate_exists(self):
        data = one_ticket({**NEW, "estimate": 2.0})
        data["rows"][0]["locked"] = True              # only hours set by hand can go over
        t, = self.summary(data)
        self.assertTrue(t["over_estimate"])           # 1.0 + 2.0 > 2.0
        self.assertIn("- #1 送出後累計 3.0 超過預計工時 2.0", render(data))
        t, = self.summary(one_ticket({**NEW, "estimate": None}))
        self.assertFalse(t["over_estimate"])

    def test_hours_cut_to_fit_the_estimate_are_reported(self):
        data = one_ticket({**NEW, "estimate": 2.0})
        text = render(data)
        self.assertIn("| 2.0 | -1.0 | 1.0 |", text)
        self.assertIn("- #1 的估算工時超出預計工時 2.0，已減 1.0", text)
        self.assertIn(f"- {D1} 有 1.0 沒有票可以分配", text)

    def test_exactly_reaching_the_estimate_is_not_over(self):
        t, = self.summary(one_ticket({**NEW, "estimate": 3.0}, status_change=CHANGE))
        self.assertEqual((t["after"], t["over_estimate"]), (3.0, False))

    def test_a_not_started_ticket_of_mine_moves_and_a_started_one_does_not(self):
        first, second = self.summary(FULL)
        self.assertEqual((first["status_change"], first["status_to"]), ("apply", CHANGE["to"]))
        self.assertIsNone(second["status_change"])

    def test_someone_elses_ticket_is_not_moved(self):
        t, = self.summary(one_ticket({**NEW, "assigned_to_me": False}, status_change=CHANGE))
        self.assertEqual(t["status_change"], "not_mine")
        self.assertIn("#1 目前是 New，不是指派給你的票，不會轉狀態",
                      render(one_ticket({**NEW, "assigned_to_me": False}, status_change=CHANGE)))

    def test_a_ticket_the_user_keeps_is_not_moved(self):
        data = one_ticket(NEW, status_change=CHANGE, keep_status=["1"])
        self.assertEqual(self.summary(data)[0]["status_change"], "kept")
        self.assertIn("| New（不轉） |", render(data))

    def test_nothing_moves_when_the_status_change_is_off_or_never_set(self):
        for top in ({"status_change": None}, {}):
            t, = self.summary(one_ticket(NEW, **top))
            self.assertIsNone(t["status_change"])

    def test_a_ticket_without_platform_details_still_gets_a_line(self):
        data = one_ticket(status_change=CHANGE)
        t, = self.summary(data)
        self.assertEqual((t["subject"], t["estimate"], t["spent"], t["after"], t["status_change"]),
                         ("列上的主旨", None, None, None, None))
        self.assertIn("| #1 | 列上的主旨 | — | — | 2.0 | — | — |", render(data))

    def test_unmapped_rows_have_no_entry(self):
        data = {"since": D1, "until": D1, "target_hours": 8, "status_change": CHANGE,
                "rows": [row("u", D1, 1.0, 5)]}
        self.assertEqual(self.summary(data), [])


if __name__ == "__main__":
    unittest.main()
