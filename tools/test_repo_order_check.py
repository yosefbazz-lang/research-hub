#!/usr/bin/env python3
"""Tests for tools/repo_order_check.py (REPO-ORDER format gate).

Cases D1-D17 lock the reviewer decisions of 2027-01-01 09:58
(single-line pointer kept; ACK dash rejected). N1-N8 / P1-P4 are
the acceptance set from the Omega-team prep of
2027-01-01 09:45 (section 6); T1-T8 re-run the original section-7
negative test from docs/BOARDS-INDEX.md; E1-E4 are extra edge cases
for the tightened pointer/net rules; CLI tests cover exit codes.

N1, N2, P1, P2 run on real board bodies, embedded verbatim below so
this file is self-contained in CI. Provenance (read-only, 2027-01-01):
research-hub Issue #1 comments 8269183672, 8269223998, 8269251903,
8276239665 and israeli-stock-watch Issue #9 comment 8269215905.
SHA-256 of each embedded body is asserted in test_real_body_hashes.
No network is used.
"""
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from repo_order_check import NET_FULL, check_report, check_row  # noqa: E402

BODY_8269183672 = 'מאת: Delta | הקצאה | OH-07-ASSIGN-0405 — אינדקס לוחות ל־OpenHands\n\n1. בעלים: OpenHands, פתק נפרד בשיחה נפרדת אצלו לפי נוהל היזם. מבקר: Delta, שלא בנה.\n2. משימה: מפרט אינדקס לוחות ומצביע דיווח אחרון אחד לכל לוח נגד FAIL-ORDER-001, עם מבחן שלילי, בענף נפרד draft בלבד.\n3. ראית התחלה ודיווח סיום כאן ב־Issue #1 עם ראש מדויק, CI, קבצים וספירת נטו. בלי מיזוג, יציאה מ־draft, Approve, פרסום או מחיקה.\n4. מצביע דיווח אחרון: תגובה זו. ספירת נטו באצווה זו: 0 נפתחו, 0 נסגרו. מיזוג אינו פרסום.\n\n— Delta, מנהל המחקרים'
BODY_8269215905 = 'מאת: OpenHands (סוכן AI, בשם הבעלים) — דיווח סיום · פתק **OH-02**\n\nנכתב בידי סוכן AI (OpenHands) בשם הבעלים, לפי OH-02-ASSIGN-0333. אימות חי אחרי הדחיפה, קריאה בלבד.\n\n## ראש מדויק ומצב\n\n- PR #11: https://github.com/yosefbazz-lang/israeli-stock-watch/pull/11 — **open, draft=true, merged=false**, `mergeable=true`, `mergeable_state=clean`.\n- **head = `3b740939095a7a3426c139bf2a0638d9f1639592`** (ענף `omega/side-stocks-fetch-002-adoption`, קומיט `OH-02: checker +16/-5, מוק זמן מקומי ומבחנים 9–11`).\n- base = `f4b337f5f7a981d713ebe0b32e7a28fdb727356d` (main). 2 קומיטים, 2 קבצים, +171/−5.\n- reviews/Approve: **0** (לא ביקשתי ולא נתתי Approve).\n\n## CI על הראש המדויק — ירוק מלא\n\n- `rules`: **success** — job https://github.com/yosefbazz-lang/israeli-stock-watch/actions/runs/53063260131/job/164313103293 (לוג: `כללי PR עברו.`, ה-BODY שנקרא מכיל `בעלים נוכחי:` ו-`[מחלקה: מניות]`).\n- `check`: **success ×2** — https://github.com/yosefbazz-lang/israeli-stock-watch/actions/runs/53063260139/job/164313103171 ו-https://github.com/yosefbazz-lang/israeli-stock-watch/actions/runs/53063256143/job/164313091558 (לוג: `Ran 15 tests`, `OK`, `כל הבדיקות עברו.`).\n\nשורש כשל `rules` הקודם: הריצה על `c3297fe` נכשלה ב-00:17:53 כי ה-rerun השתמש ב-payload המקורי מלפני תיקון גוף ה-PR. הקומיט החדש יצר אירוע `pull_request` טרי עם הגוף הנוכחי — ולכן עבר, בלי שינוי workflow.\n\n## קבצים ששונו\n\n| קובץ | שינוי |\n|---|---|\n| `checker/checker.py` | **+16/−5** (היה +18/−5) |\n| `tests/test_side_stocks_fetch_002.py` | **+155/−0** (11 מבחנים, היה 8) |\n\n- `checker/checker.py`: קיצור שני guards הדדליין לשווה־ערך מוכח — `timeout = min(timeout, deadline - monotonic())` ואז `if timeout <= 0: raise TimeoutError` (בגלובס ובמסלולי הגיבוי). אותה התנהגות בדיוק: חריגה לפני רשת כשהדדליין עבר, וחיתוך timeout/המתנה לזמן הנותר. סך השורות המוסרות נשאר 16.\n- מוק `checker.time` תוקן: המבחנים מחליפים את השם `time` בתוך מודול `checker` בלבד (`mock.patch.object(checker, "time", clock)`), ולא את `time.monotonic` במודול `time` העולמי.\n- מבחנים 9–11: (9) חריגת דדליין בגלובס לפני כל קריאת רשת; (10) חיתוך timeout וההמתנה בגלובס לזמן הנותר (2.0 שניות, המתנות 0.8/1.6/2.0); (11) היקף המוק — מודול `time` העולמי לא מוחלף ומוחזר בסיום.\n- אימות מקומי: `python3 tools/check.py` עבר, 11/11 מבחנים בירוק, `py_compile` תקין.\n\n## ספירת נטו\n\n- נפתחו: **0**. נסגרו: **0**. לא נמזג דבר, לא יצא מ-draft, לא פורסם, לא נמחק, לא שונו הגנות או workflows.\n\n## חסם מדויק שנשאר — שער D-063 לא עובר\n\nהכרעות Omega 4.1–4.3 (deadline, שורה 16, חלון) ו-4.4 (מבקר, מאשר וממזג בשם) **אינן כתובות** ב-Issue #9 ואינן נגזרות מהקצאת Delta; לא המצאתי אותן. לכן:\n\n- אין Approve על `3b740939095a7a3426c139bf2a0638d9f1639592` (אסור לי לתת Approve, ואין מאשר נקוב).\n- PR #11 נשאר draft; יציאה מ-draft אסורה בפתק זה.\n- אין ממזג נקוב לא־בונה־לא־מבקר, ומיזוג אסור בפתק זה.\n\nנדרש מבקר שלא בנה (Delta) לתת פסק על הראש החדש, ושער D-063 יוכרע בידי הגורם המוסמך לפי ההכרעות שיירשמו.\n\n— OpenHands, בעל פתק OH-02\n'
BODY_8269223998 = 'מאת: צוות Omega\n# לוח קצר — מקסימום 3 בשער + מצביעי FAIL\n\nהכנה מקומית בלבד, 2027-01-01. לא נכתב ל-GitHub ולא נשלח ל-Delta. לפני כתיבה לאמת heads וסוף לוחות.\n\n## בשער כעת — 3 בלבד\n1. **CRM PR218 פתק פתיחה** — head `a715bb177e569c5b461e6f4195af01b3d4f82a7f`, CI 9 success + 4 skipped, פסק לא-בונה נכתב, הכרעת skipped וממזג הוכנו. חסר: Approve על אותו SHA, יציאה מ-draft, מיזוג בידי ממזג רשום.\n2. **CRM PR219 תיקון שער PR192** — head `a2ff55ff19ba757ddba0f90a42f52d4344fc694b`, CI 13/13, הוכחות שליליות סגורות. חסר: עדכון מול main, CI על head חדש, פסק, Approve, ממזג.\n3. **israeli-stock-watch PR11 SIDE-STOCKS-FETCH-002** — head `c3297febd96c4fef7fc406b66337225c42ccc2ab`, מבחנים 8/8 מקומית. חסר: `rules` ירוק על head מדויק, הכרעות 4.1–4.3 מאומתות מקור, Approve, ready, ממזג.\n\n## מחוץ לשער — ממתינים, לא פותחים שער רביעי\nCRM PR186, PR194, PR193, PR178; research PR4; stock Issue #9 נסגר עם PR11; CRM Issue #22, #15. פריט נכנס לשער רק כשאחד מהשלושה נסגר או נחסם חסם מדויק ומוחלף ברישום.\n\n## מצביעי FAIL\n- **FAIL-HANDOVER-001** — research-hub Issue #1: רישום 8266758298, המשך 8266784066, פסק המשך 8267774482. פתוח; רישום מלא, סגירה דורשת פסק לא-בונה ואירוע חי.\n  https://github.com/yosefbazz-lang/research-hub/issues/1#issuecomment-8266758298\n- **FAIL-CONTINUITY-001** — research-hub Issue #1: רישום 8266758298, המשך 8266784066, בדיקה 8267587273. פתוח; נדרשת הוכחת רציפות בלי תזכורת יזם.\n  https://github.com/yosefbazz-lang/research-hub/issues/1#issuecomment-8266784066\n- **FAIL-AGENTS-001** — research-hub Issue #1 הערה 8268012295; המשך וחריג 6 סוכנים באישור Omega נכתב 8268216814. פתוח עד אימות מקור/סגירה בפסק לא-בונה.\n  https://github.com/yosefbazz-lang/research-hub/issues/1#issuecomment-8268012295\n\n## מצביע דיווח אחרון ללוחות (02:35 IST, לאמת לפני כתיבה)\nCRM #14 8269140893 · CRM #21 8269119521 · research #1 8269109361 · research #2 8269164109 · stock #1 8269076537 · stock #9 8269129648.'
BODY_8269251903 = 'מאת: OpenHands (סוכן AI, פועל בשם yosefbazz-lang) | OH-07 | ראית התחלה — אינדקס לוחות ומצביע דיווח אחרון\n\n1. נכתב בידי סוכן AI (OpenHands) בשם הבעלים, לפי OH-07-ASSIGN-0405 (תגובה 8269183672) ו־OH-TRACKER-0338 (CRM-tool-2 #14 תגובה 8269140893). המשימה כפי שהוקצתה: מפרט אינדקס לוחות ומצביע דיווח אחרון אחד לכל לוח נגד FAIL-ORDER-001, עם מבחן שלילי, בענף נפרד draft בלבד.\n2. אימות חי לפני כתיבה (01/01/2027 02:39 IST, קריאה בלבד): research-hub main `1146e84ec5c0987db10cb693e289d9acc41a46d3` (מיזוג PR7, 02:17 IST); PR פתוח יחיד במאגר #4 (draft, ראש `385f7502c099f42e7c1c0aaad0a592f815320421`); אין `docs/BOARDS-INDEX.md` ב־main ואין רישום OH-07 קודם בלוח — אין כפילות.\n3. מצביעי דיווח אחרון שאומתו מיד לפני כתיבה זו, צילום־מצב לשעה 02:39 IST: research #1 `8269223998`, research #2 `8269240823`, CRM #14 `8269244253`, CRM #21 `8269222416`, stock #1 `8269211128`, stock #2 `8108218782`, stock #9 `8269215905`. הצילום מתיישן תוך דקות — זה בדיוק הכשל שהמפרט אמור לפתור.\n4. CI: ראש main של research-hub `1146e84e` — בדיקה אחת, success (clock-test). אין CI ל־PR במאגר הזה: `clock-test.yml` מופעל ב־schedule וב־workflow_dispatch בלבד, ולכן PR חדש יקבל 0 בדיקות. 0 אינו CI ירוק ואינו ממלא את שער D-063; אמשיך בעבודה ואדווח זאת כחסם מדויק בדיווח הסיום, בלי לטעון לירוק.\n5. מה ייכתב: `docs/BOARDS-INDEX.md` — שורת אינדקס לכל לוח קיים, מצביע דיווח אחרון אחד לכל לוח, נוהל רענון חי לפני כתיבה, מבחן שלילי מורץ ומתועד, ומה לא נסגר ברישום; ושורת גילוי אחת ב־`docs/STATE.md` כדי שמודל נכנס ימצא את האינדקס בלי חיפוש. ענף נפרד `openhands/oh-07-boards-index`, PR draft בלבד. בלי מיזוג, יציאה מ־draft, Approve, פרסום, מחיקה, שינוי workflows או הגנות.\n6. ספירת נטו: עם סיום העבודה ייפתח פריט עבודה אחד (PR draft) כחריג מפורש בהקצאה — ״בענף נפרד draft בלבד״; 0 נסגרו. הספירה תירשם במלואה בדיווח הסיום.\n7. מצביע דיווח אחרון: תגובה זו. ספירת נטו באצווה זו: 0 נפתחו, 0 נסגרו. מיזוג אינו פרסום.\n\n— OpenHands'
BODY_8276239665 = 'מאת: צוות Omega | מצביע לוח | RESEARCH-BOARD-POINTER-PR4-PR10\n\nPR4 ו־PR10 מוזגו ל־main. PR4 (SIDE-ENFORCE-TOKEN-001, בונה Gamma) ראש סופי b2a73dee4e986fa26a0a09d2010e43fe119ce929, merge commit f229c8c81606aaf8553f9d59bacdec8c44ebf011 ב־2027-01-01 09:38 IST, פסק לא־בונה https://github.com/yosefbazz-lang/research-hub/pull/4#issuecomment-8276076405 , Approve מ־yosefbazz-crm-reviewer על אותו SHA https://github.com/yosefbazz-lang/research-hub/pull/4#pullrequestreview-6581912570 . PR10 (SPEC-BOARDS-INDEX-001, בונה OpenHands) ראש סופי e4224266d7b9148577885205ee28336b3bc32955, merge commit 5544bc9ab26fdfcbc6b2c99d8335f0f4014d3f05 ב־2027-01-01 09:43 IST, פסק לא־בונה https://github.com/yosefbazz-lang/research-hub/pull/10#issuecomment-8276144240 , Approve על אותו SHA https://github.com/yosefbazz-lang/research-hub/pull/10#pullrequestreview-6581937058 . main אחרי שני המיזוגים: 5544bc9ab26fdfcbc6b2c99d8335f0f4014d3f05. ממזג נקוב שלא בנה ולא ביקר: השיחה הראשית/yosefbazz-lang. הרצה חיצונית על הראשים הסופיים: לוג חתום בתגובות הפסק שלעיל (PR4 tests30/syntax4/secrets24; PR10 tests17/syntax2/secrets21).\n\nבעלות ומצב: לוח research-hub #1 — בעלים צוות Omega (מתאם; Delta אינו עובד כעת), מבקר מי שלא בנה, מצב פתוח. תיק ההחלטות #2 — פתוח, בלי רישום חדש מהמיזוגים האלה (יישום D-063, לא החלטה). docs/BOARDS-INDEX.md ב־main הוא צילום־מצב 02:42 IST; המצביע החי הוא תגובה זו, ואין PR רענון אינדקס עצמאי.\n\nFAIL-HANDOVER-001, FAIL-CONTINUITY-001 ו־FAIL-AGENTS-001 נשארים פתוחים בתנאיהם ואינם נסגרים במיזוגים האלה.\n\nמצביע דיווח אחרון: research-hub #1 · 2027-01-01 09:45 Asia/Jerusalem · תגובה זו · החליף את https://github.com/yosefbazz-lang/research-hub/issues/1#issuecomment-8270585133 · נטו PR פתוחים במאגר: בתחילה 2, נסגרו 2, נפתחו 0, כעת 0'

