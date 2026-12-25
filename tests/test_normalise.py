import re
from datetime import date
from decimal import Decimal

import pytest

from trnava.normalise import (
    HIDDEN,
    fold,
    make_party,
    parse_amount,
    parse_date,
    parse_parties,
    redact,
    valid_ico,
)


def test_fold_removes_diacritics_case_and_extra_space():
    assert fold("  Údržba\r\n  ZELENE ") == "udrzba zelene"


@pytest.mark.parametrize(
    "text, value",
    [
        ("  1 340,70", Decimal("1340.70")),
        ("5\u00a0459\u00a0000,00 €", Decimal("5459000.00")),
        ("-12,5", Decimal("-12.5")),
        ("0,00", Decimal("0.00")),
        ("", None),
        ("neznáma", None),
    ],
)
def test_parse_amount(text, value):
    assert parse_amount(text) == value


def test_parse_date():
    assert parse_date("23.12.2026") == date(2026, 12, 23)
    assert parse_date("") is None
    assert parse_date("31.02.2026") is None


@pytest.mark.parametrize(
    "text, value",
    [
        ("00313114", "00313114"),
        ("313114", "00313114"),
        (" 44102771   ", "44102771"),
        ("44102772", None),  # wrong check digit
        ("8001011234", None),  # shape of a birth number
        ("00000000", None),
        ("", None),
    ],
)
def test_valid_ico(text, value):
    assert valid_ico(text) == value


def test_party_without_valid_ico_is_hidden():
    party = make_party("8001011234", "Jana Vzorová")
    assert party.is_private and party.ico is None and party.label == HIDDEN


def test_foreign_company_without_ico_stays_visible():
    party = make_party("DE123456789", "Ledacolor GmbH")
    assert not party.is_private and party.label == "Ledacolor GmbH"


@pytest.mark.parametrize("name", ["Slovenská technická univerzita v Bratislave", "Základná škola s materskou školou",
                                  "Ministerstvo vnútra SR", "Okresný úrad Trnava"])
def test_public_institution_without_ico_stays_visible(name):
    assert not make_party("", name).is_private


@pytest.mark.parametrize("name", ["Ján Školník", "Vincent Úradník", "Mária Univerzálna"])
def test_surname_similar_to_an_institution_is_hidden(name):
    assert make_party("", name).is_private


def test_title_is_not_mistaken_for_a_company_form():
    assert make_party("", "MgA. Silvia Vzorová").is_private


def test_parse_parties_mixes_companies_and_people():
    text = "IČO: 44102771 TT-IT, s.r.o.,\rIng. Ján Vzorový,\rMária Vzorová"
    parties = parse_parties(text)
    assert [(p.ico, p.name, p.is_private) for p in parties] == [
        ("44102771", "TT-IT, s.r.o.", False),
        (None, "Ing. Ján Vzorový", True),
        (None, "Mária Vzorová", True),
    ]
    assert parse_parties("") == []


@pytest.mark.parametrize(
    "text",
    [
        "Nájomná zmluva - Katarína Zärgová",
        "ZÁRGOVÁ_POROTCA_ZMLUVA",
        "Zmluva s Katarínou Zärgovou",
        "Dohoda pre p. Zärgovú",
        "zargova katarina",
    ],
)
def test_redact_finds_other_spellings_of_the_name(text):
    out = fold(redact(text, ["Mgr. art. Katarína Zärgová, PhD."]))
    assert "zarg" not in out and "katarin" not in out


@pytest.mark.parametrize(
    "name, text",
    [
        ("Pavol Hronec", "Nájom pozemku - p. Hronca, Trnava"),
        ("Pavol Hronec", "Zmluva s Pavlom Hroncom"),
        ("Martin Kubíček", "Dohoda - Kubíčka Martin"),
        ("Jozef Švec", "Pre Jozefa Švca"),
    ],
)
def test_redact_finds_surnames_that_drop_a_vowel(name, text):
    assert not re.search("hron|kubi|svc", fold(redact(text, [name])))


def test_redact_keeps_the_rest_and_short_first_names_do_not_eat_months():
    text = "Nájom bytu za január 2026 - Ján Vzorový"
    assert redact(text, ["Ján Vzorový"]) == "Nájom bytu za január 2026 - [skryté]"


def test_redact_without_names_returns_text_unchanged():
    assert redact("Oprava ciest", []) == "Oprava ciest"


def test_redact_hides_short_surnames_on_their_own():
    assert redact("KZ - Ing. Andriana Rysová, MZ 1", ["Adriana Rysová"]) == "KZ - Ing. Andriana [skryté], MZ 1"
    assert redact("Nájom - p. Bak", ["Peter Bak"]) == "Nájom - p. [skryté]"
