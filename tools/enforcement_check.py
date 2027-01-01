#!/usr/bin/env python3
"""External model-agnostic enforcement checker (SIDE-ENFORCE-TOKEN-001).

Flags CURRENT open violations:
- ownership without evidence for >10 minutes (per owner),
- verdict/blocked heading with no next ownership by the SAME owner
  within 5 minutes (a late ownership does not silently clear the stop;
  it is flagged once as NO-STOP-LATE until a violation record for it
  exists on the board),
- builder == reviewer in the header line (last 24h).

Exact headings only: ``## (בעלות הבאה|בעלות|ראיה|פסק|חסם)[: ] ID``
with nothing after the ID. Legacy headings (ראית/פסיקת/פסיקה/תוצאה)
and combined headings do not count and do not clear anything.
Evidence/verdict/blocker headings clear only the ID named in the
exact heading, never an ID mentioned in the body.

Writers are filtered by GitHub login (yosefbazz-lang,
yosefbazz-crm-reviewer, github-actions[bot]); a foreign login is
discarded before processing. yosefbazz-lang is shared by all models,
so the מאת signature (Delta/Gamma/Alpha/Beta/Claude/OpenHands/
Enforcement) is the internal identity; an unknown signature is
discarded. Dedupe keys count only from a github-actions[bot]
comment signed Enforcement.

On scheduled runs (GITHUB_EVENT_NAME=schedule) with GH_TOKEN, records
each violation once on the board (dedupe key in the comment body).
Recording never clears a still-open violation. On pull_request runs
the board state is advisory only (exit 0 with violations reported).
Local input (file argument) is for tests/debug only, is marked
local in the output, never records violations and is never live
board evidence. Without GH_TOKEN and without local input, or on
API failure, main exits 1 with an explicit error.
--self-test must flag and exit 1.
"""
import json, sys, datetime, re, os, urllib.request

BOARD = "yosefbazz-lang/research-hub/issues/1"
ID = r"[A-Z][A-Z0-9]+(?:-[A-Z0-9]+)+"
HEAD_RE = re.compile(
    r"^## (בעלות הבאה|בעלות|ראיה|פסק|חסם)[: ] (" + ID + r")$", re.M)
AUTHOR_RE = re.compile(r"מאת:\s*(?:צוות\s+)?([A-Za-z]+)")
REVIEWER_RE = re.compile(r"מבקר:\s*([A-Za-z]+)")
ALLOWED_LOGINS = {"yosefbazz-lang", "yosefbazz-crm-reviewer",
                  "github-actions[bot]"}
KNOWN_SIGNATURES = {"Delta", "Gamma", "Alpha", "Beta", "Claude",
                    "OpenHands", "Enforcement", "Omega"}


def _t(c):
    return datetime.datetime.fromisoformat(
        c["created_at"].replace("Z", "+00:00"))


def _author(c):
    m = AUTHOR_RE.search(c["body"][:400])
    return m.group(1) if m else None


def check(items, now):
    """Pure check over board items {body, created_at, login}."""
    accepted = []
    for c in sorted(items, key=lambda x: x["created_at"]):
        if c.get("login") not in ALLOWED_LOGINS:
            continue
        if _author(c) not in KNOWN_SIGNATURES:
            continue
        accepted.append(c)

    own = {}          # id -> (comment, owner)
    own_times = {}    # owner -> [ownership heading times]
    ev = set()        # ids cleared by exact evidence/verdict/blocker
    stops = []        # (kind, comment, owner)
    recorded = set()  # dedupe keys from bot+Enforcement only
    for c in accepted:
        b = c["body"]
        owner = _author(c)
        if c["login"] == "github-actions[bot]" and owner == "Enforcement":
            recorded.update(
                re.findall(r"`((?:NO-EVIDENCE|NO-STOP)[^`]*)`", b))
        ma = AUTHOR_RE.search(b[:400])
        mr = REVIEWER_RE.search(b.split("\n", 1)[0])
        if ma and mr and ma.group(1) == mr.group(1) and \
                (now - _t(c)).total_seconds() <= 86400:
            stops.append(("SELF-REVIEW", c, ma.group(1)))
        for kind, k in HEAD_RE.findall(b):
            if "RULE" in k:
                continue
            if kind in ("בעלות", "בעלות הבאה"):
                own.setdefault(k, (c, owner))
                own_times.setdefault(owner, []).append(_t(c))
            elif kind in ("ראיה", "פסק", "חסם"):
                ev.add(k)
                if kind == "פסק":
                    stops.append(("NO-STOP", c, owner))
                elif kind == "חסם":
                    stops.append(("NO-STOP-BLOCKED", c, owner))
    for o in own_times:
        own_times[o].sort()

    v, keys, owners = [], [], set()
    for k, (c, o) in sorted(own.items()):
        if k not in ev and (now - _t(c)).total_seconds() > 600:
            key = f"NO-EVIDENCE:{k}:{c['created_at']}"
            v.append(f"NO-EVIDENCE {k} owner={o} since={c['created_at']}")
            keys.append(key)
            owners.add(o)

    latest_stop = {}
    for kind, c, o in stops:
        if kind != "SELF-REVIEW":
            latest_stop[o] = (kind, c)
    for kind, c, o in stops:
        if kind != "SELF-REVIEW" and latest_stop.get(o) != (kind, c) and \
                any(x > _t(c) for x in own_times.get(o, [])):
            continue  # historical stop, work resumed; latest is judged
        if kind == "SELF-REVIEW":
            v.append(f"SELF-REVIEW {o} {c['created_at']}")
            keys.append(f"NO-STOP:SELF-REVIEW:{o}:{c['created_at']}")
            owners.add(o)
            continue
        if (now - _t(c)).total_seconds() <= 300 or \
                (now - _t(c)).total_seconds() > 86400:
            continue  # stops judged in last 24h; open ownership any age
        later = [x for x in own_times.get(o, []) if x > _t(c)]
        if later and (later[0] - _t(c)).total_seconds() <= 300:
            continue
        key = f"NO-STOP:{kind}:{o}:{c['created_at']}"
        if later and key in recorded:
            continue  # late stop already recorded and work resumed
        label = "NO-STOP-LATE" if later else kind
        v.append(f"{label} owner={o} after={c['created_at']}")
        keys.append(key)
        owners.add(o)

    return {"violations": v, "keys": keys,
            "new_keys": [k for k in keys if k not in recorded],
            "owners": sorted(owners), "scanned": len(accepted)}