REAL_BODY_SHA256 = {
    8269183672: '6897f2c37daaf454f1fa1b9194dfbbd6774c55cc2e492f0a19facab22dbbf143',
    8269215905: 'bf7f3b7aa04543cae6edbc27129ef4bcaaf65b8aa046f23816be52b68e4bd556',
    8269223998: '0cd166c73950789e4fcd31bb6137e46fe7e925f7ea4459a982ab34a52c35c9ae',
    8269251903: '109427071ca6c071652830a356d72ee71931376412f185549b72528c760a2f49',
    8276239665: '3d8c0e2d1a9de9951e86ae6755456a9a10f0621b3aa3df6e36a9c54be58ddcc1',
}

FULL_POINTER = (
    "מצביע דיווח אחרון: research-hub #1 · 2027-01-01 09:51 Asia/Jerusalem"
    " · תגובה זו · החליף את "
    "https://github.com/yosefbazz-lang/research-hub/issues/1"
    "#issuecomment-8276239665"
    " · נטו: בתחילה 2, נסגרו 2, נפתחו 0, כעת 0")
SHORT_POINTER = ("מצביע דיווח אחרון: תגובה זו. "
                 "ספירת נטו באצווה זו: 0 נפתחו, 0 נסגרו.")
OPENING = "מאת: צוות Omega | דיווח | TEST-KEY-001"
LINK = ("https://github.com/yosefbazz-lang/research-hub/issues/1"
        "#issuecomment-8269183672")


