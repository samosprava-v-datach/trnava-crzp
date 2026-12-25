"""Combine the city's contract list with CRZ records of the same contracts."""

import re
from bisect import bisect_left
from datetime import date, timedelta
from decimal import Decimal

from trnava import crz
from trnava.normalise import Party, clean, fold, make_party

GRANT = "Zmluva o poskytnutí grantu/príspevku"
_SPENDING = {"Zmluva o dielo", "Mandátna zmluva", "Zmluva o hudobnej produkcii"}
# The city is on either side of these, and CRZ does not mark the side reliably.
_EITHER_WAY = {
    "Kúpna zmluva", "Nájomná zmluva", "Darovacia zmluva", "Zámenná zmluva", "Zmluva o výpožičke",
    "Zmluva o budúcej zmluve", "Zmluva o zriadení vecného bremena", "Správa majetku",
}
# CRZ gives no contract type, so the subject decides. "KZ - MZ" is a purchase contract approved by the council.
_EITHER_WAY_WORDS = re.compile(
    r"^kz\b|\bkupn|\bpredaj|najom|\bnajm|vypozic|\bdarova|zamenn|buducej|vecneho bremena|do spravy|spravy majetku"
)
_FUNDERS = re.compile(
    r"ministerstvo|urad vlady|environmentalny fond|fond na podporu|statny fond|trnavsky samospravny kraj|"
    r"slovenska inovacna|urad prace|europsk|agentura pre rozvoj investicii|\b(?:obvodny|okresny) urad|"
    r"ustredie prace|implementacna agentura|recyklacny fond|vysehradsky fond|akademicka asociacia|"
    r"nadacia (?:eph|pontis)|politecnica de catalunya|vykonna agentura pre inovacie"
)
_GRANT_WORDS = re.compile(r"\bnfp\b|nenavratn|dotaci|grant(?!ov\w+ program)|financneho prispevku|financna podpora")
_CITY_BUDGET = "z rozpoctu mesta"
# A developer or a sponsor pays the city, a farmer pays for city land, a village for its children in city clubs.
_CITY_EARNS = re.compile(r"kontribucn|sponzor|zaujmove vzdel|nutene obme[dz]|(?:odplat|nahrad)\w* za (?:fakt|obmedz)")
_CITY_PAYS = re.compile(
    r"mzdy a? ?prevadz|spoluucast|poskytnuti financnych prostriedkov|\bpoisten|prikazna zmluva|^kazna zmluva|"
    r"\bdodavk|\bservis\b|(?<!pri )\budrzb|sluzb\w+ vo verejnom zaujme|autobusovej doprav|\bsla zmluv|"
    r"vystrojn|poradensk|skenovaci|systemu parkdots|nizkoprahov|podpore a spolupraci|parkovisko tesco"
)
_LOAN = re.compile(r"\buver(?:u|e|om)?\b|\bnavratnej financnej")
_CITY_BUYS = re.compile(r"\bkup[aeu]\b|\bodkup|\bvykup|predaj mestu")
_CITY_SELLS = re.compile(r"\b(?:od)?predaj(?:a|u|om)?\b(?! vstupeniek| mestu)")
# Developers hand finished roads, pavements and greenery over to the city, usually for 1 euro.
_HANDOVER = re.compile(r"stavebn\w+ objekt|\bso \d|infrastruktur|\bchodnik|\bstavieb v ramci|vybudovan|skolaudovan")
_TRADED = {"Kúpna zmluva", "Zmluva o budúcej zmluve", "Iná zmluva"}
# CRZ often lists the city as the supplier of these although the city pays or no money changes hands.
_ANY_CONTENT = {
    "Iná zmluva", "Zmluva o spolupráci", "Memorandum o spolupráci",
    "Zmluva podľa § 51 Občianskeho zákonníka", "Zmluva podľa § 269 Obchodného zákonníka",
}
_REALLY_INCOME = re.compile(
    r"developer|polovn|\bdlhu|splatkov|parkovacich miest|reklamnej cinnosti|prenaj|\bnajom|\bnz\b|uzivan\w+ (?:nehnut|pozemk)|predaj"
)

