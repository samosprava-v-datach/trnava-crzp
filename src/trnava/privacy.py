"""Decide who may be named and remove what could identify a person.

Only organisations are named. A sole trader is a natural person, so the rules
treat it like any other person. A record with a hidden party keeps its date,
type, topic and amount, because the totals need them, and loses the rest.
"""

import hashlib
import hmac
import re
import secrets
from collections import Counter
from pathlib import Path

from trnava.normalise import (REDACTED, WITHHELD, Party, fold, is_organisation_name, redact)
from trnava.registers import NATURAL_PERSON

# Common Slovak first names, used to find persons who are mentioned only in a text.
_FIRST_NAMES = """
adam adrian adriana agata agnesa albert albin alena alexander alexandra alfonz alica alojz alzbeta anastazia andrea andrej
anna anton antonia augustin barbora beata blanka blazej bohumil bohus boris bozena branislav cecilia dagmar dalibor dana
daniel daniela darina david denis denisa diana dominik dominika dorota drahomir dusan edita eduard elena eliska emil
emilia erik erika ernest eugen eva filip filoména frantisek frantiska gabriel gabriela gejza gustav hana hedviga helena
henrieta igor ignac imrich ingrid irena iveta ivan ivana ivica izabela jakub jan jana jarmila jaromir jaroslav jaroslava
jolana jozef jozefa jozefina julia julius juraj kamil kamila karla karol karolina katarina klaudia kornelia kristian kristina
kvetoslava ladislav lea lenka leopold linda lubica lubomir lubomira lubos lucia ludmila ludovit lukas lydia magdalena
marcel marcela marek marka margareta margita maria marian mariana marianna marika mario marta martin martina matej matus
maximilian michaela michal milada milan milena miloslav milos miriam miroslav miroslava monika nadezda natalia nina
norbert oldrich olga oliver oliver ondrej otto patricia patrik paulina pavel pavla pavol peter petra radoslav radovan
rastislav renata richard robert roman romana rudolf samuel sandra silvester silvia simon simona slavomir sofia stanislav
stanislava stefan stefania svetlana tamara tatiana tereza terezia tibor tomas vaclav valentin valeria vendelin vera
veronika viera viktor viktoria viliam vincent viola vladimir vladimira vlasta vojtech zdenek zdenka zdenko zita zlatica
zofia zora zuzana
""".split()

_ENDING = re.compile(r"(?:ovej|ovou|ovu|ova|ovi|ovia|om|ou|ho|mu|ej|a|e|i|o|u|y)$")
# "Vzor s.r.o.-Ing. Vzorová"
_CONTACT_PERSON = re.compile(r"\s*[-–]\s*(?:Ing|Mgr|JUDr|MUDr|MVDr|PhDr|PaedDr|RNDr|Bc|doc|prof)\..*$")
_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
_LETTERS = re.compile(r"[^\W\d_]+")
_TITLE = r"(?:Ing|Mgr|MgA|JUDr|MUDr|MVDr|MDDr|PhDr|PhMr|PharmDr|PaedDr|RNDr|RSDr|ThDr|ThLic|Bc|BcA|Dr|doc|Doc|prof|Prof|akad|arch|art)"
# "Ing. arch. Jana Vzorová", "p. Vzorová", "pani Vzorovej". Three capitalised words at most.
_TITLED = re.compile(
    rf"(?:(?<!\w){_TITLE}\.\s?(?:{_TITLE}\.\s?)*|(?<![\w.])(?<![šŠsSonr]\.\s)[Pp]\.\s?|(?<!\w)[Pp](?:ani|án|ána|ánom|ánovi|aní|anej)\s)"
    r"((?:[^\W\d_a-záäčďéíĺľňóôŕšťúýž][^\W\d_]*[a-záäčďéíĺľňóôŕšťúýž][^\W\d_]*[\s,-]*){1,3})"
)
_CONTACT = re.compile(
    r"[\w.+-]+@[\w-]+\.[\w.]+"  # e-mail
    r"|(?<!\d)(?:\+421|00421|0)[\s/]?9\d{2}[\s/]?\d{3}[\s/]?\d{3}(?!\d)"  # mobile phone
    r"|(?<!\w)SK\d{2}(?:\s?\d{4}){5}(?!\d)"  # IBAN
    r"|(?<!\d)\d{2}[0156]\d[0-3]\d\s?/\s?\d{3,4}(?!\d)"  # birth number
    r"|(?<!\d)(?:\d{1,6}-)?\d{6,10}/(?!19\d\d|20\d\d)\d{4}(?!\d)"  # bank account
)
_PLATE = re.compile(r"(?<![A-Z])[A-Z]{2}[\s-]{0,2}\d{3}\s?[A-Z]{2}(?![A-Za-z])")
# With a hidden name in the text, the number of the record would still lead to a patient, a pupil, a deceased person or a litigant.
_ONE_PERSON = re.compile(
    r"\bliek(?:y|ov)?\b|ockovan|\binternat(?:e|u)?\b|zomrel|zosnul|pohreb|\bc/a\b|exekuc|\btrovy konania\b"
)
# Streets, schools and theatres carry names of historical persons.
_PLACE = re.compile(r"^(?:ul|ulic\w*|nam|namest\w*|skol\w*|zs|ms|gymnaz\w*|divadl\w*|galeri\w*|stredisk\w*|kniznic\w*|univerzit\w*|sv|svat\w*|cen\w*|pamatnik\w*|park\w*)$")


