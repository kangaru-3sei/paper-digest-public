#!/usr/bin/env python3
"""Post digests/YYYYMMDD.md files as GitHub Issues (run inside GitHub Actions).

- push event: every digest file *added* between BEFORE and HEAD
- workflow_dispatch: the one digest named by INPUT_DATE (posted even if one exists)
A digest whose date already has an issue (label "digest") is skipped on push,
so re-running the daily task the same day never creates a second issue.
"""
import json
import os
import re
import subprocess
import sys

LABEL = "digest"
BODY_LIMIT = 60000  # GitHub's issue body limit is 65536 characters


def run(*args, check=True):
    return subprocess.run(args, check=check, capture_output=True, text=True).stdout


def added_digests():
    before = os.environ.get("BEFORE", "")
    ok = before and not set(before) <= {"0"} and \
        subprocess.run(["git", "cat-file", "-e", before + "^{commit}"]).returncode == 0
    if not ok:
        before = run("git", "rev-parse", "HEAD~1").strip()
    out = run("git", "diff", "--name-only", "--diff-filter=A", before, "HEAD", "--", "digests/")
    return sorted(p for p in out.split() if re.fullmatch(r"digests/\d{8}\.md", p))


def issue_exists(date):
    out = run("gh", "issue", "list", "--label", LABEL, "--state", "all", "--limit", "50",
              "--search", '"論文速報 %s" in:title' % date, "--json", "title")
    return any(i["title"].startswith("論文速報 %s" % date) for i in json.loads(out or "[]"))


def post(path, force):
    name = os.path.basename(path)[:-3]
    date = "%s-%s-%s" % (name[:4], name[4:6], name[6:8])
    if not force and issue_exists(date):
        print("skip %s: an issue for this date already exists" % name)
        return
    with open(path, encoding="utf-8") as fh:
        first, _, rest = fh.read().partition("\n")
    headline = re.sub(r"^#+\s*", "", first).strip()
    title = ("論文速報 %s: %s" % (date, headline))[:240]
    body = rest.strip()
    if len(body) > BODY_LIMIT:
        body = body[:BODY_LIMIT] + "\n\n…(長いため以降を省略。全文はリポジトリの %s)" % path
    users = [u.lstrip("@") for u in re.split(r"[,\s]+", os.environ.get("NOTIFY_USERS", "")) if u.strip()]
    users = [u for u in users if re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", u)]
    if users:
        body += "\n\n---\n通知: " + " ".join("@" + u for u in users)
    tmp = os.path.join(os.environ.get("RUNNER_TEMP", "/tmp"), "digest_body.md")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(body + "\n")
    url = run("gh", "issue", "create", "--title", title, "--label", LABEL, "--body-file", tmp).strip()
    print("posted %s -> %s" % (name, url))


def main():
    run("gh", "label", "create", LABEL, "--color", "FFE600",
        "--description", "論文速報(自動投稿)", "--force")
    date = (os.environ.get("INPUT_DATE") or "").strip()
    if date:
        if not re.fullmatch(r"\d{8}", date):
            sys.exit("date must be YYYYMMDD")
        path = "digests/%s.md" % date
        if not os.path.exists(path):
            sys.exit("%s not found" % path)
        post(path, force=True)
        return
    files = added_digests()
    if not files:
        print("no new digest files in this push")
    for path in files:
        post(path, force=False)


if __name__ == "__main__":
    main()
