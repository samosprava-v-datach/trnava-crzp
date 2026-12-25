import json
from collections import Counter
from datetime import date

import pytest
import samples as s

from trnava import crz, importer, privacy, site
from trnava.normalise import HIDDEN, WITHHELD, Party

FIRM, TRADER, UNKNOWN, CLUB = "31449697", "44102771", "36277215", "35697270"
COMPANIES = {FIRM: {"form": "112"}, TRADER: {"form": "101"}, CLUB: {"form": "701"}}


@pytest.mark.parametrize("party, named", [
    (Party(FIRM, "Jana Vzorová", False), True),  # the register says it is a company
    (Party(TRADER, "Vzor, s.r.o.", False), False),  # and that this is a sole trader
    (Party(UNKNOWN, "Vzor, s.r.o.", False), True),
    (Party(UNKNOWN, "Ján Vzorový - Elektro", False), False),
    (Party(UNKNOWN, "Elektro Vzor", False), False),  # nothing proves an organisation
    (Party(None, "Jana Vzorová", True), False),
])
def test_only_a_proven_organisation_is_named(party, named):
    assert privacy.may_be_named(party, COMPANIES, set()) is named


def test_a_company_can_be_hidden_on_request(tmp_path):
    (tmp_path / "blocked.txt").write_text(f"# asked in May\n{FIRM}  # letter\n", encoding="utf-8")
    assert not privacy.may_be_named(Party(FIRM, "Vzor, s.r.o.", False), COMPANIES, privacy.blocked(tmp_path))
    assert privacy.blocked(tmp_path / "missing") == set()


@pytest.mark.parametrize("text", [
    "Prednáška Ing. arch. Vzorová, PhD.", "Nájom - p. Vzorová", "pre pani Vzorovú", "Kvety Vzorová Jana", "Odmena Jánovi Vzorovému",
    "Kontakt vzorova@example.sk", "tel. 0905 123 456", "+421 905 123 456", "r. č. 800101/1234", "účet 1234567890/0900",
    "SK31 1200 0000 1987 4263 7541", "Mgr. Vzorová a Mgr. Vzorová",
])
def test_persons_and_contacts_are_removed_from_a_text(text):
    out = privacy.scrub(text, set())
    assert "vzorov" not in out.lower() and not any(part in out for part in ("905", "0101", "567", "4263"))


@pytest.mark.parametrize("text", [
    "Oprava chodníka na Ulici Jána Bottu", "ZŠ Jána Bottu 27", "Divadlo Jána Palárika", "Zmluva č. 123456/2026", "parc. č. 520/3",
    "Š. p. Bratislava", "Údržba siete január 2026", "Mesto Trnava", "Dodávka plynu", "",
])
def test_ordinary_texts_stay(text):
    assert privacy.scrub(text, set()) == text


@pytest.mark.parametrize("text, expected", [
    ("Úhrada - Vzorová, Skúšobný - účasť na seminári", "Úhrada - [skryté] - účasť na seminári"),  # surnames alone
    ("zastupovanie vo veci Xenia Vzorová c/a Mesto Trnava", "zastupovanie vo veci [skryté] c/a Mesto Trnava"),
    ("vystúpenie V. Vzorovej", "vystúpenie [skryté]"),
    ("VZOROVÁ - nájom", "[skryté] - nájom"),
    ("škola a Jana", "škola a [skryté]"),
    ("Kollárova, Kollárová", "Kollárova, [skryté]"),
])
def test_an_unknown_capitalised_word_is_hidden(text, expected):
    unknown = Counter()
    assert privacy.scrub(text, set(), unknown=unknown) == expected and unknown


def test_words_of_the_organisation_stay():
    assert privacy.scrub("Servis Xylonit", set(), "Xylonit, s.r.o.") == "Servis Xylonit"


def test_the_plate_of_a_towed_car_is_hidden():
    assert privacy.scrub("odťah vozidla s EČV: XX123YY", set()) == "odťah vozidla s EČV: [skryté]"
    assert privacy.scrub("oprava XX 123 YY", set()) == "oprava XX 123 YY"