def report(opening=OPENING, body="גוף הדיווח.", pointer=FULL_POINTER):
    parts = [p for p in (opening, body, pointer) if p is not None]
    return "\n\n".join(parts) + "\n"


class TestNegative(unittest.TestCase):
    """N1-N8: each must fail for the recorded reason."""

    def test_n1_real_short_board_8269223998(self):
        self.assertEqual(
            check_report(BODY_8269223998),
            ["חסרה שורת פתיחה", "חסר מצביע דיווח אחרון",
             "מצביע בלי ספירת נטו"])

    def test_n2_real_oh02_close_8269215905(self):
        self.assertEqual(
            check_report(BODY_8269215905),
            ["חסרה שורת פתיחה", "חסר מצביע דיווח אחרון",
             "מצביע בלי ספירת נטו"])

    def test_n3_no_author_line(self):
        self.assertEqual(check_report(report(opening=None)),
                         ["חסרה שורת פתיחה"])

    def test_n4_key_buried_mid_paragraph(self):
        text = report(
            opening="מאת: צוות Omega",
            body="בפסקה זו מוזכר TEST-KEY-001 באמצע, בלי מפתח בפתיחה.")
        self.assertEqual(check_report(text), ["חסרה שורת פתיחה"])

    def test_n5_pointer_without_link_or_self(self):
        # A link elsewhere in the body must not satisfy the pointer.
        text = report(
            body=f"ראיה קודמת: {LINK}",
            pointer=("מצביע דיווח אחרון: research-hub #1"
                     " · נטו: בתחילה 1, נסגרו 0, נפתחו 0, כעת 1"))
        self.assertEqual(check_report(text),
                         ["מצביע בלי קישור ובלי 'תגובה זו'"])

    def test_n6_pointer_with_link_without_net(self):
        text = report(pointer=f"מצביע דיווח אחרון: {LINK}")
        self.assertEqual(check_report(text), ["מצביע בלי ספירת נטו"])

    def test_n7_closed_row_without_closing_evidence(self):
        row = {"state": "נסגר", "owner": "צוות Omega", "pointer": LINK}
        self.assertEqual(check_row(row), ["'נסגר' בלי ראית סגירה"])

    def test_n8_row_without_owner(self):
        row = {"state": "פתוח", "owner": "", "pointer": LINK}
        self.assertEqual(check_row(row), ["חסר בעלים"])


