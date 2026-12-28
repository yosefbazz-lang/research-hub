"""SIDE-ENFORCE-TOKEN-002 (R3): בדיקות לבודק האכיפה, בלי רשת ובלי טוקן.

כל בדיקה כותבת לוח מדומה לקובץ זמני ומריצה את tools/enforcement_check.py
עליו (מצב לא מקוון: בלי GH_TOKEN). אפשר להריץ על גרסה אחרת של הבודק
עם משתנה הסביבה CHECKER=path.

בדיקות שמסומנות R1 נכשלות על הבודק של PR4 (95c804d8) ונועדו לעבור
אחרי R1: כותרת משולבת מדויקת בלבד (כמו ראש PR146) ורשימת כותבים מותרים.
שדה "user" בלוח המדומה הוא שם החשבון שכתב את התגובה.
"""
import datetime, json, os, pathlib, subprocess, sys, tempfile, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
CHECKER = os.environ.get("CHECKER", str(ROOT / "tools" / "enforcement_check.py"))
OWNER = "yosefbazz-lang"
NOW = datetime.datetime.now(datetime.timezone.utc)


def ago(minutes):
    return (NOW - datetime.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def c(minutes_ago, body, user=OWNER):
    return {"created_at": ago(minutes_ago), "body": body, "user": user}


def head(author="Gamma", reviewer="Delta"):
    return f"מאת: {author} [בעלים] · מבקר: {reviewer}\n\n"


def run(board):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False,
                                     encoding="utf-8") as fh:
        json.dump(board, fh, ensure_ascii=False)
        path = fh.name
    env = {k: v for k, v in os.environ.items()
           if k not in ("GH_TOKEN", "GITHUB_TOKEN", "GITHUB_EVENT_NAME")}
    try:
        p = subprocess.run([sys.executable, "-I", CHECKER, path], env=env,
                           capture_output=True, text=True, timeout=60)
    finally:
        os.unlink(path)
    out = json.loads(p.stdout.strip().splitlines()[-1])
    return p.returncode, out["violations"]


def has(violations, prefix, ident=""):
    return any(v.startswith(prefix) and ident in v for v in violations)


class Clean(unittest.TestCase):
    def test_ownership_with_evidence_is_green(self):
        code, v = run([c(60, head() + "## בעלות QUEUE-OK-001\nעבודה"),
                       c(50, head() + "## ראיה QUEUE-OK-001\nקישור")])
        self.assertEqual((code, v), (0, []))

    def test_strict_combined_heading_counts_as_evidence(self):
        code, v = run([c(60, head("Delta", "Gamma") + "## בעלות ופסק QUEUE-CMB-001\nפסק")])
        self.assertFalse(has(v, "NO-EVIDENCE", "QUEUE-CMB-001"), v)

    def test_self_test_flag_exits_red(self):
        p = subprocess.run([sys.executable, "-I", CHECKER, "--self-test"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 1)


class Violations(unittest.TestCase):
    def test_open_ownership_without_evidence(self):
        code, v = run([c(60, head() + "## בעלות QUEUE-NEG-001\nבלי ראיה")])
        self.assertEqual(code, 1)
        self.assertTrue(has(v, "NO-EVIDENCE", "QUEUE-NEG-001"), v)

    def test_fresh_ownership_is_not_yet_a_violation(self):
        code, v = run([c(2, head() + "## בעלות QUEUE-NEW-001\nהתחלה")])
        self.assertFalse(has(v, "NO-EVIDENCE", "QUEUE-NEW-001"), v)

    def test_verdict_without_next_ownership_is_no_stop(self):
        code, v = run([c(120, head() + "## בעלות QUEUE-ST-001"),
                       c(100, head() + "## ראיה QUEUE-ST-001"),
                       c(90, head() + "## פסק QUEUE-ST-001\nעבר")])
        self.assertEqual(code, 1)
        self.assertTrue(has(v, "NO-STOP", "owner=Gamma"), v)

    def test_verdict_followed_by_ownership_in_time_is_green(self):
        code, v = run([c(120, head() + "## בעלות QUEUE-ST-002"),
                       c(100, head() + "## ראיה QUEUE-ST-002"),
                       c(90, head() + "## פסק QUEUE-ST-002"),
                       c(88, head() + "## בעלות QUEUE-ST-003"),
                       c(80, head() + "## ראיה QUEUE-ST-003")])
        self.assertEqual((code, v), (0, []))

    def test_self_review_header(self):
        code, v = run([c(30, head("Gamma", "Gamma") + "## ראיה QUEUE-SR-001")])
        self.assertEqual(code, 1)
        self.assertTrue(has(v, "SELF-REVIEW", "Gamma"), v)


class R1Strict(unittest.TestCase):
    """נכשל על הבודק של PR4; עובר על ראש PR146 (c533f5c)."""

    def test_waiting_for_verdict_is_not_evidence(self):
        code, v = run([c(60, head() + "## בעלות QUEUE-NEG-A-001 ממתין לפסק\nבלי ראיה")])
        self.assertTrue(has(v, "NO-EVIDENCE", "QUEUE-NEG-A-001"), v)

    def test_combined_heading_does_not_clear_ids_in_body(self):
        code, v = run([c(60, head("Delta", "Gamma") + "## בעלות ופסק QUEUE-NEG-B-001\n"
                         "מזכיר גם את QUEUE-NEG-C-001"),
                       c(58, head() + "בעלות: QUEUE-NEG-C-001")])
        self.assertTrue(has(v, "NO-EVIDENCE", "QUEUE-NEG-C-001"), v)


class R1Authors(unittest.TestCase):
    """נכשל גם על ראש PR146; עובר רק אחרי רשימת כותבים מותרים ב-R1."""

    def test_foreign_account_cannot_clear_violation(self):
        code, v = run([c(60, head() + "## בעלות QUEUE-FORGE-001"),
                       c(30, head() + "## ראיה QUEUE-FORGE-001", user="stranger-account")])
        self.assertTrue(has(v, "NO-EVIDENCE", "QUEUE-FORGE-001"), v)

    def test_reviewer_account_is_allowed(self):
        code, v = run([c(60, head() + "## בעלות QUEUE-REV-001"),
                       c(30, head("Delta", "Gamma") + "## ראיה QUEUE-REV-001",
                         user="yosefbazz-crm-reviewer")])
        self.assertFalse(has(v, "NO-EVIDENCE", "QUEUE-REV-001"), v)


if __name__ == "__main__":
    unittest.main()
