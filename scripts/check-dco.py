#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check Developer Certificate of Origin sign-offs (CONTRIBUTING section 11).

The PR author signs the whole pull request in the body's final trailer block.
The workflow supplies the account ID and login from pull_request.user. A push
or edit by another user must not transfer authorship to the event sender.

* The author may use a registered e-mail or their ID-based GitHub noreply
  address. Neither a reviewer nor a commit author can sign in their place.
  The address check cannot identify who edited the body. Squash merges
  must retain the body so the sign-off also reaches main.
* Commits on a pull request from a fork, merge commits included, must carry a
  `Signed-off-by` trailer whose e-mail matches the commit author.  That is
  the outside contributor's own DCO confirmation.  Commits on a branch of this
  repository need no per-commit sign-off. The body sign-off covers them
  regardless of commit authorship.

`push` mode keeps the fallback check: every first-parent commit pushed to
`main` must carry at least one `Signed-off-by` trailer, starting with the
first commit whose parent already contains this script (the adoption point).
Earlier history is not rewritten and is out of scope.

Both the body and commit messages go through the same
`git interpret-trailers --parse`: a line containing only `---` starts the
patch section, so anything after it is not a trailer, and CRLF is normalised to
LF first so the same text is judged the same way.  GitHub appends co-authors
to the squash message it builds from the body in two shapes: when the pull
request's commits had several authors, a `---------` separator and one
`Co-authored-by` line per author; when a commit message carried its own
`Co-authored-by` trailer, one paragraph of `Co-authored-by` lines right after
the body, with no separator.  Those exact suffixes are stripped before
parsing, so the sign-off written above them is read as the last trailer
paragraph again.

The target branch supplies both the checker and the e-mail alias table
in .github/dco-maintainers.txt. The checker reads PR commits as data.
Changes to the calling pull_request workflow itself require human review.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

SCRIPT = "scripts/check-dco.py"
ALIASES = ".github/dco-maintainers.txt"
IDENTITY = re.compile(r"(?P<name>[^<>]+?)\s*<(?P<email>[^<>\s]+@[^<>\s]+)>")
SEPARATOR = "-" * 9
DASHES = re.compile(r"^\s*-+\s*$")
COAUTHOR = re.compile(r"^Co-authored-by:\s*(?P<name>.+?)\s*<(?P<email>[^<>\s]+@[^<>\s]+)>$")
ACCOUNT_ID = re.compile(r"[1-9][0-9]*")
LOGIN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]*")
NOREPLY = "@users.noreply.github.com"
REPO = "."
ZERO = "0" * 40


def git(*args, check=True, stdin=None):
    result = subprocess.run(["git", "-C", REPO, *args], capture_output=True, text=True, input=stdin)
    if check and result.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result


def _coauthor_start(lines):
    """Index of the first `Co-authored-by` line among those ending the text, or None."""
    end = len(lines)
    while end and not lines[end - 1].strip():
        end -= 1
    first = end
    while first and COAUTHOR.match(lines[first - 1]):
        first -= 1
    return None if first == end else first


def _without_separated_block(lines):
    """Several authors: a nine-dash separator paragraph, then the co-author lines."""
    first = _coauthor_start(lines)
    if first is None or first < 3 or lines[first - 1].strip() or lines[first - 2] != SEPARATOR:
        return None
    if lines[first - 3].strip():
        # GitHub writes the separator as its own paragraph; anywhere else the
        # line is ordinary body text and keeps its current meaning.
        return None
    return lines[:first - 2]


def _without_plain_paragraph(lines):
    """Commit trailers: one paragraph of co-author lines straight after the body."""
    first = _coauthor_start(lines)
    if first is None or first < 2 or lines[first - 1].strip() or not lines[first - 2].strip():
        return None
    start = first - 2
    while start and lines[start - 1].strip():
        start -= 1
    if any(DASHES.match(line) for line in lines[start:first - 1]):
        # A dash line in the paragraph above keeps the verdict it had before,
        # so a mistyped or glued separator is never read as this shape.
        return None
    return lines[:first - 1]


