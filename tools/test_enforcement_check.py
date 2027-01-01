#!/usr/bin/env python3
"""13 named tests for enforcement_check.check(items, now), pure."""
import datetime, os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from enforcement_check import check

NOW = datetime.datetime(2027, 1, 1, 12, 0, tzinfo=datetime.timezone.utc)


def item(body, minutes_ago, login="yosefbazz-lang", author="Delta"):
    ts = NOW - datetime.timedelta(minutes=minutes_ago)
    return {"body": f"מאת: {author} · מבקר: Omega\n\n{body}",
            "created_at": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "login": login}


class TestEnforcementCheck(unittest.TestCase):
    def test_exact_ownership_heading_counts(self):
        r = check([item("## בעלות: TASK-001", 30),
                   item("## ראיה: TASK-001", 20)], NOW)
        self.assertEqual(r["violations"], [])
        self.assertEqual(r["scanned"], 2)
        r = check([item("## בעלות: TASK-001", 30)], NOW)
        self.assertEqual(len(r["violations"]), 1)
        self.assertIn("NO-EVIDENCE TASK-001", r["violations"][0])

    def test_next_ownership_heading_exact(self):
        # verdict, then exact next-ownership by same owner within 5m
        r = check([item("## בעלות: TASK-001", 60),
                   item("## פסק: TASK-001", 30),
                   item("## בעלות הבאה: TASK-002", 27),
                   item("## ראיה: TASK-002", 20)], NOW)
        self.assertEqual(r["violations"], [])

    def test_combined_heading_rejected(self):
        r = check([item("## בעלות: TASK-001", 60),
                   item("## בעלות ופסק TASK-001", 30)], NOW)
        self.assertEqual(len(r["violations"]), 1)
        self.assertIn("NO-EVIDENCE TASK-001", r["violations"][0])

    def test_legacy_headings_rejected(self):
        for legacy in ("## ראית: TASK-001", "## פסיקת: TASK-001",
                       "## פסיקה: TASK-001", "## תוצאה: TASK-001"):
            r = check([item("## בעלות: TASK-001", 60),
                       item(legacy, 30)], NOW)
            self.assertEqual(len(r["violations"]), 1, legacy)
            self.assertIn("NO-EVIDENCE", r["violations"][0], legacy)

    def test_foreign_login_discarded(self):
        r = check([item("## בעלות: TASK-001", 60,
                        login="someone-else")], NOW)
        self.assertEqual(r["violations"], [])
        self.assertEqual(r["scanned"], 0)

    def test_unknown_signature_discarded(self):
        r = check([item("## בעלות: TASK-001", 60,
                        author="Stranger")], NOW)
        self.assertEqual(r["violations"], [])
        self.assertEqual(r["scanned"], 0)

    def test_id_in_body_does_not_clear(self):
        r = check([item("## בעלות: TASK-001", 60),
                   item("## ראיה: TASK-999\nTASK-001 done", 30)], NOW)
        self.assertTrue(any("NO-EVIDENCE TASK-001" in v
                            for v in r["violations"]))

    def test_evidence_by_other_owner_does_not_clear_stop(self):
        # Delta verdict = stop; Gamma evidence does not resume Delta.
        r = check([item("## בעלות: TASK-001", 60),
                   item("## פסק: TASK-001", 30),
                   item("## ראיה: TASK-001", 25, author="Gamma")], NOW)
        self.assertTrue(any(v.startswith("NO-STOP ") and "Delta" in v
                            for v in r["violations"]))

    def test_fake_dedupe_from_allowed_nonbot_ignored(self):
        verdict = item("## פסק: TASK-001", 30)
        key = f"NO-STOP:NO-STOP:Delta:{verdict['created_at']}"
        fake = item(f"`{key}`", 20, author="Enforcement")
        r = check([item("## בעלות: TASK-001", 60), verdict,
                   item("## בעלות הבאה: TASK-002", 10),
                   item("## ראיה: TASK-002", 5), fake], NOW)
        self.assertIn(key, r["new_keys"])
        self.assertTrue(any(v.startswith("NO-STOP-LATE")
                            for v in r["violations"]))

    def test_self_review_flagged(self):
        c = item("## בעלות: TASK-001", 5)
        c["body"] = c["body"].replace("מבקר: Omega", "מבקר: Delta")
        r = check([c], NOW)
        self.assertTrue(any(v.startswith("SELF-REVIEW")
                            for v in r["violations"]))

    def test_no_stop_late_flagged_once(self):
        verdict = item("## פסק: TASK-001", 60)
        key = f"NO-STOP:NO-STOP:Delta:{verdict['created_at']}"
        base = [item("## בעלות: TASK-001", 90), verdict,
                item("## בעלות הבאה: TASK-002", 40),
                item("## ראיה: TASK-002", 30)]
        r = check(base, NOW)
        late = [v for v in r["violations"]
                if v.startswith("NO-STOP-LATE")]
        self.assertEqual(len(late), 1)
        recorded = item(f"`{key}`", 35, login="github-actions[bot]",
                        author="Enforcement")
        r = check(base + [recorded], NOW)
        self.assertEqual([v for v in r["violations"]
                          if v.startswith("NO-STOP-LATE")], [])

    def test_omega_team_signature_recognized(self):
        c = item("## בעלות: TASK-001", 30, author="Omega")
        c["body"] = c["body"].replace("מאת: Omega", "מאת: צוות Omega")
        r = check([c], NOW)
        self.assertEqual(r["scanned"], 1)
        self.assertTrue(any("NO-EVIDENCE TASK-001" in v
                            and "owner=Omega" in v
                            for v in r["violations"]))

    def test_exact_blocker_clears(self):
        r = check([item("## בעלות: TASK-001", 60),
                   item("## חסם: TASK-001", 30),
                   item("## בעלות הבאה: TASK-002", 27),
                   item("## ראיה: TASK-002", 20)], NOW)
        self.assertEqual(r["violations"], [])


if __name__ == "__main__":
    unittest.main()