# Free use, property given to a city organisation to manage, terms for employees.
_NO_PAYMENT = re.compile(r"vypozick|zveren\w+ (?:nehnutel\w+ )?majetku|kolektivn\w+ zmluv|mlcanlivost|osobnych udajov")
LEASE = "Nájomná zmluva"
_CITY_RENTS_FROM = re.compile(
    r"zeleznic|vodohospodarsk|sprava ciest|divadl|cirkev|biskupstv|farnost|fontana|pozemkovy fond|centrum podpornych|"
    r"trnavska cestna|sms ttsk|\bqex\b|stredna|obchodna akademia"
)
# Land under roads, cycle paths and the city's landfill in Boleráz, and rented equipment.
_CITY_RENTS = re.compile(
    r"pod (?:miest\w+ )?komun|cyklo|cyklist|\blavk|\bstko\b|pod skladkou|novovytvoren|(?:zmena|uctu) prenajimatela|80 parkovac|"
    r"majetkopravn|\bmpu\b|nakladneho vozidla|marianum|pristroj|casenkov|uskladnen"
)
_CITY_LETS = re.compile(r"sedeni|\bstank|\bpredajn\w+ stan|stavenisk|reklamn\w+ zariad|\bgaraz|\bstlp")
_PROPERTY = re.compile(
    r"pozem|\bparc|\bbyt|nehnut|podiel|\bkz\b|objekt|vlastnick|prevod|\bvb\b|bremen|uzn\b|\bmz\b|urovnan|zapocit|"
    r"\bples\b|minitrnava|koncert|reklam|propagac|vstupen|pokut|nahrad|zamen|vlastn|nebytov|bez\w*platn"
)
_BILLING_PERIOD = timedelta(days=400)


def direction(kind: str, subject: str, parties: list[Party], city_side: str | None, billed: bool = False) -> str:
    """'spending', 'income', 'neither' or 'unclear' from the city's point of view.

    What the subject says goes before the city's side in CRZ, which is often wrong: recipients of
    city grants list the city as supplier, and the city lists itself as buyer of a state grant.
    `billed` says that the partner sent the city an invoice after signing.
    """
    text = fold(subject)
    if _CITY_BUDGET in text:
        return "spending"
    is_grant = kind == GRANT or _GRANT_WORDS.search(text)
    if is_grant and any(_FUNDERS.search(fold(p.name)) for p in parties if not p.is_private):
        return "income"
    if _CITY_EARNS.search(text):
        return "income"
    if kind == "Banková zmluva" or _LOAN.search(text):  # borrowed money
        return "neither"
    if kind in _TRADED and "bremen" not in text[:40]:
        buys, sells = _CITY_BUYS.search(text), _CITY_SELLS.search(text) and not _HANDOVER.search(text)
        if bool(buys) != bool(sells):
            return "spending" if buys else "income"
    # Longer subjects of sales and leases also mention an earlier free loan.
    if kind == "Zmluva o výpožičke" or (kind not in ("Kúpna zmluva", "Zmluva o budúcej zmluve") and _NO_PAYMENT.search(text[:50])):
        return "neither"
    if kind == LEASE:
        return _lease(text, parties, city_side)
    if kind == GRANT or kind in _SPENDING:
        return "spending"
    says_income = _REALLY_INCOME.search(text)
    if kind in _ANY_CONTENT | {"Kúpna zmluva", "Darovacia zmluva"} and not says_income and (is_grant or _CITY_PAYS.search(text)):
        return "spending"
    if kind in ("", "Dodatok") and is_grant:
        return "spending"
    if city_side == "supplier":
        return "unclear" if kind in _ANY_CONTENT and not says_income else "income"
    either_way = kind in _EITHER_WAY or (kind in ("", "Dodatok") and _EITHER_WAY_WORDS.search(text))
    if city_side == "buyer" and not either_way:
        return "spending"
    if billed and kind in _ANY_CONTENT - {"Zmluva o spolupráci"} | {"Kúpna zmluva"} and not says_income and not _PROPERTY.search(text):
        return "spending"
    return "unclear"


def _lease(text: str, parties: list[Party], city_side: str | None) -> str:
    """The city is the landlord in 19 of 20 leases where CRZ states the side."""
    if _CITY_LETS.search(text) or city_side == "supplier":
        return "income"
    if _CITY_RENTS.search(text) or any(_CITY_RENTS_FROM.search(fold(p.name)) for p in parties):
        return "spending"
    return "unclear" if city_side == "buyer" else "income"


def _days_apart(a: date | None, b: date | None) -> int:
    return abs((a - b).days) if a and b else 10**6


def _name_words(parties: list[Party]) -> set[str]:
    """Words of the names without short ones such as Ing."""
    return {word for p in parties for word in re.findall(r"\w{4,}", fold(p.name))}