def fetch_board():
    out, page = [], 1
    while True:
        url = (f"https://api.github.com/repos/{BOARD}/comments"
               f"?per_page=100&page={page}")
        req = urllib.request.Request(url, headers={
            "Authorization": "Bearer " + os.environ["GH_TOKEN"],
            "Accept": "application/vnd.github+json",
            "User-Agent": "enforcement-check"})
        batch = json.load(urllib.request.urlopen(req, timeout=30))
        out += [{"body": c["body"], "created_at": c["created_at"],
                 "login": (c.get("user") or {}).get("login")}
                for c in batch]
        if len(batch) < 100:
            return out
        page += 1


def record_violations(keys, owners):
    """Post one deduped violation comment; schedule runs only."""
    if os.environ.get("GITHUB_EVENT_NAME") != "schedule":
        return
    if not os.environ.get("GH_TOKEN") or not keys:
        return
    lines = "\n".join(f"- `{k}`" for k in keys)
    esc = ", ".join(sorted(owners)) or "Gamma, Delta"
    body = ("מאת: Enforcement [אכיפה] · מבקר: Delta\n\n"
            "## NO-STOP-VIOLATION (אוטומטי)\n"
            f"הסלמה לבעלים ולגיבוי: {esc}. מה משחרר: ראיה או בעלות "
            "הבאה של אותו בעלים בלוח.\n" + lines)
    req = urllib.request.Request(
        f"https://api.github.com/repos/{BOARD}/comments",
        data=json.dumps({"body": body}).encode(), method="POST",
        headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"],
                 "Accept": "application/vnd.github+json",
                 "User-Agent": "enforcement-check"})
    urllib.request.urlopen(req, timeout=30)


def main(argv):
    if "--self-test" in argv:
        print(json.dumps({"violations": ["NO-EVIDENCE SELF-TEST"]}))
        return 1
    local = len(argv) > 1
    if local:
        with open(argv[1], encoding="utf-8") as f:
            raw = json.load(f)
    elif os.environ.get("GH_TOKEN"):
        try:
            raw = fetch_board()
        except Exception as e:
            print(json.dumps({"error": f"board API failed: {e}"},
                             ensure_ascii=False), file=sys.stderr)
            return 1
    else:
        print(json.dumps(
            {"error": "no GH_TOKEN and no local input; "
                      "refusing to report a clean board"},
            ensure_ascii=False), file=sys.stderr)
        return 1
    now = datetime.datetime.now(datetime.timezone.utc)
    result = check(raw, now)
    if not local:
        try:
            record_violations(result["new_keys"], result["owners"])
        except Exception as e:  # recording must not mask the verdict
            print(json.dumps({"record_error": str(e)},
                             ensure_ascii=False), file=sys.stderr)
    advisory = os.environ.get("GITHUB_EVENT_NAME") == "pull_request"
    print(json.dumps({"violations": result["violations"],
                      "scanned": result["scanned"],
                      "advisory": advisory, "local": local},
                     ensure_ascii=False))
    return 0 if advisory or not result["violations"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
