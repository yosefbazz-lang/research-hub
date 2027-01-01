#!/usr/bin/env python3
"""CI for research-hub without a GitHub Actions workflow and without a schedule.

Runs three checks against a clean checkout of one exact commit and, with
``--report``, publishes the result to GitHub as a commit status.

Checks:
  syntax  - compile every tracked ``*.py`` file
  tests   - unittest discovery over ``tools/test_*.py`` (0 tests is a failure)
  secrets - high-confidence secret patterns in tracked files (public-repo rule)

Why commit statuses and not check runs: a check run needs a GitHub App token
with ``checks: write``; a commit status needs only commit-statuses write, so
this mechanism runs with no ``workflows`` permission and writes no workflow
file. Nothing here is scheduled: it runs only when a person or an agent
invokes it.

Guards: ``--report`` requires ``--sha``, and the runner refuses to report
unless the checkout's HEAD equals that SHA and its working tree is clean, so a
status can never describe a different commit than the one it is attached to.
Missing token, failed API call or a crashing check yields an explicit error,
never a silent green.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

CONTEXT = "ci/external-runner"
DEFAULT_REPO = "yosefbazz-lang/research-hub"
DESCRIPTION_LIMIT = 140

SECRET_PATTERNS = (
    ("private-key-block",
     re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("github-fine-grained-pat",
     re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("assigned-secret", re.compile(
        r"(?i)\b(?:password|passwd|secret|api[_-]?key|token)"
        r"\s*[:=]\s*['\"]?[A-Za-z0-9/+_-]{16,}['\"]?")),
)


def git(root, *args):
    result = subprocess.run(["git", "-C", root, *args],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: "
                           f"{result.stderr.strip()}")
    return result.stdout.strip()


def tracked_files(root):
    raw = subprocess.run(["git", "-C", root, "ls-files", "-z"],
                         capture_output=True, check=True).stdout
    return [p for p in raw.decode("utf-8").split("\0") if p]


def verify_head(root, expected_sha):
    """Return HEAD only if it is exactly expected_sha with a clean tree."""
    if not expected_sha:
        raise ValueError("--sha is required for --report: a status must name "
                         "the exact commit it describes")
    head = git(root, "rev-parse", "HEAD")
    if head != expected_sha:
        raise ValueError(f"HEAD is {head}, not the requested {expected_sha}; "
                         "refusing to report on a different commit")
    dirty = git(root, "status", "--porcelain")
    if dirty:
        raise ValueError("working tree is not clean; refusing to report a "
                         f"result that does not match the commit:\n{dirty}")
    return head


def check_syntax(root, files):
    """Compile in process: no subprocess, and no __pycache__ to dirty the tree."""
    python_files = [f for f in files if f.endswith(".py")]
    failures = []
    for name in python_files:
        try:
            with open(os.path.join(root, name), "rb") as handle:
                compile(handle.read(), name, "exec")
        except SyntaxError as error:
            failures.append({"file": name,
                             "error": f"line {error.lineno}: {error.msg}"})
        except (OSError, ValueError) as error:
            failures.append({"file": name, "error": str(error)})
    return {"name": "syntax", "ok": not failures,
            "compiled": len(python_files), "failures": failures}


def check_tests(root):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", "tools", "-p", "test_*.py"],
        cwd=root, capture_output=True, text=True, env=env)
    match = re.search(r"Ran (\d+) tests?", result.stderr)
    ran = int(match.group(1)) if match else 0
    ok = result.returncode == 0 and ran > 0
    tail = [line for line in result.stderr.strip().splitlines() if line]
    if ok:
        reason = ""
    elif ran == 0:
        reason = "no tests discovered (0 is not green)"
    else:
        reason = tail[-1] if tail else "unittest failed"
    return {"name": "tests", "ok": ok, "ran": ran,
            "reason": reason, "output": tail[-12:]}


def check_secrets(root, files):
    findings = []
    for name in files:
        try:
            with open(os.path.join(root, name), "rb") as handle:
                data = handle.read()
        except OSError:
            continue
        if b"\0" in data[:1024]:
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        for pattern_name, pattern in SECRET_PATTERNS:
            for match in pattern.finditer(text):
                findings.append({
                    "file": name,
                    "line": text.count("\n", 0, match.start()) + 1,
                    "pattern": pattern_name,
                })
    return {"name": "secrets", "ok": not findings,
            "scanned": len(files), "findings": findings}


def run_checks(root):
    files = tracked_files(root)
    checks = {
        "syntax": check_syntax(root, files),
        "tests": check_tests(root),
        "secrets": check_secrets(root, files),
    }
    return {"sha": git(root, "rev-parse", "HEAD"),
            "files": len(files), "checks": checks,
            "ok": all(c["ok"] for c in checks.values())}


def describe(summary):
    tests = summary["checks"]["tests"]
    syntax = summary["checks"]["syntax"]
    secrets = summary["checks"]["secrets"]
    text = (f"tests {tests['ran']} {'ok' if tests['ok'] else 'FAIL'}, "
            f"syntax {syntax['compiled']} "
            f"{'ok' if syntax['ok'] else 'FAIL'}, "
            f"secrets {secrets['scanned']} scanned "
            f"{'ok' if secrets['ok'] else 'FAIL'}")
    return text[:DESCRIPTION_LIMIT]


def build_payload(summary, target_url=None, state=None):
    payload = {
        "state": state or ("success" if summary["ok"] else "failure"),
        "context": CONTEXT,
        "description": describe(summary),
    }
    if target_url:
        payload["target_url"] = target_url
    return payload


def default_transport(url, body, token):
    request = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Authorization": f"Bearer {token}",
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json",
                 "User-Agent": "research-hub-ci-runner"})
    try:
        with urllib.request.urlopen(request) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:400]
        raise RuntimeError(f"status API returned HTTP {error.code}: {detail}")


def post_status(repo, sha, payload, transport=None):
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("GITHUB_TOKEN is not set: cannot report a status, "
                           "and a result that is not reported is not CI")
    url = f"https://api.github.com/repos/{repo}/statuses/{sha}"
    body = json.dumps(payload).encode("utf-8")
    return (transport or default_transport)(url, body, token)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".",
                        help="checkout to test (default: current directory)")
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--sha", help="exact commit the status must describe")
    parser.add_argument("--report", action="store_true",
                        help="publish the result as a commit status")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the status payload instead of posting it")
    parser.add_argument("--target-url", help="log URL for the status detail")
    parser.add_argument("--json-out", help="write the summary JSON here")
    args = parser.parse_args(argv)

    root = os.path.abspath(args.root)
    if args.report:
        try:
            verify_head(root, args.sha)
        except (ValueError, RuntimeError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2

    try:
        summary = run_checks(root)
    except Exception as error:  # a crashing check is an error, not a pass
        print(f"error: checks crashed: {error}", file=sys.stderr)
        return 3

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as handle:
            json.dump(summary, handle, ensure_ascii=False, indent=2)

    if not (args.report or args.dry_run):
        return 0 if summary["ok"] else 1

    payload = build_payload(summary, args.target_url)
    if args.dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if summary["ok"] else 1
    try:
        posted = post_status(args.repo, args.sha, payload)
    except RuntimeError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"reported {posted.get('state')} {posted.get('context')} "
          f"on {posted.get('sha')} (id {posted.get('id')})")
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