def _stem(word: str) -> str:
    folded = fold(word)
    short = _ENDING.sub("", folded)
    return short if len(short) >= 2 else folded  # Eva, Evy, Evou


_FIRST = {_stem(name) for name in _FIRST_NAMES}
_LINES = [line for line in Path(__file__).with_name("words.txt").read_text(encoding="utf-8").split("\n") if line[:1] != "#"]
_APPROVED = {line.lstrip("~") for line in _LINES}
_STREETS = {line[1:] for line in _LINES if line[:1] == "~"}  # "Kollárova", but not the surname "Kollárová"
_REPEATED = re.compile(rf"(?:\b[^\W\d_]{{1,2}}\.\s?)?{re.escape(REDACTED)}(?:[\s,-]+{re.escape(REDACTED)})*")


def key(root: Path) -> bytes:
    """Secret that keeps the addresses of hidden records stable and impossible to trace back."""
    path = root / "record.key"
    if not path.exists():
        path.write_text(secrets.token_hex(32), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip().encode()


def _private_lines(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return [line.split("#")[0].strip() for line in lines if line.split("#")[0].strip()]


def blocked(root: Path) -> set[str]:
    """IČOs hidden on request, one per line. The file stays with the raw data and is never published."""
    return {line.zfill(8) for line in _private_lines(root / "blocked.txt")}


def withheld(root: Path) -> set[tuple[str, str]]:
    """Records hidden on request, from `hide.txt` in the data folder: "faktura 2026-15" or "objednavka 20260015".

    The ID is the one in the address of the record, because invoice numbers repeat every year.
    """
    return {tuple(line.split(maxsplit=1)) for line in _private_lines(root / "hide.txt")}


def may_be_named(party: Party, companies: dict[str, dict], hidden: set[str]) -> bool:
    """An organisation needs proof: its legal form in the register, or else its name."""
    if party.is_private or party.ico in hidden:
        return False
    form = companies.get(party.ico, {}).get("form")
    return form not in NATURAL_PERSON if form else is_organisation_name(party.name)


def _organisation(party: Party) -> Party:
    """The source can add a contact person and an address to the name of an association."""
    name = _CONTACT_PERSON.sub("", party.name)
    own, comma, rest = name.partition(",")
    return Party(party.ico, own if comma and persons(rest) else name, False)


def persons(text: str) -> list[tuple[str, str]]:
    """Neighbouring capitalised words of which one is a first name. Names of places are left alone."""
    words = [(m[0], m.start(), m.end()) for m in _WORD.finditer(text)]

    def follows(i: int) -> bool:
        """Word i + 1 continues word i with another capitalised word."""
        if i + 1 >= len(words):
            return False
        (a, _, end), (b, start, _) = words[i], words[i + 1]
        return a[0].isupper() and b[0].isupper() and len(a) > 2 and len(b) > 2 and not text[end:start].strip()

    found = []
    for i in range(len(words)):
        if not follows(i):
            continue
        a, b = words[i][0], words[i + 1][0]
        # "Vzorová Jana", but not the first two words of "Koncert Jana Vzorová"
        is_name = _stem(a) in _FIRST or (_stem(b) in _FIRST and not follows(i + 1))
        around = [fold(w) for w, _, _ in words[max(0, i - 1):i + 1]]
        if is_name and not any(map(_PLACE.match, around)):
            found.append((a, b))
    return found


def pairs(names: list[str]) -> set[frozenset[str]]:
    """Stems of first and last names of hidden persons, in any order."""
    return {frozenset(map(_stem, pair)) for name in names for pair in persons(name)}


def scrub(text: str, known: set[frozenset[str]], party: str = "", unknown: Counter | None = None) -> str:
    """Remove persons and contact details from the text of a record between organisations.

    A list of names can never be complete, so a capitalised word is published only
    when it is in words.txt or in the name of the organisation. The others are
    counted in `unknown`, so that a human can approve them.
    """
    if not text:
        return text
    text = _CONTACT.sub(REDACTED, text)
    if "odtah" in fold(text):  # a towed car usually belongs to a private person
        text = _PLATE.sub(REDACTED, text)
    text = _TITLED.sub(REDACTED + " ", text).strip()
    words = _WORD.findall(text)
    mentioned = [pair for pair in zip(words, words[1:]) if frozenset(map(_stem, pair)) in known]
    text = redact(text, [" ".join(pair) for pair in mentioned + persons(text)])
    own = {fold(word) for word in _LETTERS.findall(party)}

    def check(match: re.Match) -> str:
        word = match[0]
        # Short words in capitals are abbreviations such as DPH.
        if not word[0].isupper() or len(word) < 3 or (word.isupper() and len(word) < 5):
            return word
        # "Jana" is approved only as a part of a place, as in "Ulica Jána Bottu".
        before = _LETTERS.findall(match.string[max(0, match.start() - 30):match.start()])
        is_first_name = _stem(word) in _FIRST and not (before and _PLACE.match(fold(before[-1])))
        is_surname = fold(word) in _STREETS and word.lower().endswith("á")
        if fold(word) in own or (fold(word) in _APPROVED and not is_first_name and not is_surname):
            return word
        if unknown is not None:
            unknown[fold(word)] += 1
        return REDACTED

    return _REPEATED.sub(REDACTED, _LETTERS.sub(check, text))


def review_code(kind: str, id: str, text: str) -> str:
    """Names one published text. When the text changes, it needs a new decision."""
    return hashlib.sha256(f"{kind}/{id}/{text}".encode()).hexdigest()[:12]


def decisions(root: Path) -> dict[str, str] | None:
    """{code: "publish" or "withhold"} from `reviewed.txt` in the data folder, None without the file."""
    path = root / "reviewed.txt"
    return dict(line.split() for line in _private_lines(path)) if path.exists() else None


def _is_held(kind: str, row: dict, text: str, party: str, decided: dict[str, str] | None, held: list[str]) -> bool:
    """A hidden word means that the number of the record may lead to a person, so somebody has to look first."""
    if decided is None:
        return False
    code = review_code(kind, row["id"], text)
    if code not in decided and REDACTED in text:
        held.append("\t".join([code, f"{kind} {row['id']}", party, text, row["subject"]]))
    return decided.get(code, "withhold" if REDACTED in text else "publish") == "withhold"


def protect(contracts: list[dict], orders: list[dict], invoices: list[dict], companies: dict[str, dict],
            hidden: set[str], secret: bytes, unknown: Counter,
            withhold: set[tuple[str, str]],
            decided: dict[str, str] | None = None) -> tuple[set[frozenset[str]], list[str]]:
    """Hide persons in place. Returns the known names, for texts of other sources, and the records that wait for a decision."""
    def members(row: dict) -> list[Party]:
        return row["parties"] if "parties" in row else [row["party"]]

    everything = [("zmluva", r) for r in contracts] + [("objednavka", r) for r in orders] + [("faktura", r) for r in invoices]
    names = [p.name for _, row in everything for p in members(row) if not may_be_named(p, companies, hidden)]
    names += [name for row in contracts for name in row["private_names"]]
    known = pairs(names)
    held = []
    suppliers = {}  # of the published orders, which come before the invoices

    for kind, row in everything:
        safe = [_organisation(p) if may_be_named(p, companies, hidden) else Party(None, "", True) for p in members(row)]
        # CRZ can name a person whom the city's list leaves out.
        private = any(p.is_private for p in safe) or bool(row.get("private_names")) or not safe
        if not private:
            party = " ".join(p.name for p in safe)
            text = scrub(row["subject"], known, party, unknown)
            if ((kind, row["id"]) in withhold or REDACTED in text and _ONE_PERSON.search(fold(row["subject"]))
                    or _is_held(kind, row, text, party, decided, held)):
                private, safe = True, [Party(None, "", True)]
        if private:
            token = hmac.new(secret, f"{kind}/{row['id']}".encode(), hashlib.sha256).hexdigest()[:12]
            row |= {"id": f"s-{token}", "number": "", "subject": WITHHELD}
            if kind == "zmluva":
                row |= {"crz_id": None, "crz_amount": None, "amount_source": None}
                safe = safe if any(p.is_private for p in safe) else [*safe, Party(None, "", True)]
            if kind == "faktura":
                row["order_id"] = None
        else:
            row["subject"] = text
            if kind == "objednavka":
                suppliers[row["id"]] = row["party"].ico
            # A different IČO means a mistake in the order number. The site does not judge whose.
            if kind == "faktura" and suppliers.get(row["order_id"]) != row["party"].ico:
                row["order_id"] = None
        if kind == "zmluva":
            row["parties"] = list(dict.fromkeys(safe))
        else:
            row["party"] = safe[0]
    return known, held