def test_a_known_person_is_removed_in_other_forms():
    known = privacy.pairs(["Ing. Eva Skúšobná - Elektro"])
    assert "Skúšob" not in privacy.scrub("Dohoda s Evou Skúšobnou", known)


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    """The firm stays, the sole trader and the unknown supplier do not."""
    root = tmp_path_factory.mktemp("data")
    contracts = s.export(s.CONTRACT_COLS, [
        ["2026", "501", "Zmluva o dielo", "Tajný predmet jeden", f"IČO: {TRADER} Ján Vzorový - Elektro", "02.03.2026", "03.03.2026", "111,11"],
        ["2026", "502", "Zmluva o dielo", "Oprava strechy, Ján Vzorový", f"IČO: {FIRM} Vzor, s.r.o.", "02.03.2026", "03.03.2026", "222,22"],
        ["2026", "503", "Zmluva o dielo", "Tajný predmet dva", f"IČO: {FIRM} Vzor, s.r.o.,\rJana Vzorová", "02.03.2026", "03.03.2026", "333,33"],
        ["2026", "504", "Zmluva o dielo", "Tajný predmet tri", f"IČO: {UNKNOWN} Elektro Neznámy", "02.03.2026", "03.03.2026", "444,44"],
        ["2026", "505", "Zmluva o dielo", "Tajný predmet štyri", "", "02.03.2026", "03.03.2026", "555,55"],
    ])
    orders = s.export(s.ORDER_COLS, [
        ["77001", TRADER, "Ján Vzorový - Elektro", "10,00", "10.01.2026", "Tajný odpad", "", "0"],
        ["77002", FIRM, "Vzor, s.r.o.", "20,00", "10.01.2026", "Odvoz odpadu", "", "0"],
        ["77003", CLUB, "Kapela, Ján Vzorový, Tajná 40, Trnava", "40,00", "10.01.2026", "Koncert", "", "0"],
        ["77004", FIRM, "Vzor, s.r.o.-Ing. Vzorová", "50,00", "10.01.2026", "Preplatenie liekov Jana Vzorová", "", "0"],
        ["77005", FIRM, "Vzor, s.r.o.-Ing. Vzorová", "60,00", "10.01.2026", "tajný pobyt", "", "0"],
        ["77006", FIRM, "Vzor, s.r.o.-Ing. Vzorová", "70,00", "10.01.2026", "nákup liekov", "", "0"]])
    (root / "hide.txt").write_text("objednavka 77005  # letter\n", encoding="utf-8")
    invoices = s.export(s.INVOICE_COLS, [
        ["88001", TRADER, "Ján Vzorový - Elektro", "15.01.2026", "10,00", "Tajný odpad", "Tajná 1", "77001", "0"],
        ["88002", FIRM, "Vzor, s.r.o.", "15.01.2026", "20,00", "Odvoz odpadu", "Tajná 2", "77002", "0"],
        ["88003", FIRM, "Vzor, s.r.o.", "15.01.2026", "30,00", "Odvoz odpadu", "Tajná 2", "77001", "0"]])
    grants = s.export(s.GRANT_COLS, [
        ["1", "2026", "šport", "Jana Vzorová", "Tajný projekt", "Schválená", "", "5,00", "5,00", "", ""],
        ["2", "2026", "šport", "Šachový klub Trnava", "Turnaj, Jana Vzorová", "Schválená", "", "6,00", "6,00", "", ""]])

    def registers(folder, icos):
        folder.mkdir()
        (folder / "companies.json").write_text(json.dumps(COMPANIES), encoding="utf-8")

    crz.sync(root / "crz", date(2026, 3, 4), date(2026, 3, 4), lambda d: s.crz_zip(
        s.crz_record(7001, "501/2026", s.CITY, (TRADER, "Ján Vzorový - Elektro"), total="111.11", file_title="Tajný súbor"),
        s.crz_record(7002, "502/2026", s.CITY, (FIRM, "Vzor, s.r.o."), total="222.22", file_title="Tajný súbor")))
    importer.run(root, sync_registers=registers,
                 fetch={"contracts": contracts, "orders": orders, "invoices": invoices, "grants": grants}.__getitem__)
    out = tmp_path_factory.mktemp("web") / "site"
    site.build(root, out)
    return out


