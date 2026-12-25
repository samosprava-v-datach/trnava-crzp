"""Generate the static website from the published database.

Every link is relative, so the site works at a domain root and under a project
path such as /repo/. Only 404.html needs the path, because it is shown for
addresses of any depth.
"""

import argparse
import hashlib
import json
import shutil
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode

import duckdb
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from trnava import crz, grants, store
from trnava.format import change, day, money, number, plural, short_money
from trnava.importer import DATA
from trnava.normalise import HIDDEN
from trnava.overview import hundred, months, overview, topic_totals
from trnava.queries import Database
from trnava.topics import ALL, BY_ID

HERE = Path(__file__).parent
# https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits
MAX_SITE_BYTES = 1_000_000_000
MAX_FILE_BYTES = 100_000_000
CONTACT = "samosprava.data.opravy@gmail.com"  # public address for reported mistakes
MARKER = ".nojekyll"  # also tells GitHub Pages to publish the files as they are

KINDS = ("zmluva", "objednavka", "faktura")
KIND_LABEL = {"zmluva": "Zmluva", "objednavka": "Objednávka", "faktura": "Faktúra"}
KIND_PLURAL = {"zmluva": "Zmluvy", "objednavka": "Objednávky", "faktura": "Faktúry"}
DIRECTION = {"spending": "Výdavok mesta", "income": "Príjem mesta", "neither": "Ani príjem, ani výdavok",
             "unclear": "Smer platby neurčený"}
BANDS = ["do 1 000 €", "1 000 – 10 000 €", "10 000 – 50 000 €", "50 000 – 200 000 €", "nad 200 000 €", "suma neuvedená"]
MONTHS = ["jan", "feb", "mar", "apr", "máj", "jún", "júl", "aug", "sep", "okt", "nov", "dec"]
FIRST_YEAR = 2011  # older records are single entries or mistakes in the source
DIRECTORY_SIZE = 100  # suppliers or grants listed without JavaScript


def record_query(record: dict) -> str:
    """Address of a record. The year tells the browser which data file to load."""
    return "zaznam/?" + urlencode({"typ": record["kind"], "id": record["id"], "rok": record["year"] or 0})


def bars(rows: list[dict], key: str = "total") -> list[dict]:
    """Add a bar width in percent of the largest value."""
    top = float(max((row[key] or 0 for row in rows), default=0))
    return [row | {"width": round(max(float(row[key] or 0), 0) / top * 100, 1) if top > 0 else 0} for row in rows]


def _columns(rows: list[dict]) -> list[dict]:
    """Month columns. Both years share one scale."""
    top = max((float(value) for row in rows for value in (row["total"], row["before"] or 0)), default=0)
    size = lambda value: round(max(float(value or 0), 0) / top * 100, 1) if top > 0 else 0
    return [row | {"text": MONTHS[row["month"] - 1], "width": size(row["total"]), "ghost": size(row["before"])} for row in rows]


def _classified(topics: dict[str, dict]) -> int:
    """Percent of the invoiced money that has a topic."""
    other = topics.pop("ostatne", {"total": Decimal(0)})["total"]
    return hundred([sum((row["total"] for row in topics.values()), Decimal(0)), other])[0]


def _cents(value: Decimal | None) -> int | None:
    return None if value is None else int(value * 100)


def _data_files(records: list[dict]) -> dict[int, list]:
    """Compact rows per year: [kind, id, number, date, subject, cents, parties, type, details].

    app.js reads this format in `load`.
    """
    orders = {r["id"]: r for r in records if r["kind"] == "objednavka"}
    invoices = defaultdict(list)
    files = defaultdict(list)
    for record in records:
        if record["kind"] == "faktura" and record["order_id"] in orders:
            invoices[record["order_id"]].append(record)

    for r in records:
        details: dict = {}
        if r["kind"] == "zmluva":
            details = {
                "signed": r["signed"], "published": r["published"], "direction": r["direction"],
                "cancelled": int(r["cancelled"]), "crz": r["crz_id"],
                "crz_cents": _cents(r["crz_amount"]) if r["crz_amount"] != r["amount"] else None,
                "amount_from_crz": int(r["amount_source"] == "crz" and not r["id"].startswith("crz-")),
            }
        elif r["kind"] == "faktura" and r["order_id"]:
            order = orders.get(r["order_id"])
            details = {"order": r["order_id"]}
            if order:
                details["order_year"] = order["year"] or 0
        elif r["kind"] == "objednavka":
            details = {"invoices": [[i["year"] or 0, i["id"]] for i in invoices[r["id"]]]}
        if r["kind"] == "faktura":
            details["topic"] = r["topic"].id
        files[r["year"] or 0].append([
            KINDS.index(r["kind"]), r["id"], r["number"], r["date"], r["subject"], _cents(r["amount"]),
            [[p["ico"], 0 if p["name"] == HIDDEN else p["name"]] for p in r["parties"]], r["type"] or "",
            {k: v for k, v in details.items() if v or k == "order_year"},
        ])
    return files


