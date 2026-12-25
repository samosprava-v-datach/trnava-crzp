"""City grants: which applicants may be named, and the totals shown on the page."""

import re
from collections import defaultdict
from decimal import Decimal

from trnava.normalise import HIDDEN, Party, fold, make_party
from trnava.registers import NATURAL_PERSON

APPROVED, REJECTED, PENDING, UNSUITABLE = "Schválená", "Zamietnutá", "Doručená", "Nevyhovujúca dotácia"
STATUSES = (APPROVED, REJECTED, PENDING, UNSUITABLE)

# The register of grants has no IČO, so a name must prove that it is not a person.
_ORGANISATION = re.compile(
    r"\b(?:(?:foot\w*|moto\w*|cyklo\w*)?klub|club|zdruzenie|spolocnost|spolocenstvo|nadacia|zvaz|asociacia|akademia|academy|"
    r"unia|league|sport|oz|jednota|fakulta|univerzitna|festival|matica|team|trnava|trnave|slovensko|slovensku|deti)\b"
)


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", fold(name))


def resolve(rows: list[dict], parties: list[Party], companies: dict[str, dict]) -> list[dict]:
    """Add `ico` and `is_private`. An IČO is found by an equal name among the city's other partners.

    A natural person is hidden even with an IČO, because an equal name does not
    prove that the applicant is that sole trader.
    """
    known = defaultdict(set)
    for party in parties:
        if party.ico:
            known[_key(party.name)].add(party.ico)
    found = []
    for row in rows:
        icos = known.get(_key(row["applicant"]), set())
        forms = {companies.get(ico, {}).get("form") for ico in icos} - {None}
        named = not make_party("", row["applicant"]).is_private or _ORGANISATION.search(fold(row["applicant"]))
        shown = not forms & NATURAL_PERSON and bool(forms or named)
        found.append(row | {"is_private": not shown, "ico": next(iter(icos)) if shown and len(icos) == 1 else None})
    return found


def _sum(rows: list[dict], key: str) -> Decimal:
    return sum((row[key] or 0 for row in rows), Decimal(0))


def by_year(rows: list[dict]) -> list[dict]:
    """Totals per year. Undecided applications are counted apart, so they do not lower the approved share."""
    years = defaultdict(list)
    for row in rows:
        years[row["year"]].append(row)
    found = []
    for year, own in sorted(years.items()):
        decided = [r for r in own if r["status"] != PENDING]
        approved = [r for r in own if r["status"] == APPROVED]
        found.append({"year": year, "n": len(own), "decided": len(decided), "approved": len(approved),
                      "pending": len(own) - len(decided), "requested": _sum(decided, "requested"),
                      "asked": _sum(own, "requested"), "total": _sum(approved, "approved")})
    return found


def summary(rows: list[dict]) -> dict | None:
    """Applications of one organisation, with the ten newest."""
    approved = [r for r in rows if r["status"] == APPROVED]
    latest = sorted(rows, key=lambda r: -r["year"])[:10]
    return {"n": len(rows), "approved": len(approved), "total": _sum(approved, "approved"), "latest": latest} if rows else None


def by_area(rows: list[dict]) -> list[dict]:
    areas = defaultdict(list)
    for row in rows:
        if row["status"] == APPROVED:
            areas[row["area"]].append(row)
    found = [{"text": area or "oblasť neuvedená", "n": len(own), "total": _sum(own, "approved")} for area, own in areas.items()]
    return sorted(found, key=lambda row: (-row["total"], row["text"]))


def recipients(rows: list[dict]) -> list[dict]:
    """Named recipients over all years, largest total first. One organisation can be spelled in several ways."""
    groups = defaultdict(list)
    for row in rows:
        if row["status"] == APPROVED and row["applicant"] != HIDDEN:
            groups[row["ico"] or _key(row["applicant"])].append(row)
    found = []
    for own in groups.values():
        newest = max(own, key=lambda r: r["year"])
        found.append({"ico": newest["ico"], "name": newest["applicant"], "n": len(own),
                      "years": len({r["year"] for r in own}), "total": _sum(own, "approved")})
    return sorted(found, key=lambda row: (-row["total"], row["name"]))
