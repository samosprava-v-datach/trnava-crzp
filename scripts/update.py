"""Update the website: download, build, check, review, publish.

    uv run python scripts/update.py build              download new data, build the site and check it
    uv run python scripts/update.py build --offline    the same with the stored data, after a decision
    uv run python scripts/update.py approve CODE ...   publish these records
    uv run python scripts/update.py withhold CODE ...  keep the details of these records hidden
    uv run python scripts/update.py publish            put the checked site online and compare it

Nothing goes online before `publish`. The README explains the review in between.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)  # the data folder is relative to the repository

from trnava import city, crz, importer, privacy, registers, site  # noqa: E402
from trnava.normalise import REDACTED  # noqa: E402

NAME = "trnava-crzp"
REMOTE = f"https://github.com/samosprava-v-datach/{NAME}.git"
LIVE = f"https://samosprava-v-datach.github.io/{NAME}/"
DATA, SITE = importer.DATA, ROOT / "site"
DECISIONS, REVIEW = DATA / "reviewed.txt", DATA / "review.txt"
PAGES = DATA / "pages.git"


def git(*args: str, **options) -> str:
    done = subprocess.run(["git", *args], capture_output=True, encoding="utf-8", **options)
    if done.returncode:
        raise SystemExit(f"git {args[0]} failed: {done.stderr.strip()}")
    return done.stdout.strip()


def pages(*args: str, **options) -> str:
    """Git in the repository that holds only the generated site."""
    return git(f"--git-dir={PAGES.resolve()}", "-c", "core.bare=false", "-c", "core.autocrlf=false", *args, **options)


def require(condition: object, message: str) -> None:
    if not condition:
        raise SystemExit(f"STOPPED, nothing was published: {message}")


def require_public_code() -> None:
    require(not git("status", "--porcelain"), "commit or undo the changes in the repository first")
    public = git("ls-remote", "origin", "refs/heads/main").split()[0]
    require(git("rev-parse", "HEAD") == public, "the code differs from the main branch on GitHub, pull or push first")


def load(read) -> tuple[list[list], dict[str, object]]:
    """Records and the other data files of one version of the site, from `read(name) -> text`."""
    records, other = [], {}
    for name in read(None):
        if name.endswith(".json"):
            content = json.loads(read(name))
            if name[:-5].isdigit():
                records += content
            else:
                other[name] = content
    return records, other


def from_folder(name: str | None):
    folder = SITE / "data"
    return sorted(p.name for p in folder.iterdir()) if name is None else (folder / name).read_text(encoding="utf-8")


def from_live(name: str | None):
    if name is None:
        return [path.removeprefix("data/") for path in pages("ls-tree", "--name-only", "live", "data/").splitlines()]
    return pages("show", f"live:data/{name}")


def code(row: list) -> str:
    return privacy.review_code(site.KINDS[row[0]], row[1], row[4])


def visible(records: list[list]) -> list[list]:
    return [row for row in records if not row[1].startswith("s-")]


def check(records: list[list], live: list[list]) -> None:
    """Compare the generated files with the raw data, the private lists and the published site."""
    for kind, name in (("orders", "objednavka"), ("invoices", "faktura")):
        source = city.parse(kind, (DATA / "raw" / f"{kind}.xml").read_bytes())
        shown = [row for row in records if site.KINDS[row[0]] == name]
        require(len(source) == len(shown), f"{kind}: the source has {len(source)} records, the site {len(shown)}")
        totals = sum(site._cents(r["amount"]) or 0 for r in source), sum(row[5] or 0 for row in shown)
        require(totals[0] == totals[1], f"{kind}: the source has {totals[0]} cents, the site {totals[1]}")
    before, after = (Counter(site.KINDS[row[0]] for row in rows) for rows in (live, records))
    for name in site.KINDS:
        require(after[name] >= before[name] * 0.95, f"{name}: {before[name]} records are online, the new site has only {after[name]}")

    path = DATA / "hide.txt"
    listed = {tuple(line.split(maxsplit=1)) for line in privacy._private_lines(path)}
    decisions = privacy.decisions(DATA)
    for row in visible(records):
        kind = site.KINDS[row[0]]
        # The messages name only the record, never its text.
        require(not {(kind, row[1]), (kind, row[1].split("~")[0])} & listed, f"{kind} {row[1]} is in hide.txt and still visible")
        decision = decisions.get(code(row))
        require(decision != "withhold", f"{kind} {row[1]} should be withheld and is visible")
        require(REDACTED not in row[4] or decision == "publish", f"{kind} {row[1]} has a hidden word and nobody approved it")
        require(not privacy._CONTACT.search(row[4]), f"{kind} {row[1]} shows a contact or an account number")
    print("checks: record counts, totals, hide.txt, decisions and contacts are in order")


def write_review(records: list[list], other: dict, live: list[list], live_other: dict) -> None:
    """List everything that is new, for a person or an agent to read."""
    held = (DATA / "held.txt").read_text(encoding="utf-8").splitlines()
    known = {code(row) for row in live}
    new = [row for row in visible(records) if code(row) not in known]
    old_names = {(p[0], p[1]) for row in live for p in row[6]}
    names = sorted({(p[0] or "", p[1]) for row in records for p in row[6] if p[1] and (p[0], p[1]) not in old_names})
    rest = []
    for name, content in other.items():
        if name != "dodavatelia.json":  # its names are in the records
            old = json.dumps(live_other.get(name), ensure_ascii=False)
            items = [item for value in (content.values() if isinstance(content, dict) else [content]) if isinstance(value, list) for item in value]
            rest += [f"{name}\t{text}" for item in items if (text := json.dumps(item, ensure_ascii=False)) not in old]
    parts = [
        ("HELD: a word was hidden. Only date, type, topic and amount go online until you approve the record.\n"
         "code, record, supplier, text for the site, original text", held),
        ("NEW: these texts go online with the next `publish`.\ncode, record, suppliers, text for the site", [
            "\t".join([code(row), f"{site.KINDS[row[0]]} {row[1]}", ", ".join(p[1] for p in row[6] if p[1]), row[4]]) for row in new]),
        ("NEW NAMES of suppliers", ["\t".join(name) for name in names]),
        ("NEW in other data files", rest),
    ]
    REVIEW.write_text("PRIVATE, contains names of private persons. Do not copy it anywhere.\n" + "".join(
        f"\n== {title}\n" + "".join(f"{line}\n" for line in lines) for title, lines in parts), encoding="utf-8")
    print(f"review: {len(held)} held, {len(new)} new texts, {len(names)} new names, {len(rest)} other new rows")
    print(f"read {REVIEW}")


def build(offline: bool) -> None:
    require_public_code()
    require(DECISIONS.exists(), f"{DECISIONS} is missing. Restore the data folder from a backup")
    started = int(time.time())
    if not PAGES.exists():
        git("init", "-q", "--bare", str(PAGES))
    pages("fetch", "-q", "--depth", "1", REMOTE, "+gh-pages:refs/heads/live")

    yesterday = date.today() - timedelta(days=1)
    failed = importer.run(DATA, None) if offline else importer.run(
        DATA, sync_crz=lambda folder: crz.sync(folder, crz.START, yesterday), sync_registers=registers.sync)
    require(not failed, f"these sources failed: {', '.join(failed)}. Try again later")
    site.build(DATA, SITE, f"/{NAME}/")
    print("tests:", flush=True)
    require(subprocess.run([sys.executable, "-m", "pytest", "-q", "--no-header"]).returncode == 0, "a test failed")

    records, other = load(from_folder)
    live, live_other = load(from_live)
    check(records, live)
    write_review(records, other, live, live_other)

    # One commit without a parent, so older versions do not stay in the public repository.
    options = {"cwd": SITE, "env": os.environ | {"GIT_WORK_TREE": ".", "GIT_AUTHOR_DATE": f"{started} +0000", "GIT_COMMITTER_DATE": f"{started} +0000"}}
    pages("read-tree", "--empty", **options)
    pages("add", "-A", ".", **options)
    commit = pages("commit-tree", pages("write-tree", **options), "-m", "chore: publish site", **options)
    pages("update-ref", "refs/heads/next", commit)
    print("READY. Review the list, then run `publish`, or decide and run `build --offline`.")


def decide(decision: str, codes: list[str]) -> None:
    listed = {line.split("\t")[0] for line in REVIEW.read_text(encoding="utf-8").splitlines() if "\t" in line}
    unknown = [c for c in codes if c not in listed]
    require(not unknown, f"not in review.txt: {', '.join(unknown)}")
    with DECISIONS.open("a", encoding="utf-8", newline="\n") as file:
        file.writelines(f"{c} {decision}\n" for c in codes)
    print(f"{len(codes)} records: {decision}. Now run `build --offline`.")


def publish() -> None:
    require_public_code()
    require(PAGES.exists() and pages("for-each-ref", "refs/heads/next"), "there is no checked site, run `build` first")
    built = int(pages("show", "-s", "--format=%ct", "next"))
    for name in ("reviewed.txt", "hide.txt", "blocked.txt"):
        path = DATA / name
        require(not path.exists() or int(path.stat().st_mtime) <= built, f"{name} changed after the build, run `build --offline` first")
    code_time = int(git("show", "-s", "--format=%ct", "HEAD"))
    require(code_time <= built, "the code changed after the build, run `build --offline` first")
    # The push fails when someone else has published since the build.
    pages("push", "-q", f"--force-with-lease=gh-pages:{pages('rev-parse', 'live')}", REMOTE, "next:refs/heads/gh-pages")
    print("pushed, waiting for GitHub Pages")
    compare("next")
    pages("update-ref", "refs/heads/live", "next")
    pages("update-ref", "-d", "refs/heads/next")
    print(f"LIVE: {LIVE}")


def compare(version: str, minutes: int = 15) -> None:
    """Wait until the data and the main pages online are the same as in this version."""
    files = pages("ls-tree", "-r", version, "data/", "index.html", "metodika/index.html", "static/app.js").splitlines()
    waiting = {path: line.split()[2] for line, path in (entry.split("\t") for entry in files)}
    end = time.time() + minutes * 60
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        while waiting:
            for path, expected in list(waiting.items()):
                try:
                    body = client.get(LIVE + path, params={"x": time.time_ns()}).content
                except httpx.HTTPError:
                    break
                if hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest() != expected:
                    break
                del waiting[path]
            if waiting:
                if time.time() > end:
                    raise SystemExit(f"PUSHED, but {len(waiting)} files online are still different. Look at the Pages settings on GitHub")
                time.sleep(10)
    print(f"online: {len(files)} files are the same as the checked version")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build").add_argument("--offline", action="store_true", help="use the stored data")
    for name in ("approve", "withhold"):
        commands.add_parser(name).add_argument("codes", nargs="+", metavar="CODE")
    commands.add_parser("publish")
    args = parser.parse_args()
    if args.command == "build":
        build(args.offline)
    elif args.command == "publish":
        publish()
    else:
        decide("publish" if args.command == "approve" else "withhold", args.codes)


if __name__ == "__main__":
    main()
