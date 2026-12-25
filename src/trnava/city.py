"""The city's exports: https://egov.trnava.sk/default.aspx?NavigationState=1100:0:

The register of grants is not in the open data list. Its page offers the same export.
"""

import xml.etree.ElementTree as ET

import httpx

from trnava.grants import APPROVED, STATUSES
from trnava.normalise import clean, make_party, parse_amount, parse_date, parse_parties

_BASE = "https://egov.trnava.sk/Default.aspx?NavigationState="
URLS = {
    "contracts": _BASE + "778:0::plac1889:_144101_5_1",
    "orders": _BASE + "781:0::plac1931:_144104_5_1",
    "invoices": _BASE + "779:0::plac1929:_144102_5_1",
    "grants": _BASE + "820:0::plac2125:_144117_5_1",
}
_COLUMNS = {
    "contracts": {"Rok", "Číslo zmluvy", "Typ", "Predmet", "Zmluvné strany", "Dátum podpisu",
                  "Dátum zverejnenia", "Cena celkom"},
    "orders": {"Číslo objednávky", "IČO", "Dodávateľ", "Objednávka spolu", "Dátum vystavenia", "Popis objednávky"},
    "invoices": {"Interné č. fa", "IČO", "Dodávateľ", "Dátum evidencie", "Celková cena", "Predmet faktúry", "Číslo objednávky"},
    "grants": {"Rok", "Oblasť", "Žiadateľ", "Akcia", "Stav", "Požadované", "Schválené"},
}


class Rejected(Exception):
    """The downloaded file must not replace the last good one."""


def download(kind: str) -> bytes:
    response = httpx.get(URLS[kind], timeout=180, follow_redirects=True)
    response.raise_for_status()
    return response.content


def _rows(kind: str, body: bytes) -> list[dict[str, str]]:
    try:
        root = ET.fromstring(body)
    except ET.ParseError as error:
        raise Rejected(f"not a complete XML file: {error}") from error
    columns = [c.get("name", "").strip() for c in root.iter("column")]
    missing = _COLUMNS[kind] - set(columns)
    if missing:
        raise Rejected(f"missing columns: {', '.join(sorted(missing))}")
    return [{name: row.get(f"col_{i}", "") for i, name in enumerate(columns)} for row in root.iter("row")]


def check(kind: str, body: bytes, previous: int | None) -> int:
    """Return the row count, or raise Rejected."""
    try:
        count = len(parse(kind, body))
    except ValueError as error:
        raise Rejected(f"unreadable row: {error}") from error
    if count == 0 or (previous and count < previous * 0.95):
        raise Rejected(f"{count} rows, last good file had {previous or 0}")
    return count


def _contract(row: dict[str, str]) -> dict:
    year, number = row["Rok"].strip(), row["Číslo zmluvy"].strip()
    return {
        "id": f"{year}-{number}",
        "year": int(year),
        "number": number,
        "type": clean(row["Typ"]),
        "subject": clean(row["Predmet"]),
        "parties": parse_parties(row["Zmluvné strany"]),
        "signed": parse_date(row["Dátum podpisu"]),
        "published": parse_date(row["Dátum zverejnenia"]),
        "amount": parse_amount(row["Cena celkom"]),
    }


def _order(row: dict[str, str]) -> dict:
    issued = parse_date(row["Dátum vystavenia"])
    number = row["Číslo objednávky"].strip()
    return {
        "id": number,
        "year": issued.year if issued else None,
        "number": number,
        "party": make_party(row["IČO"], row["Dodávateľ"]),
        "date": issued,
        "subject": clean(row["Popis objednávky"]),
        "amount": parse_amount(row["Objednávka spolu"]),
    }


def _invoice(row: dict[str, str]) -> dict:
    registered = parse_date(row["Dátum evidencie"])
    number = row["Interné č. fa"].strip()
    year = registered.year if registered else None
    return {
        "id": f"{year}-{number}",
        "year": year,
        "number": number,
        "party": make_party(row["IČO"], row["Dodávateľ"]),
        "date": registered,
        "subject": clean(row["Predmet faktúry"]),
        "amount": parse_amount(row["Celková cena"]),
        "order_id": row["Číslo objednávky"].strip() or None,
    }


def _grant(row: dict[str, str]) -> dict:
    status = clean(row["Stav"])
    if status not in STATUSES:
        raise ValueError(f"unknown grant status: {status}")
    return {
        "year": int(row["Rok"]),
        "area": clean(row["Oblasť"]),
        "applicant": clean(row["Žiadateľ"]),
        "project": clean(row["Akcia"]),
        "status": status,
        # Nobody asks for 0 €. The source uses it for a missing amount.
        "requested": parse_amount(row["Požadované"]) or None,
        "approved": parse_amount(row["Schválené"]) if status == APPROVED else None,
    }


def parse(kind: str, body: bytes) -> list[dict]:
    convert = {"contracts": _contract, "orders": _order, "invoices": _invoice, "grants": _grant}[kind]
    return [convert(row) for row in _rows(kind, body)]