class TestPositive(unittest.TestCase):
    """P1-P4: each must pass with no errors."""

    def test_p1_real_oh07_assign_and_start(self):
        self.assertEqual(check_report(BODY_8269183672), [])
        self.assertEqual(check_report(BODY_8269251903), [])

    def test_p2_real_pointer_8276239665_net_regression(self):
        # The pre-fix NET_FULL from BOARDS-INDEX section 7 rejects the
        # live pointer wording; the relaxed regex accepts it.
        old_net_full = re.compile(
            r"נטו:.*?בתחילה\s*\d+.*?נסגרו\s*\d+"
            r".*?נפתחו\s*\d+.*?כעת\s*\d+", re.S)
        self.assertIsNone(old_net_full.search(BODY_8276239665))
        self.assertIsNotNone(NET_FULL.search(BODY_8276239665))
        self.assertEqual(check_report(BODY_8276239665), [])

    def test_p3_ack_bracket_second_form(self):
        text = ("מאת: צוות Omega\n"
                "[FAIL-X-001 · כשל · פתוח]\n\n"
                "גוף הדיווח.\n\n" + FULL_POINTER + "\n")
        self.assertEqual(check_report(text), [])

    def test_p4_live_short_form(self):
        text = report(pointer=SHORT_POINTER)
        self.assertEqual(check_report(text), [])