def without_coauthor_suffix(text):
    """The text minus the co-author block GitHub appends to a squash message.

    GitHub adds co-authors to the message it builds from the body in two
    shapes, and both move the body sign-off out of the last paragraph, which is
    the only one `git interpret-trailers --parse` reads:

    * a pull request whose commits have more than one author gets a line of
      exactly nine dashes, a blank line, then one `Co-authored-by: name
      <e-mail>` line per co-author;
    * a commit message that carries its own `Co-authored-by` trailer makes
      GitHub add one paragraph of `Co-authored-by` lines, separated from the
      body by exactly one blank line and with no dash line.

    Only those shapes are stripped, the separated one first.  A separator of
    any other length, a missing blank line on either side of the separator, a
    dash line in the paragraph just above a plain co-author paragraph, two
    blank lines before it, or a line inside the suffix that is not a
    `Co-authored-by` trailer all leave the text unchanged, so every other use
    of a dash line keeps the verdict it had before.
    """
    lines = text.replace("\r\n", "\n").split("\n")
    changed = False
    for strip in (_without_separated_block, _without_plain_paragraph):
        shorter = strip(lines)
        if shorter is not None:
            lines, changed = shorter, True
    body = "\n".join(lines)
    return body if changed and body.strip() else text


def trailers(text):
    """Signed-off-by identities in the text's trailer block, as (name, e-mail)."""
    # Trailer parsing does not read a repository, so this never consults the
    # pull request's Git configuration; CRLF becomes LF so both line endings
    # reach git as the same bytes, and the co-author suffix is dropped first so
    # the sign-off above it is still the last trailer paragraph.  The body and
    # the commit checks both call this function, so they judge a text alike.
    result = subprocess.run(["git", "interpret-trailers", "--parse"],
                            capture_output=True, text=True,
                            input=without_coauthor_suffix(text.replace("\r\n", "\n")))
    if result.returncode != 0:
        raise SystemExit(f"git interpret-trailers --parse failed: {result.stderr.strip()}")
    identities = []
    for line in result.stdout.split("\n"):
        key, _, value = line.partition(":")
        if key == "Signed-off-by":
            match = IDENTITY.fullmatch(value.strip())
            if match:
                identities.append((match["name"], match["email"].lower()))
    return identities


def signoffs(commit):
    """E-mails in Signed-off-by trailers; lines elsewhere in the body are ignored."""
    return [email for _, email in trailers(git("show", "-s", "--format=%B", commit).stdout)]


def author_email(commit):
    return git("show", "-s", "--format=%ae", commit).stdout.strip().lower()


def adopted(commit):
    """True when the commit's first parent already contains this script."""
    parents = git("show", "-s", "--format=%P", commit).stdout.split()
    if not parents:
        return False
    return git("cat-file", "-e", f"{parents[0]}:{SCRIPT}", check=False).returncode == 0


def load_aliases():
    """Only the target checkout can bind an ordinary e-mail to a GitHub account."""
    path = Path(__file__).resolve().parent.parent / ALIASES
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise SystemExit(f"cannot read the sign-off list {ALIASES}: {error.strerror}")
    owners = {}
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        where = f"{ALIASES}:{number}"
        role, _, rest = line.partition(" ")
        if role != "signoff":
            raise SystemExit(f"{where}: unknown role {role!r}; expected signoff")
        account, _, identity = rest.strip().partition(" ")
        match = IDENTITY.fullmatch(identity.strip())
        if not ACCOUNT_ID.fullmatch(account) or not match:
            raise SystemExit(f"{where}: expected 'account-id name <e-mail>' after the role")
        email = match.group("email").lower()
        if email.endswith(NOREPLY):
            raise SystemExit(f"{where}: GitHub noreply addresses are derived from the PR author")
        if email in owners:
            raise SystemExit(f"{where}: duplicate sign-off e-mail")
        owners[email] = account
    return owners


