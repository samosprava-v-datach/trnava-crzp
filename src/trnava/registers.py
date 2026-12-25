"""Legal forms of the city's suppliers, matched by IČO. They tell organisations from natural persons.

Register účtovných závierok, https://www.registeruz.sk/cruz-public/home/api
"""

import json
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import httpx

NATURAL_PERSON = {str(code) for code in range(101, 111)} | {"422"}  # legal forms, sole traders included
COMPANY_URL = "https://www.registeruz.sk/cruz-public/api/"
_WORKERS = 4
_BATCH = 200


def download_json(url: str) -> dict:
    time.sleep(0.2)
    response = httpx.get(url, timeout=30, follow_redirects=True)
    response.raise_for_status()
    return response.json()


def _company(ico: str, fetch: Callable[[str], dict]) -> dict:
    """One IČO can have several entries, for example after a change of legal form."""
    ids = fetch(f"{COMPANY_URL}uctovne-jednotky?zmenene-od=2000-01-01&max-zaznamov=100&ico={ico}").get("id", [])
    entries = [fetch(f"{COMPANY_URL}uctovna-jednotka?id={id}") for id in ids]
    entries = [e for e in entries if e.get("ico") == ico]
    if not entries:
        return {}
    current = max(entries, key=lambda e: (not e.get("datumZrusenia"), e.get("datumZrusenia") or "", e.get("datumZalozenia") or ""))
    return {"form": current.get("pravnaForma")}


def _write(path: Path, data: dict) -> None:
    partial = path.with_suffix(".tmp")
    partial.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    partial.replace(path)


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def sync(folder: Path, icos: set[str], fetch: Callable[[str], dict] = download_json, today: date | None = None) -> str | None:
    """Ask for new suppliers, and for known ones every 30 to 60 days. Returns an error text when some failed."""
    folder.mkdir(parents=True, exist_ok=True)
    path, today = folder / "companies.json", today or date.today()
    known = _read(path)

    def is_due(ico: str) -> bool:
        checked = known.get(ico, {}).get("checked")
        return checked is None or (today - date.fromisoformat(checked)).days >= 30 + int(ico) % 30

    def ask(ico: str) -> dict | None:
        try:
            return _company(ico, fetch) | {"checked": today.isoformat()}
        except (httpx.HTTPError, OSError, ValueError):
            return None

    due, failures = sorted(filter(is_due, icos)), 0
    with ThreadPoolExecutor(_WORKERS) as pool:
        for start in range(0, len(due), _BATCH):
            batch = due[start:start + _BATCH]
            for ico, company in zip(batch, pool.map(ask, batch)):
                if company is None:
                    failures += 1
                else:
                    known[ico] = company
            _write(path, known)
            print(f"legal forms: {start + len(batch)} of {len(due)}, {failures} failed")
            if failures >= 20:
                break
    return f"{failures} failed" if failures else None


def load(folder: Path) -> dict[str, dict]:
    """{ico: {"form": code}}, empty before the first sync."""
    return {ico: {"form": entry["form"]} for ico, entry in _read(folder / "companies.json").items() if "form" in entry}