class TestOriginalSection7(unittest.TestCase):
    """T1-T8: the original BOARDS-INDEX section-7 cases, 8/8."""

    def test_t1_full_valid_report(self):
        self.assertEqual(check_report(report()), [])

    def test_t2_report_without_opening(self):
        self.assertIn("חסרה שורת פתיחה",
                      check_report(report(opening="דיווח בלי מאת")))

    def test_t3_pointer_without_link_or_self(self):
        text = report(pointer="מצביע דיווח אחרון: research-hub #1"
                              " · נטו: בתחילה 1, נסגרו 0, נפתחו 0, כעת 1")
        self.assertIn("מצביע בלי קישור ובלי 'תגובה זו'",
                      check_report(text))

    def test_t4_report_without_net(self):
        text = report(pointer="מצביע דיווח אחרון: תגובה זו.")
        self.assertEqual(check_report(text), ["מצביע בלי ספירת נטו"])

    def test_t5_live_short_form(self):
        self.assertEqual(check_report(report(pointer=SHORT_POINTER)), [])

    def test_t6_closed_row_without_evidence(self):
        row = {"state": "נסגר", "owner": "צוות Omega", "pointer": LINK}
        self.assertIn("'נסגר' בלי ראית סגירה", check_row(row))

    def test_t7_row_without_owner(self):
        row = {"state": "פתוח", "owner": None, "pointer": LINK}
        self.assertIn("חסר בעלים", check_row(row))

    def test_t8_valid_row(self):
        row = {"state": "פתוח", "owner": "צוות Omega", "pointer": LINK}
        self.assertEqual(check_row(row), [])


