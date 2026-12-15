"""Platform settings written by Setup, through the config script's CLI."""
import json
import unittest

from fixtures import ScriptTest

ACTIVITIES = {"development": {"id": 9, "name": "程式開發"},
              "review": {"id": 11, "name": "Code Review(審核)"},
              "discussion": {"id": 12, "name": "問題討論"}}
SETUP = {"platform": "redmine", "activities": ACTIVITIES, "target_hours": 7.5}
CHANGE = {"from": {"id": 1, "name": "New"}, "to": {"id": 7, "name": "開發處理中"}}


class Setup(ScriptTest):
    def test_fresh_config_is_not_ready(self):
        self.assertEqual(self.script("config.py", "check"),
                         {"ready": False, "missing": ["platform", "activities"],
                          "platform": None, "target_hours": 8.0, "status_change": "unset",
                          "scope_size": 0})

    def test_setup_writes_everything_at_once(self):
        result = self.script("config.py", "setup", json.dumps(SETUP))
        self.assertTrue(result["ready"])
        config = self.config_file()
        self.assertEqual(config["platform"], "redmine")
        self.assertEqual(config["activities"], ACTIVITIES)
        self.assertEqual(config["target_hours"], 7.5)

    def test_invalid_setup_writes_nothing(self):
        bad = {**SETUP, "activities": {"development": ACTIVITIES["development"]}}
        result = self.script("config.py", "setup", json.dumps(bad), expect=1)
        self.assertEqual(result["error"], "invalid")
        self.assertFalse((self.tmp / "config/timesheet-tools/config.json").exists())

    def test_setup_keeps_the_scope(self):
        repo = self.make_repo("a")
        self.script("config.py", "add", repo)
        self.script("config.py", "setup", json.dumps(SETUP))
        self.assertEqual(self.config_file()["scope"], [str(repo)])

    def test_set_target(self):
        self.assertEqual(self.script("config.py", "set-target", "6"), {"target_hours": 6.0})
        self.assertEqual(self.config_file()["target_hours"], 6.0)
        for bad in ("0", "25", "7.3", "abc"):
            self.script("config.py", "set-target", bad, expect=1)
        self.assertEqual(self.config_file()["target_hours"], 6.0)

    def test_set_activities_validates_shape(self):
        self.script("config.py", "set-activities", json.dumps(ACTIVITIES))
        self.assertEqual(self.config_file()["activities"], ACTIVITIES)
        wrong = {**ACTIVITIES, "review": {"id": "11", "name": "x"}}
        self.script("config.py", "set-activities", json.dumps(wrong), expect=1)
        self.assertEqual(self.config_file()["activities"], ACTIVITIES)

    def test_set_platform_rejects_unknown_and_keeps_activities_when_unchanged(self):
        self.script("config.py", "set-platform", "jira", expect=1)
        self.script("config.py", "setup", json.dumps(SETUP))
        self.script("config.py", "set-platform", "redmine")
        self.assertEqual(self.config_file()["activities"], ACTIVITIES)

    def test_show_reports_path_and_config(self):
        self.script("config.py", "setup", json.dumps(SETUP))
        shown = self.script("config.py", "show")
        self.assertEqual(shown["config"]["platform"], "redmine")
        self.assertNotIn("url", json.dumps(shown).lower())

    def test_status_change_is_unset_until_chosen_then_saved_or_switched_off(self):
        self.script("config.py", "setup", json.dumps(SETUP))
        self.assertEqual(self.script("config.py", "check")["status_change"], "unset")
        self.assertEqual(self.script("config.py", "set-status-change", json.dumps(CHANGE)),
                         {"status_change": CHANGE})
        self.assertEqual(self.config_file()["status_change"], CHANGE)
        self.assertEqual(self.script("config.py", "set-status-change", "off"),
                         {"status_change": "off"})
        self.assertIsNone(self.config_file()["status_change"])
        self.assertEqual(self.script("config.py", "check")["status_change"], "off")

    def test_set_status_change_validates_shape(self):
        self.script("config.py", "set-status-change", json.dumps(CHANGE))
        same = {"from": CHANGE["from"], "to": CHANGE["from"]}
        no_name = {"from": {"id": 1}, "to": CHANGE["to"]}
        for bad in (same, no_name, {"from": CHANGE["from"]}, "New"):
            self.script("config.py", "set-status-change",
                        bad if isinstance(bad, str) else json.dumps(bad), expect=1)
        self.assertEqual(self.config_file()["status_change"], CHANGE)

    def test_setup_sets_the_status_change_only_when_given(self):
        self.script("config.py", "setup", json.dumps({**SETUP, "status_change": CHANGE}))
        self.assertEqual(self.config_file()["status_change"], CHANGE)
        self.script("config.py", "setup", json.dumps(SETUP))            # rerun without the key
        self.assertEqual(self.config_file()["status_change"], CHANGE)
        self.script("config.py", "setup", json.dumps({**SETUP, "status_change": None}))
        self.assertIsNone(self.config_file()["status_change"])

    def test_invalid_status_change_in_setup_writes_nothing(self):
        bad = {**SETUP, "status_change": {"from": CHANGE["from"], "to": CHANGE["from"]}}
        self.script("config.py", "setup", json.dumps(bad), expect=1)
        self.assertFalse((self.tmp / "config/timesheet-tools/config.json").exists())

    def test_the_status_change_reaches_the_timesheet_from_the_config(self):
        self.script("config.py", "set-status-change", json.dumps(CHANGE))
        rows = self.tmp / "rows.json"
        rows.write_text(json.dumps({
            "tickets": {"1": {"status": "New", "status_id": 1, "assigned_to_me": True}},
            "rows": [{"id": "a", "date": "2026-10-01", "hours": 1.0, "lines": 10,
                      "ticket": "1"}]}))
        ticket, = self.script("allocate.py", rows)["ticket_summary"]
        self.assertEqual((ticket["status_change"], ticket["status_to"]), ("apply", CHANGE["to"]))

    def test_top_up_uses_the_configured_daily_target(self):
        self.script("config.py", "set-target", "6")
        rows = self.tmp / "rows.json"
        rows.write_text(json.dumps({"rows": [
            {"id": "a", "date": "2026-10-01", "hours": 1.0, "lines": 10}]}))
        out = self.script("allocate.py", rows)
        self.assertEqual(out["target_hours"], 6.0)
        self.assertEqual(out["rows"][0]["hours"], 6.0)


if __name__ == "__main__":
    unittest.main()
