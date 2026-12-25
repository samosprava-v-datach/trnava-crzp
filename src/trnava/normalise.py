"""Turn source text into typed values and remove names of private persons."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

HIDDEN = "Fyzická osoba alebo neoverený subjekt"
WITHHELD = "Podrobnosti nezverejňujeme"
REDACTED = "[skryté]"

# Case-sensitive: "MgA. Silvia" must not read as "a. s.".
_COMPANY_FORM = re.compile(
    r"\b(?:GmbH|Kft|KFT|Ltd|LTD|Limited|Inc|LLC|KG|B\.\s?V|S\.\s?A|S\.\s?p\.\s?A|Sp\.\s?z\s?o\.\s?o|"
    r"s\.\s?r\.\s?o|a\.\s?s|n\.\s?o|o\.\s?z|v\.\s?o\.\s?s|z\.\s?s)\b"
)
_INSTITUTION = re.compile(
    r"\b(?:univerzit[ay]|ministerstvo|gymnazium|okresny urad|(?:zakladna|materska|stredna|vysoka|spojena)\b.*\bskola)\b"
)
_NOT_A_NAME = {"", "neuvedene", "neuvedeny", "-"}


@dataclass(frozen=True)
class Party:
    ico: str | None
    name: str
    is_private: bool

    @property
    def label(self) -> str:
        return HIDDEN if self.is_private else self.name


def _fold_char(char: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", char) if not unicodedata.combining(c)).lower()


def fold(text: str) -> str:
    return " ".join(_fold_char(text).split())


def clean(text: str) -> str:
    return " ".join(text.split())


def parse_amount(text: str) -> Decimal | None:
    try:
        return Decimal(re.sub(r"[\s€]", "", text).replace(",", "."))
    except InvalidOperation:
        return None


def parse_date(text: str) -> date | None:
    try:
        return datetime.strptime(text.strip(), "%d.%m.%Y").date()
    except ValueError:
        return None


def valid_ico(text: str) -> str | None:
    """Return the 8-digit IČO, or None when the check digit does not match."""
    text = text.strip()
    if not re.fullmatch(r"[0-9]{6,8}", text):
        return None
    ico = text.zfill(8)
    remainder = sum(int(d) * w for d, w in zip(ico, range(8, 1, -1))) % 11
    if ico == "00000000" or int(ico[7]) != (11 - remainder) % 10:
        return None
    return ico


def is_organisation_name(name: str) -> bool:
    return bool(_COMPANY_FORM.search(name) or _INSTITUTION.search(fold(name)))


def make_party(ico: str, name: str) -> Party:
    # "Jana Vzorová." must not look like an academic title.
    name = re.sub(r"(\w{5,})\.$", r"\1", clean(name))
    number = valid_ico(ico)
    return Party(number, name, not (number or is_organisation_name(name)))


def parse_parties(text: str) -> list[Party]:
    parties = []
    for line in re.split(r"[\r\n]+", text):
        match = re.fullmatch(r"\s*(?:IČO:\s*(\S*)\s)?(.*?),?\s*", line)
        ico, name = match[1] or "", match[2]
        if fold(name) not in _NOT_A_NAME:
            parties.append(make_party(ico, name))
    return parties


def _name_patterns(names: list[str]) -> tuple[list[str], list[str]]:
    """Folded regex parts: distinctive name words, and short first names such as Ján."""
    long, short = set(), set()
    for name in names:
        # Academic titles contain a dot or follow a comma.
        words = [w for w in _fold_char(name.split(",")[0]).split() if "." not in w]
        parts = re.findall(r"[a-z]+", " ".join(words))
        for index, part in enumerate(parts):
            stem = re.sub(r"(?:ova|a|e|i|o|u|y)$", "", part)
            # Hronec, Hronca; Kubíček, Kubíčka; Pavol, Pavla
            shortened = re.sub(r"[eo]([bcdfghklmnprstvz])$", r"\1", part)
            if shortened != part and len(shortened) >= 3:
                long.add(shortened + "[a-z]{1,3}")
            if len(stem) >= 4:
                long.add(stem + "[a-z]{0,4}")
            elif part.endswith("ova"):
                long.add(stem + "ov[a-z]{1,2}")
            elif index == len(parts) - 1 and len(part) >= 2:
                long.add(part + "[a-z]{0,2}")
            elif len(part) >= 2:
                short.add(part + "[a-z]{0,3}")
    return sorted(long), sorted(short)


def redact(text: str, names: list[str]) -> str:
    """Hide the given names in text, in any case, spelling or common Slovak inflection.

    Short words are hidden only next to a distinctive one, so "Ján" does not
    also remove "január".
    """
    long, short = _name_patterns(names)
    if not long and not short:
        return text
    folded, origin = [], []
    for index, char in enumerate(text):
        for c in _fold_char(char):
            folded.append(c)
            origin.append(index)
    word = "|".join(long + short)
    anchor = "|".join(long) or word
    gap = r"[\s,._-]{1,3}"
    pattern = re.compile(
        rf"(?<![a-z])(?:(?:{word})(?![a-z]){gap})*(?:{anchor})(?![a-z])(?:{gap}(?:{word})(?![a-z]))*"
    )
    out, last = [], 0
    for match in pattern.finditer("".join(folded)):
        start, end = origin[match.start()], origin[match.end() - 1] + 1
        out += [text[last:start], REDACTED]
        last = end
    return "".join(out) + text[last:]
