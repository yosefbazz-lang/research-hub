#!/usr/bin/env python3
"""REPO-ORDER format checker: opening line, last-report pointer, net count.

Extracted from docs/BOARDS-INDEX.md section 7 (research-hub, main
5544bc9ab26fdfcbc6b2c99d8335f0f4014d3f05) with the three fixes proposed in
the Omega-team prep of 2027-01-01 09:45:

1. Canonical opening is the pipe form ``מאת: <מי> | <סוג> | <מפתח>``.
   The ACK bracket form stays recognised as a second form:
   line 1 ``מאת: <מי>``, line 2 ``[<מפתח> · <סוג> · <מצב>]``.
   Dash / bold / Markdown-heading openings still fail.
2. NET_FULL is relaxed so a qualifier may sit between ``נטו`` and the
   colon (live example: ``נטו PR פתוחים במאגר: בתחילה 2, ...``).
   Field order stays mandatory: בתחילה, נסגרו, נפתחו, כעת.
3. CLI for the pre-write gate:
   ``python3 tools/repo_order_check.py <draft-file>`` prints one error
   per line and exits 1 if there are any, 0 if the draft passes,
   2 on usage / unreadable input. ``-`` reads stdin.
   ``--row <row.json>`` checks one index row (JSON object) instead.

No network, no token, never writes to the repository.

Reviewer decisions of 2027-01-01 09:58 (Omega team, local prep):

1. Pointer tightening KEPT, not widened to a two-line block. Both
   canonical formats in BOARDS-INDEX section 3 are one line, and this
   is a pre-write gate: joining a split pointer costs the writer
   nothing, while a block rule re-opens stitching ambiguity.
   - Exactly one pointer line, anchored at line start (an optional
     list/number prefix is allowed: real bodies use ``4.`` / ``7.``).
     A quoted (``>``), fenced-code or mid-sentence pointer does not
     count -- quote a previous pointer that way if it must be shown.
   - The link / ``תגובה זו`` and the net count must be on that same
     single line; two pointer lines cannot stitch link + net.
   - A full net count must balance: בתחילה - נסגרו + נפתחו == כעת.
2. ACK dash REJECTED. The ACK author line is the author only; a
   spaced separator (``—``, ``–``, ``-``, ``·``), bold, a pipe or a
   heading marker makes it a free-form opening (failure B pattern),
   even with a bracket line after it. A hyphen inside a name
   (``yosefbazz-lang``) and a parenthetical attribution stay valid.
   The bracket line must carry three non-empty segments.
   New writing uses the pipe form anyway; ACK is legacy recognition.
"""
import json
import re
import sys

# Canonical pipe opening: three non-empty segments separated by "|".
# Exactly three segments: a fourth "|" makes the key unparseable.
OPENING_PIPE = re.compile(
    r"^מאת:\s*[^|\s][^|]*\|\s*[^|\s][^|]*\|\s*\S[^|]*$")
# ACK second form, line 1: plain author only. A spaced separator
# (dash / middot), bold markers, a pipe or a heading marker mean the
# writer used a free-form opening, not the ACK form. A hyphen inside
# a name and a parenthetical attribution are still the author.
OPENING_ACK_AUTHOR = re.compile(
    r"^מאת:(?!.*\s[-—–·](?:\s|$))\s*[^\s|*#][^|*]*$")
# ACK second form, line 2: [KEY · type · state], three non-empty parts.
OPENING_ACK_KEY = re.compile(
    r"^\[[A-Z][A-Z0-9-]*\s*·\s*[^·\]\s][^·\]]*?"
    r"·\s*[^·\]\s][^·\]]*\]\s*$")

# Pointer line, anchored: optional list/number prefix (real bodies
# use "4. מצביע..." / "7. מצביע..."), never a quote or mid-sentence.
POINTER = re.compile(
    r"^\s*(?:[-*+]|\d+[.)])?\s*מצביע דיווח אחרון:")
SELF = re.compile(r"תגובה זו")
LINK = re.compile(
    r"https://github\.com/[\w.-]+/[\w.-]+/issues/\d+#issuecomment-\d+")

# Full net count on the pointer line. Qualifier words may precede the
# colon ("נטו PR פתוחים במאגר:"); field order is mandatory.
NET_FULL = re.compile(
    r"נטו[^:\n]{0,40}:"
    r"[^\n]*?בתחילה\s*(\d+)"
    r"[^\n]*?נסגרו\s*(\d+)"
    r"[^\n]*?נפתחו\s*(\d+)"
    r"[^\n]*?כעת\s*(\d+)")