def everything(pages):
    return {p.relative_to(pages).as_posix(): p.read_text(encoding="utf-8") for p in pages.rglob("*") if p.is_file() and p.suffix != ".woff2"}


def test_nothing_about_a_person_is_published(pages):
    for name, text in everything(pages).items():
        for secret in ("Vzorov", "Neznámy", "Tajn", "tajn", TRADER, UNKNOWN, "77001", "77004", "77005", "88001", "7001", "2026-501", "2026-503"):
            assert secret not in text, (name, secret)


def test_a_hidden_record_keeps_its_amount_type_and_topic(pages):
    rows = json.loads((pages / "data" / "2026.json").read_text(encoding="utf-8"))
    hidden = [r for r in rows if r[4] == WITHHELD]
    assert sorted(r[5] for r in hidden) == [1000, 1000, 5000, 6000, 11111, 33333, 44444, 55555]
    assert all(r[1].startswith("s-") and r[2] == "" for r in hidden)
    invoice, = [r for r in hidden if r[0] == 2]
    assert invoice[8] == {"topic": "odpad"}
    assert any(r[7] == "Zmluva o dielo" and not r[8].get("crz") for r in hidden)


def test_a_company_keeps_its_records_and_source(pages):
    rows = {r[1]: r for r in json.loads((pages / "data" / "2026.json").read_text(encoding="utf-8"))}
    assert rows["2026-502"][4] == "Oprava strechy, [skryté]" and rows["2026-502"][8]["crz"] == 7002
    assert rows["2026-88002"][8]["order"] == "77002"
    assert rows["77006"][4] == "nákup liekov"  # nobody is named
    assert "order" not in rows["2026-88003"][8]  # the order belongs to another supplier
    assert "noindex" in (pages / "dodavatel" / FIRM / "index.html").read_text(encoding="utf-8")


def test_an_association_is_named_without_its_contact_person(pages):
    assert "<h1>Kapela</h1>" in (pages / "dodavatel" / CLUB / "index.html").read_text(encoding="utf-8")


def test_grants_hide_the_person_and_the_project(pages):
    text = (pages / "data" / "dotacie.json").read_text(encoding="utf-8")
    assert WITHHELD in text and "Turnaj, [skryté]" in text and HIDDEN not in text


def test_the_site_judges_nobody(pages):
    for name, text in everything(pages).items():
        for word in ("upozorneni", "Oplatí sa preveriť", "dlžník", "spoľahliv", "Sociálna poisťovňa", "Finančná správa", "zánik"):
            assert word not in text, (name, word)


HELD = privacy.review_code("objednavka", "1", "Oprava strechy, [skryté]")
PLAIN = privacy.review_code("objednavka", "1", "Oprava strechy")


@pytest.mark.parametrize("subject, decided, visible, waits", [
    ("Oprava strechy, Vzorová", {}, False, True),
    ("Oprava strechy, Vzorová", {HELD: "publish"}, True, False),
    ("Oprava strechy, Vzorová", {HELD: "withhold"}, False, False),
    ("Oprava okna, Vzorová", {HELD: "publish"}, False, True),  # another text needs its own decision
    ("Oprava strechy", {}, True, False),
    ("Oprava strechy", {PLAIN: "withhold"}, False, False),
    ("Oprava strechy, Vzorová", None, True, False),
])
def test_a_record_with_a_hidden_word_waits_for_a_decision(subject, decided, visible, waits):
    row = {"id": "1", "number": "1", "year": 2026, "subject": subject, "party": Party(FIRM, "Vzor, s.r.o.", False)}
    _, held = privacy.protect([], [row], [], COMPANIES, set(), b"key", Counter(), set(), decided)
    assert (row["subject"] != WITHHELD) is visible and row["id"].startswith("s-") is not visible
    assert bool(held) is waits and "Vzorov" not in row["subject"]


def test_decisions_are_read_from_the_private_file(tmp_path):
    assert privacy.decisions(tmp_path) is None
    (tmp_path / "reviewed.txt").write_text("abc publish\nabc withhold\n", encoding="utf-8")
    assert privacy.decisions(tmp_path) == {"abc": "withhold"}  # the last one counts