def _suppliers(records: list[dict], suppliers: list[dict], applications: list[dict]) -> list[dict]:
    by_ico = defaultdict(list)
    for record in records:
        for ico in {p["ico"] for p in record["parties"] if p["ico"]}:
            by_ico[ico].append(record)
    asked = defaultdict(list)
    for row in applications:
        asked[row["ico"]].append(row)
    pages = []
    for supplier in suppliers:
        own = by_ico[supplier["ico"]]
        counts, latest = {}, {}
        for kind in KINDS:
            rows = [r for r in own if r["kind"] == kind]
            if rows:
                stated = [r["amount"] for r in rows if r["amount"] is not None and not r["cancelled"]]
                counts[kind] = {"n": len(rows), "total": sum(stated) if stated else None,
                                "cancelled": any(r["cancelled"] for r in rows)}
                latest[kind] = sorted(rows, key=lambda r: (r["date"] or date.min, r["id"]), reverse=True)[:10]
        yearly = defaultdict(Decimal)
        for r in own:
            if r["kind"] == "faktura":
                yearly[r["year"]] += r["amount"] or 0
        years = [{"text": str(y or "bez dátumu"), "total": t} for y, t in sorted(yearly.items(), key=lambda x: x[0] or 0)]
        topics = topic_totals([r for r in own if r["kind"] == "faktura"])
        topics = [{"topic": topic, "text": topic.label, **topics[topic.id]} for topic in ALL if topic.id in topics]
        topics.sort(key=lambda row: -row["total"])
        pages.append(supplier | {"counts": counts, "latest": latest, "years": bars(years),
                                 "topics": bars(topics), "grants": grants.summary(asked[supplier["ico"]]), "last": max((r["date"] for r in own if r["date"]), default=None)})
    return pages


def _directory(suppliers: list[dict]) -> list[list]:
    """Compact supplier rows, highest invoiced amount first.

    [ico, name, invoiced cents, invoices, orders, contracts, last date, main topic].
    app.js reads this format in `suppliersPage`.
    """
    def n(supplier: dict, kind: str) -> int:
        return supplier["counts"].get(kind, {"n": 0})["n"]

    rows = [[
        s["ico"], s["name"], _cents(s["counts"].get("faktura", {}).get("total") or Decimal(0)),
        n(s, "faktura"), n(s, "objednavka"), n(s, "zmluva"), s["last"],
        s["topics"][0]["topic"].id if s["topics"] else "",
    ] for s in suppliers]
    return sorted(rows, key=lambda row: (-row[2], row[0]))


def _grants(applications: list[dict]) -> dict:
    """Context of the page about grants. The chart shows years in which something was approved."""
    years = grants.by_year(applications)
    decided = [row for row in years if row["approved"]]
    latest = decided[-1] if decided else None
    top = float(max((max(row["requested"], row["total"]) for row in decided), default=0)) or 1
    size = lambda value: round(float(value) / top * 100, 1)
    own = [r for r in applications if latest and r["year"] == latest["year"]]
    return {
        "years": years, "latest": latest,
        "decided": [row | {"width": size(row["total"]), "ghost": size(row["requested"])} for row in decided],
        "areas": bars(grants.by_area(own)), "recipients": bars(grants.recipients(applications)[:15]),
        "all_areas": sorted({r["area"] for r in applications} - {""}), "statuses": grants.STATUSES,
        "rows": sorted((r for r in own if r["status"] == grants.APPROVED), key=lambda r: -(r["approved"] or 0))[:DIRECTORY_SIZE],
    }


def _version(source: Path) -> str:
    """Changes with the data and with the style or script, so browsers never mix old and new files."""
    static = hashlib.sha256()
    for path in sorted((HERE / "static").rglob("*")):
        if path.is_file():
            static.update(path.read_bytes())
    return f"{int(source.stat().st_mtime)}-{static.hexdigest()[:8]}"