def _same_contract(contract: dict, record: dict) -> bool:
    """Number and year are equal. Exclude another publisher that uses the same number."""
    icos = {p.ico for p in contract["parties"] if p.ico}
    theirs = {p.ico for p in record["parties"] if p.ico}
    if theirs and icos:
        return bool(theirs & icos)
    ours, other = _name_words(contract["parties"]), _name_words(record["parties"])
    if ours and other and not ours & other:
        return False
    return _days_apart(contract["signed"] or contract["published"], record["signed"]) <= 60


def _prepare(record: dict) -> dict:
    out = dict(record)
    out["amount"] = Decimal(record["amount"]) if record["amount"] else None
    for field in ("signed", "published"):
        out[field] = date.fromisoformat(record[field]) if record[field] else None
    out["parties"] = [make_party(ico, name) for ico, name in crz.parties(record)]
    return out


def _attach(contract: dict, record: dict, city_copy: bool) -> None:
    """Add a CRZ record to its contract. Only the city's own copy tells which side the city is on:
    the other party's copy often has the sides swapped."""
    contract["private_names"] += [p.name for p in record["parties"] if p.is_private]
    if contract["crz_id"] is None:
        contract["crz_id"] = record["id"]
        contract["crz_amount"] = record["amount"]
        contract["city_side"] = record["city_side"] if city_copy else None
        contract["cancelled"] = record["cancelled"]
    if contract["amount"] is None and record["amount"] is not None:
        contract["amount"], contract["amount_source"] = record["amount"], "crz"


def _from_record(record: dict) -> dict:
    when = record["signed"] or record["published"]
    return {
        "id": f"crz-{record['id']}",
        "year": when.year if when else None,
        "number": record["number"],
        "type": "Dodatok" if record["amendment"] else "",
        "subject": clean(record["subject"]),
        "parties": record["parties"],
        "signed": record["signed"],
        "published": record["published"],
        "amount": record["amount"],
    }


def merge(city_contracts: list[dict], crz_records: list[dict], invoices: list[dict] = ()) -> list[dict]:
    contracts, by_number, by_deal = [], {}, {}

    def index(contract: dict) -> None:
        for party in contract["parties"]:
            if party.ico and contract["amount"]:
                by_deal.setdefault((party.ico, contract["amount"]), []).append(contract)

    def add(contract: dict, source: str) -> None:
        contract |= {
            "amount_source": source if contract["amount"] is not None else None,
            "crz_id": None, "crz_amount": None, "city_side": None, "cancelled": False,
            "private_names": [p.name for p in contract["parties"] if p.is_private],
        }
        contracts.append(contract)
        index(contract)

    for contract in city_contracts:
        contract = dict(contract)
        add(contract, "city")
        by_number[f"{contract['number']}/{contract['year']}"] = contract

    def same_number(record: dict) -> dict | None:
        match = by_number.get(record["number"].replace(" ", ""))
        return match if match and _same_contract(match, record) else None

    # Valid records before cancelled ones, and the city's own copies before those of other parties.
    prepared = [(record, same_number(record)) for record in map(_prepare, crz_records)]
    for record, match in sorted(prepared, key=lambda x: (x[0]["cancelled"], x[1] is None, x[0]["id"])):
        city_copy = match is not None
        # The other party may publish the same contract under its own number.
        if match is None:
            deals = [c for p in record["parties"] for c in by_deal.get((p.ico, record["amount"]), [])]
            closest = min(deals, key=lambda c: _days_apart(c["signed"], record["signed"]), default=None)
            if closest and _days_apart(closest["signed"], record["signed"]) <= 7:
                match = closest
        if match is None:
            match = _from_record(record)
            add(match, "crz")
            city_copy = True  # the only copy there is
        amount_was_missing = match["amount"] is None
        _attach(match, record, city_copy)
        if amount_was_missing:
            index(match)

    bills = {}
    for invoice in invoices:
        if invoice["party"].ico and invoice["date"] and invoice["amount"] and invoice["amount"] > 0:
            bills.setdefault(invoice["party"].ico, []).append(invoice["date"])
    for days in bills.values():
        days.sort()

    def billed(contract: dict) -> bool:
        signed = contract["signed"] or contract["published"]
        for party in contract["parties"] if signed else ():
            days = bills.get(party.ico, [])
            index = bisect_left(days, signed)
            if index < len(days) and days[index] - signed <= _BILLING_PERIOD:
                return True
        return False

    for contract in contracts:
        contract["direction"] = direction(
            contract["type"], contract["subject"], contract["parties"], contract["city_side"], billed(contract)
        )
    return contracts
