"""Central register of contracts: daily ZIP exports, https://crz.gov.sk/stahovanie-udajov-z-crz/"""

import io
import json
import re
import time
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

from trnava import CITY_ICO
from trnava.normalise import fold

EXPORT_URL = "https://www.crz.gov.sk/export/{day}.zip"
START = date(2011, 1, 1)  # the register has no older contracts
CONTRACT_URL = "https://www.crz.gov.sk/zmluva/{id}/"
_KNOWN_FILE = EXPORT_URL.format(day="2022-04-06")

# Parts of a note after a comma that belong to the name before them. Anything else is a party of
# its own: a person must never become part of a company's name.
_CONTINUES = re.compile(
    r"(?:spol\.\s?)?s\.?\s?r\.?\s?o\.?|[akvšpnoz]\.\s?(?:o\.\s?)?[pszo]\.?|PhD\.?|Ph\.D\.|CSc\.?|DrSc\.?|"
    r"ArtD\.?|DiS\.?(?:\s?art\.)?|MBA|MPH|LL\.?M\.?|"
    r"(?:štátny|národný) podnik|(?:príspevková|rozpočtová|nezisková) organizácia|občianske združenie|organizačná zložka"
)
# An address after a comma is left out.
_ADDRESS = re.compile(r"[^\d.]+\.?[^\d.]*\s\d+(?:/\w+)?|\d{3}\s?\d{2}\s.+|Trnava|Bratislava|Piešťany|Sereď|Nitra|Košice")
_CONTROL = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_RECORD = re.compile(rb"<zmluva>.*?</zmluva>", re.S)
# Cheap test before parsing: a daily file has about 5,000 records and a handful are the city's.
_MENTIONS_CITY = re.compile(rb"\s?".join(bytes([d]) for d in CITY_ICO.encode()))


def _text(node: ET.Element, tag: str) -> str:
    return " ".join((node.findtext(tag) or "").split())


def _date(value: str) -> str | None:
    return value[:10] if value and not value.startswith("0000") else None


def _amount(node: ET.Element) -> str | None:
    """CRZ uses 0 when no price is stated."""
    for tag in ("suma_zmluva", "suma_spolu"):
        value = _text(node, tag)
        if value and float(value) != 0:
            return value
    return None


def parties(record: dict) -> list[list[str]]:
    """[ico, name] of every party except the city.

    CRZ has one field for the other party. More parties are only in the note:
    "Ďalšie zmluvné strany: A, s.r.o., IČO: 123, B".
    """
    found = [list(record["party"])]
    prefix, _, rest = record["note"].partition(":")
    if fold(prefix) == "dalsie zmluvne strany":
        listed = []
        for piece in filter(None, map(str.strip, re.split(r"[,;]", rest))):
            ico = re.fullmatch(r"IČO:?\s*(\S+)", piece)
            if ico and listed:
                listed[-1][0] = ico[1]
            elif listed and _ADDRESS.fullmatch(piece):
                continue
            elif listed and _CONTINUES.fullmatch(piece):
                listed[-1][1] += f", {piece}"
            else:
                listed.append(["", piece])
        found += listed
    return [
        [ico, name] for ico, name in found
        if ico != CITY_ICO and (ico or fold(name) not in ("", "neuvedene", "mesto trnava"))
    ]


def city_records(body: bytes) -> list[dict]:
    """Records where the city is a party, as JSON-ready dicts."""
    records = []
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        for name in archive.namelist():
            for raw in _RECORD.findall(_CONTROL.sub(b"", archive.read(name))):
                if not _MENTIONS_CITY.search(raw):
                    continue
                node = ET.fromstring(raw)
                buyer, supplier = (_text(node, tag).replace(" ", "") for tag in ("ico1", "ico"))
                if CITY_ICO not in (buyer, supplier):
                    continue
                is_buyer = buyer == CITY_ICO
                records.append({
                    "id": int(_text(node, "ID")),
                    "number": _text(node, "nazov"),
                    "subject": _text(node, "predmet"),
                    "city_side": "buyer" if is_buyer else "supplier",
                    "party": [supplier, _text(node, "zs2")] if is_buyer else [buyer, _text(node, "zs1")],
                    "note": _text(node, "poznamka"),
                    "amount": _amount(node),
                    "signed": _date(_text(node, "datum")),
                    "published": _date(_text(node, "datum_zverejnene")),
                    "cancelled": _text(node, "stav") == "3",
                    "amendment": _text(node, "typ") == "2",
                })
    return records


def _pause() -> None:
    """Keep every request within the published CRZ rate limits."""
    time.sleep(2.1 if 6 <= datetime.now().hour < 20 else 0.5)


def _known_file_is_reachable() -> bool:
    _pause()
    return httpx.head(_KNOWN_FILE, timeout=60, follow_redirects=True).is_success


def download(day: date) -> bytes:
    """Fetch one day. Days without a file return b"".

    CRZ answers 403 both for a missing file and for a blocked client. A file
    known to exist tells them apart.
    """
    _pause()
    response = httpx.get(EXPORT_URL.format(day=day), timeout=60, follow_redirects=True)
    if response.status_code == 404:
        return b""
    if response.status_code == 403 and _known_file_is_reachable():
        return b""
    response.raise_for_status()
    return response.content


def sync(folder: Path, start: date, end: date, fetch: Callable[[date], bytes] = download) -> list[date]:
    """Store the city's records of every missing day, newest first. Returns days that failed."""
    folder.mkdir(parents=True, exist_ok=True)
    failed = []
    for offset in range((end - start).days + 1):
        day = end - timedelta(days=offset)
        target = folder / f"{day}.json"
        if target.exists():
            continue
        try:
            body = fetch(day)
            records = city_records(body) if body else []
        except (httpx.HTTPError, OSError, zipfile.BadZipFile, ET.ParseError) as error:
            print(f"CRZ {day}: {error!r}")
            failed.append(day)
            if len(failed) >= 10:
                print("CRZ: stopping after 10 failed days, the next run continues")
                break
            continue
        # A recent day without a file may still appear.
        if body or (date.today() - day).days > 7:
            partial = target.with_suffix(".tmp")
            partial.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
            partial.replace(target)
    return failed


def complete_since(folder: Path) -> date | None:
    """First day of the unbroken run of stored days that ends with the newest one.

    `sync` does not store a day of the last week that has no file yet, so such a gap is ignored.
    """
    stored = {date.fromisoformat(path.stem) for path in folder.glob("*.json")}
    if not stored:
        return None
    oldest, newest = min(stored), max(stored)
    day = newest
    while day > oldest:
        before = day - timedelta(days=1)
        if before not in stored and (newest - before).days > 7:
            break
        day = before
    return day


def load(folder: Path) -> list[dict]:
    """All stored records. The newest version of each CRZ ID wins."""
    latest = {}
    for path in sorted(folder.glob("*.json")):
        for record in json.loads(path.read_text(encoding="utf-8")):
            latest[record["id"]] = record
    return list(latest.values())