def _generate(database: Database, out: Path, base: str, version: str) -> None:
    records = database.all("SELECT * FROM records ORDER BY date DESC NULLS LAST, kind, id")
    parties = defaultdict(list)
    for p in database.all("SELECT * FROM parties"):
        parties[p["kind"], p["id"]].append(p)
    for r in records:
        r["parties"] = parties[r["kind"], r["id"]]
    by_year = defaultdict(list)
    for r in records:
        if r["kind"] == "faktura":
            r["topic"] = BY_ID[r["topic"]]
            by_year[r["year"]].append(r)

    environment = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=True,
                              undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)
    environment.filters |= {"money": money, "short_money": short_money, "change": change, "number": number, "day": day}
    environment.globals |= {
        "plural": plural, "record_query": record_query, "KIND_LABEL": KIND_LABEL, "KIND_PLURAL": KIND_PLURAL,
        "KINDS": KINDS, "contact": CONTACT, "version": version, "TOPICS": ALL, "DIRECTION": DIRECTION,
    }

    def page(folder: str, template: str, **context) -> None:
        depth = len(Path(folder).parts)
        target = out / folder / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        html = environment.get_template(template).render(root="../" * depth or "./", **context)
        target.write_text(html, encoding="utf-8")

    files = _data_files(records)
    (out / "data").mkdir()
    for year, rows in files.items():
        text = json.dumps(rows, ensure_ascii=False, separators=(",", ":"), default=str)
        (out / "data" / f"{year}.json").write_text(text, encoding="utf-8")
    shutil.copytree(HERE / "static", out / "static")
    (out / MARKER).touch()

    years = database.years()
    newest = max((y for y in by_year if y and y <= date.today().year), default=None)
    config = {
        "years": sorted(files, reverse=True), "version": version, "hidden": HIDDEN, "kinds": KINDS,
        "labels": KIND_LABEL, "plurals": KIND_PLURAL, "directions": DIRECTION, "crz": crz.CONTRACT_URL,
        "topics": {topic.id: topic.label for topic in ALL}, "running": newest,
    }
    # "<" must not appear inside a script element.
    config = json.dumps(config, ensure_ascii=False).replace("<", "\\u003c")
    page("hladat", "search.html", section="hladat", config=config, years=years, types=database.contract_types())
    page("zaznam", "record.html", section="", config=config)

    shown = [y for y in years if y >= FIRST_YEAR]
    default = next((y for y in years if y <= date.today().year), None)
    timeline = bars([{"year": y, "total": sum((r["amount"] or 0 for r in by_year[y]), Decimal(0))} for y in reversed(shown)])
    for folder, year in [("", default), ("rok/vsetky", None), *((f"rok/{y}", y) for y in years)]:
        data = database.dashboard(year)
        for row in data["bands"]:
            row["text"] = BANDS[row["band"]]
        page(folder, "dashboard.html", section="prehlad", year=year, newest=newest, timeline=timeline, data=data,
             overview=overview(by_year, year, newest), months=_columns(months(by_year, year)) if year is not None else [],
             bands=bars(data["bands"], "n"), suppliers=bars(data["suppliers"]))

    applications = database.all("SELECT * FROM grants ORDER BY year DESC, applicant, project")
    pages = _suppliers(records, database.all("SELECT * FROM suppliers ORDER BY ico"), applications)
    for supplier in pages:
        page(f"dodavatel/{supplier['ico']}", "supplier.html", section="dodavatelia", supplier=supplier)
    directory = _directory(pages)
    text = json.dumps(directory, ensure_ascii=False, separators=(",", ":"), default=str)
    (out / "data" / "dodavatelia.json").write_text(text, encoding="utf-8")
    page("dodavatelia", "suppliers.html", section="dodavatelia", config=config, rows=directory[:DIRECTORY_SIZE], n=len(directory))

    # [year, area, applicant or 0 when hidden, ico, project, status, requested cents, approved cents], read by `readGrants`.
    text = json.dumps([[
        r["year"], r["area"], 0 if r["applicant"] == HIDDEN else r["applicant"], r["ico"] or "", r["project"],
        grants.STATUSES.index(r["status"]), _cents(r["requested"]), _cents(r["approved"]),
    ] for r in applications], ensure_ascii=False, separators=(",", ":"))
    (out / "data" / "dotacie.json").write_text(text, encoding="utf-8")
    page("dotacie", "grants.html", section="dotacie", config=config, **_grants(applications))

    page("metodika", "methodology.html", section="metodika",
         crz_start=crz.START, imports={r["source"]: r for r in database.all("SELECT * FROM imports")},
         contract_years=bars(database.contract_years(), "n"), gaps=database.contract_gaps(),
         share=_classified(topic_totals([r for rows in by_year.values() for r in rows])))
    missing = environment.get_template("404.html").render(root=base, section="")
    (out / "404.html").write_text(missing, encoding="utf-8")


def _check_size(folder: Path) -> tuple[int, int]:
    sizes = [p.stat().st_size for p in folder.rglob("*") if p.is_file()]
    if sum(sizes) > MAX_SITE_BYTES or max(sizes) > MAX_FILE_BYTES:
        raise SystemExit(f"the site is over the GitHub Pages limits: {sum(sizes):,} bytes, largest file {max(sizes):,}")
    return len(sizes), sum(sizes)


def build(root: Path, out: Path, base: str = "/") -> None:
    """Generate the site next to `out`, check it, then replace `out`."""
    source = store.current(root)
    if source is None:
        raise SystemExit(f"no database in {root}, run trnava-import first")
    if out.exists() and any(out.iterdir()) and not (out / MARKER).exists():
        raise SystemExit(f"{out} was not made by trnava-site, choose another folder")
    base = f"/{base.strip('/')}/".replace("//", "/")
    partial = out.with_name(out.name + ".partial")
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir(parents=True)
    connection = duckdb.connect(str(source), read_only=True)
    try:
        _generate(Database(connection), partial, base, version=_version(source))
        count, size = _check_size(partial)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    finally:
        connection.close()
    if out.exists():
        shutil.rmtree(out)
    partial.rename(out)
    print(f"{out}: {count:,} files, {size / 1e6:,.1f} MB")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the static website from the imported data.")
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--out", type=Path, default=Path("site"))
    parser.add_argument("--base", default="/", help="path of the published site, for example /repo/")
    args = parser.parse_args()
    build(args.data, args.out, args.base)


if __name__ == "__main__":
    main()