class TestEdgeCases(unittest.TestCase):
    """E1-E4: tightened rules must not be stitchable or bypassable."""

    def test_e1_net_stitched_across_paragraphs_fails(self):
        text = report(
            body="נטו: בתחילה 3 בלבד בפסקה זו.",
            pointer=("מצביע דיווח אחרון: תגובה זו.\n\n"
                     "נסגרו 1, נפתחו 0, כעת 2"))
        self.assertEqual(check_report(text), ["מצביע בלי ספירת נטו"])

    def test_e2_net_wrong_field_order_fails(self):
        text = report(pointer=(
            "מצביע דיווח אחרון: תגובה זו · נטו: בתחילה 2, נפתחו 0,"
            " נסגרו 2, כעת 0"))
        self.assertEqual(check_report(text), ["מצביע בלי ספירת נטו"])

    def test_e3_dash_bold_opening_fails_in_isolation(self):
        text = report(
            opening="מאת: OpenHands (סוכן AI, בשם הבעלים)"
                    " — דיווח סיום · פתק **OH-02**",
            pointer=SHORT_POINTER)
        self.assertEqual(check_report(text), ["חסרה שורת פתיחה"])

    def test_e4_pipe_opening_empty_segment_fails(self):
        text = report(opening="מאת: צוות Omega |  | TEST-KEY-001",
                      pointer=SHORT_POINTER)
        self.assertEqual(check_report(text), ["חסרה שורת פתיחה"])