# Short net count, live form: "ספירת נטו באצווה זו: 0 נפתחו, 0 נסגרו."
# The label-first variant ("נפתחו: 0, נסגרו: 0") on the same line is
# also accepted; a net section elsewhere in the body is not.
NET_SHORT = re.compile(
    r"ספירת נטו[^\n]*?(?:"
    r"\d+\s*נפתחו[^\n]*?\d+\s*נסגרו"
    r"|נפתחו[:\s]*\d+[^\n]*?נסגרו[:\s]*\d+)")

STATES = {"פתוח", "חסום", "ממתין לפסק", "ממתין ל-Approve",
          "מוכן למיזוג D-063", "נסגר", "הוחלף", "קבוע/חפיפה"}


def _opening_ok(lines):
    """lines: non-empty lines of the report, in order."""
    if not lines:
        return False
    if OPENING_PIPE.match(lines[0]):
        return True
    return bool(
        len(lines) > 1
        and OPENING_ACK_AUTHOR.match(lines[0])
        and OPENING_ACK_KEY.match(lines[1]))


def _unfenced(lines):
    """Drop fenced-code lines: an example pointer is not a pointer."""
    out, in_fence = [], False
    for line in lines:
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if not in_fence:
            out.append(line)
    return out


def _net_status(line):
    """'ok', 'unbalanced' (full count that does not add up) or None."""
    match = NET_FULL.search(line)
    if match:
        start, closed, opened, now = (int(n) for n in match.groups())
        return "ok" if start - closed + opened == now else "unbalanced"
    return "ok" if NET_SHORT.search(line) else None


def check_report(text):
    """Return a list of format errors for one board report draft."""
    errs = []
    # A BOM is an editor artifact, not a format choice; a leading
    # space still fails (Markdown indent renders as a code block).
    lines = [l for l in text.lstrip("\ufeff").splitlines() if l.strip()]
    if not _opening_ok(lines):
        errs.append("חסרה שורת פתיחה")
    pointer_lines = [l for l in _unfenced(lines) if POINTER.match(l)]
    if not pointer_lines:
        errs.append("חסר מצביע דיווח אחרון")
        errs.append("מצביע בלי ספירת נטו")
        return errs
    if len(pointer_lines) > 1:
        # One pointer only: two lines must not stitch link + net,
        # and two valid pointers must not disagree. Quote a previous
        # pointer with ">" if it has to be shown.
        errs.append("יותר ממצביע דיווח אחרון אחד")
        return errs
    pointer = pointer_lines[0]
    if not (LINK.search(pointer) or SELF.search(pointer)):
        errs.append("מצביע בלי קישור ובלי 'תגובה זו'")
    net = _net_status(pointer)
    if net is None:
        errs.append("מצביע בלי ספירת נטו")
    elif net == "unbalanced":
        errs.append("ספירת נטו לא מתאזנת")
    return errs


def check_row(row):
    """Return a list of format errors for one index row (dict)."""
    errs = []
    if row.get("state") not in STATES:
        errs.append("מצב לא מותר")
    if not row.get("owner"):
        errs.append("חסר בעלים")
    if not LINK.search(row.get("pointer", "")):
        errs.append("מצביע בלי קישור")
    if row.get("state") == "נסגר" and not row.get("closing_evidence"):
        errs.append("'נסגר' בלי ראית סגירה")
    return errs


def main(argv):
    args = argv[1:]
    row_mode = False
    if args[:1] == ["--row"]:
        row_mode = True
        args = args[1:]
    if len(args) != 1:
        print("usage: repo_order_check.py [--row] <file|->",
              file=sys.stderr)
        return 2
    try:
        if args[0] == "-":
            raw = sys.stdin.read()
        else:
            with open(args[0], encoding="utf-8") as f:
                raw = f.read()
    except OSError as e:
        print(f"cannot read {args[0]}: {e}", file=sys.stderr)
        return 2
    if row_mode:
        try:
            row = json.loads(raw)
        except ValueError as e:
            print(f"invalid JSON row: {e}", file=sys.stderr)
            return 2
        if not isinstance(row, dict):
            print("row JSON must be an object", file=sys.stderr)
            return 2
        errs = check_row(row)
    else:
        errs = check_report(raw)
    for err in errs:
        print(err)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