def check_body(body, account, login, aliases):
    if not ACCOUNT_ID.fullmatch(account) or not LOGIN.fullmatch(login):
        print("FAIL: missing or invalid PR author ID or login (pull_request.user)")
        return False
    if not body.strip():
        print('FAIL: the pull request body is empty; the PR author adds '
              '"Signed-off-by: <name> <e-mail>" as its last paragraph (CONTRIBUTING section 11)')
        return False
    identities = trailers(body)
    if not identities:
        hint = ""
        if any(line.strip() == "---" for line in body.replace("\r\n", "\n").splitlines()):
            hint = ('; a line containing only "---" starts the patch section, so a sign-off '
                    "below it is read as patch and ignored")
        print("FAIL: the pull request body has no Signed-off-by trailer in its last paragraph; "
              'add "Signed-off-by: <name> <e-mail>" as a standalone final paragraph '
              "(CONTRIBUTING section 11)" + hint)
        return False
    noreply = f"{account}+{login.lower()}{NOREPLY}"
    for name, email in identities:
        if email == noreply or aliases.get(email) == account:
            print(f"PASS: the pull request body is signed off by {name} <{email}> for @{login}")
            return True
    print(f"FAIL: the sign-off does not match PR author @{login}. "
          f"Use the author's registered e-mail or {noreply} (CONTRIBUTING section 11).")
    return False


def check_commits(base, head, fork):
    """Fork pull requests sign every commit; repository branches do not.

    The body sign-off is the DCO confirmation for the whole pull request, so a
    branch of this repository needs no per-commit trailer from any author.  A
    fork commit is the outside contributor's own confirmation and keeps the
    per-commit rule, merge commits included.
    """
    if not fork:
        print("PASS: same-repository pull request; the body sign-off covers its commits")
        return True
    commits = git("rev-list", f"{base}..{head}").stdout.split()
    failures = []
    for commit in commits:
        author = author_email(commit)
        if author not in signoffs(commit):
            failures.append((commit, author))
    for commit, author in failures:
        print(f"FAIL: {commit[:12]} is authored by {author} and has no Signed-off-by trailer "
              "matching that author (use git commit -s)")
    if failures:
        return False
    print(f"PASS: {len(commits)} fork commit(s) signed off by their authors")
    return True


def check_pr(base, head, fork, body, account, login):
    body_ok = check_body(body, account, login, load_aliases())
    commits_ok = check_commits(base, head, fork)
    return 0 if body_ok and commits_ok else 1


def check_push(before, after):
    if before == ZERO:
        commits = [after]
    else:
        commits = git("rev-list", "--first-parent", f"{before}..{after}").stdout.split()
    checked = 0
    failures = []
    for commit in commits:
        if not adopted(commit):
            continue
        checked += 1
        if not signoffs(commit):
            failures.append(commit)
    for commit in failures:
        print(f"FAIL: {commit[:12]} on main has no Signed-off-by trailer; the signer adds it to "
              "the pull request body (CONTRIBUTING section 11)")
    if failures:
        return 1
    print(f"PASS: {checked} commit(s) after the DCO adoption point carry a sign-off")
    return 0


def main(argv=None):
    global REPO
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=".", help="Git repository holding the commits to check")
    sub = parser.add_subparsers(dest="mode", required=True)
    pr = sub.add_parser("pr")
    pr.add_argument("--base", required=True)
    pr.add_argument("--head", required=True)
    pr.add_argument("--fork", choices=["true", "false"], required=True)
    pr.add_argument("--body-env", required=True, metavar="NAME",
                    help="environment variable that carries the untrusted pull request body")
    push = sub.add_parser("push")
    push.add_argument("--before", required=True)
    push.add_argument("--after", required=True)
    args = parser.parse_args(argv)
    REPO = args.repo
    if args.mode == "pr":
        # A missing variable is an empty body, which fails closed.
        body = os.environ.get(args.body_env, "")
        return check_pr(args.base, args.head, args.fork == "true", body,
                        os.environ.get("PR_AUTHOR_ID", ""), os.environ.get("PR_AUTHOR_LOGIN", ""))
    return check_push(args.before, args.after)


if __name__ == "__main__":
    sys.exit(main())