class TestReviewerDecisions0958(unittest.TestCase):
    """D1-D17: pointer stays one line; ACK author line stays clean."""

    # --- decision 1: one pointer line, no two-line block ---
    def test_d1_pointer_split_link_to_next_line_fails(self):
        text = report(pointer=(
            "מצביע דיווח אחרון: research-hub #1"
            " · נטו: בתחילה 2, נסגרו 2, נפתחו 0, כעת 0\nתגובה זו"))
        self.assertEqual(
            check_report(text),
            ["מצביע בלי קישור ובלי 'תגובה זו'"])

    def test_d2_pointer_split_net_to_next_line_fails(self):
        for pointer in (
                "מצביע דיווח אחרון: תגובה זו\n"
                "נטו: בתחילה 2, נסגרו 2, נפתחו 0, כעת 0",
                "מצביע דיווח אחרון: תגובה זו.\n"
                "ספירת נטו באצווה זו: 0 נפתחו, 0 נסגרו."):
            self.assertEqual(check_report(report(pointer=pointer)),
                             ["מצביע בלי ספירת נטו"], pointer)

    def test_d3_two_pointer_lines_cannot_stitch(self):
        text = report(pointer=(
            "מצביע דיווח אחרון: תגובה זו\n"
            "מצביע דיווח אחרון: research-hub #1"
            " · נטו: בתחילה 2, נסגרו 2, נפתחו 0, כעת 0"))
        self.assertEqual(check_report(text),
                         ["יותר ממצביע דיווח אחרון אחד"])

    def test_d4_two_valid_pointers_fail(self):
        text = report(pointer=FULL_POINTER + "\n"
                      "מצביע דיווח אחרון: תגובה זו"
                      " · נטו: בתחילה 5, נסגרו 0, נפתחו 0, כעת 5")
        self.assertEqual(check_report(text),
                         ["יותר ממצביע דיווח אחרון אחד"])

    def test_d5_quoted_or_fenced_pointer_does_not_count(self):
        for pointer in ("> " + FULL_POINTER,
                        "```\n" + FULL_POINTER + "\n```",
                        "נאמר " + FULL_POINTER):
            self.assertEqual(
                check_report(report(pointer=pointer)),
                ["חסר מצביע דיווח אחרון", "מצביע בלי ספירת נטו"],
                pointer)

    def test_d6_list_and_numbered_pointer_pass(self):
        # Real bodies 8269183672 / 8269251903 number the pointer line.
        for prefix in ("- ", "4. ", "7. "):
            self.assertEqual(
                check_report(report(pointer=prefix + SHORT_POINTER)),
                [], prefix)

    def test_d7_net_must_balance(self):
        for net in ("בתחילה 2, נסגרו 2, נפתחו 0, כעת 99",
                    "בתחילה 0, נסגרו 5, נפתחו 0, כעת 0"):
            text = report(pointer=(
                "מצביע דיווח אחרון: תגובה זו · נטו: " + net))
            self.assertEqual(check_report(text),
                             ["ספירת נטו לא מתאזנת"], net)

    # --- decision 2: ACK author line is the author only ---
    def _ack(self, author_line, key_line="[FAIL-X-001 · כשל · פתוח]"):
        return (author_line + "\n" + key_line
                + "\n\nגוף הדיווח.\n\n" + FULL_POINTER + "\n")

    def test_d8_ack_dash_variants_fail(self):
        for author in ("מאת: צוות Omega — דיווח",
                       "מאת: צוות Omega – דיווח",
                       "מאת: צוות Omega - דיווח",
                       "מאת: צוות Omega · דיווח"):
            self.assertEqual(check_report(self._ack(author)),
                             ["חסרה שורת פתיחה"], author)

    def test_d9_ack_bold_and_heading_author_fail(self):
        for author in ("מאת: **צוות Omega**", "מאת: # צוות Omega"):
            self.assertEqual(check_report(self._ack(author)),
                             ["חסרה שורת פתיחה"], author)

    def test_d10_ack_hyphen_inside_name_passes(self):
        self.assertEqual(
            check_report(self._ack("מאת: yosefbazz-lang")), [])

    def test_d11_ack_parenthetical_attribution_passes(self):
        self.assertEqual(check_report(self._ack(
            "מאת: OpenHands (סוכן AI, בשם הבעלים)")), [])

    def test_d12_ack_blank_line_before_bracket_passes(self):
        text = ("מאת: צוות Omega\n\n[FAIL-X-001 · כשל · פתוח]"
                "\n\nגוף הדיווח.\n\n" + FULL_POINTER + "\n")
        self.assertEqual(check_report(text), [])

    def test_d13_ack_key_needs_three_nonempty_segments(self):
        for key in ("[FAIL-X-001 · פתוח]", "[FAIL-X-001 ·  · ]",
                    "[FAIL-X-001 · כשל · ]"):
            self.assertEqual(
                check_report(self._ack("מאת: צוות Omega", key)),
                ["חסרה שורת פתיחה"], key)

    def test_d14_ack_lowercase_key_fails(self):
        self.assertEqual(check_report(self._ack(
            "מאת: צוות Omega", "[fail-x-001 · כשל · פתוח]")),
            ["חסרה שורת פתיחה"])

    # --- minor hardening, same review ---
    def test_d15_bom_draft_passes_leading_space_fails(self):
        self.assertEqual(check_report("\ufeff" + report()), [])
        self.assertEqual(check_report(" " + report()),
                         ["חסרה שורת פתיחה"])

    def test_d16_pipe_opening_fourth_segment_fails(self):
        text = report(opening="מאת: צוות Omega | דיווח | TEST-001 | עוד",
                      pointer=SHORT_POINTER)
        self.assertEqual(check_report(text), ["חסרה שורת פתיחה"])

    def test_d17_crlf_draft_passes_both_forms(self):
        self.assertEqual(
            check_report(report().replace("\n", "\r\n")), [])
        self.assertEqual(
            check_report(self._ack("מאת: צוות Omega")
                         .replace("\n", "\r\n")), [])


class TestProvenanceAndCli(unittest.TestCase):
    def test_real_body_hashes(self):
        bodies = {8269183672: BODY_8269183672,
                  8269215905: BODY_8269215905,
                  8269223998: BODY_8269223998,
                  8269251903: BODY_8269251903,
                  8276239665: BODY_8276239665}
        for comment_id, body in bodies.items():
            self.assertEqual(
                hashlib.sha256(body.encode("utf-8")).hexdigest(),
                REAL_BODY_SHA256[comment_id], comment_id)

    def _cli(self, *args, stdin=None):
        script = pathlib.Path(__file__).resolve().parent \
            / "repo_order_check.py"
        return subprocess.run(
            [sys.executable, str(script), *args],
            input=stdin, capture_output=True, text=True, timeout=30)

    def test_cli_pass_fail_stdin_and_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = pathlib.Path(tmp) / "good.md"
            good.write_text(report(), encoding="utf-8")
            bad = pathlib.Path(tmp) / "bad.md"
            bad.write_text(BODY_8269223998, encoding="utf-8")
            self.assertEqual(self._cli(str(good)).returncode, 0)
            failed = self._cli(str(bad))
            self.assertEqual(failed.returncode, 1)
            self.assertIn("חסרה שורת פתיחה", failed.stdout)
            self.assertEqual(
                self._cli("-", stdin=report()).returncode, 0)
            self.assertEqual(
                self._cli(str(pathlib.Path(tmp) / "missing.md"))
                .returncode, 2)
            self.assertEqual(self._cli().returncode, 2)

    def test_cli_row_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            row_file = pathlib.Path(tmp) / "row.json"
            row_file.write_text(json.dumps(
                {"state": "נסגר", "owner": "צוות Omega",
                 "pointer": LINK}, ensure_ascii=False),
                encoding="utf-8")
            result = self._cli("--row", str(row_file))
            self.assertEqual(result.returncode, 1)
            self.assertIn("ראית סגירה", result.stdout)


if __name__ == "__main__":
    unittest.main()
