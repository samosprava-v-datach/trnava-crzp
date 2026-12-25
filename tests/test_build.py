from datetime import date
from decimal import Decimal

import duckdb
import pytest
import samples as s

from trnava import city, crz, importer, link, store
from trnava.normalise import Party


def merge(*records):
    return {c["id"]: c for c in link.merge(city.parse("contracts", s.CONTRACTS), crz.city_records(s.crz_zip(*records)))}


def test_crz_copy_is_merged_by_number_and_year():
    out = merge(s.crz_record(77, "10/2026", s.CITY, s.FCC, total="13000", file="a.pdf"))
    assert len(out) == 4
    c = out["2026-10"]
    assert (c["crz_id"], c["amount"], c["crz_amount"]) == (77, Decimal("12000.00"), Decimal("13000"))


def test_same_number_of_another_publisher_is_not_merged():
    out = merge(s.crz_record(78, "10/2026", s.TTSK, s.CITY, total="7", signed="2026-09-09"))
    assert out["2026-10"]["crz_id"] is None and out["crz-78"]["amount"] == Decimal("7")


def test_partner_that_bills_the_city_after_signing_is_paid_by_the_city():
    contracts = city.parse("contracts", s.export(s.CONTRACT_COLS, [
        ["2026", number, "Iná zmluva", subject, "IČO: 44102771 TT-IT, s.r.o.", day, day, "5 000,00"]
        for number, subject, day in (
            ("40", "Pripojenie do siete", "02.01.2026"),
            ("41", "Pripojenie do siete", "02.03.2026"),  # the invoices are older
            ("42", "ples 2026 - TT-IT", "02.01.2026"),  # a sponsor, although it also bills the city
        )
    ]))
    out = {c["number"]: c["direction"] for c in link.merge(contracts, [], city.parse("invoices", s.INVOICES))}
    assert out == {"40": "spending", "41": "unclear", "42": "unclear"}


@pytest.mark.parametrize(("partner", "expected"), [
    (("50349287", "Ministerstvo investícií SR"), None),
    (("", "Ing. Vzorová Jana"), 87),
    (("", ""), 87),  # CRZ does not name the partner
])
def test_partner_without_ico_is_compared_by_name(partner, expected):
    contracts = city.parse("contracts", s.export(s.CONTRACT_COLS, [
        ["2025", "370", "Iná zmluva", "Zmluva o výpožičke", "Ing. Jana Vzorová", "02.03.2025", "02.03.2025", ""]]))
    record = crz.city_records(s.crz_zip(s.crz_record(87, "370/2025", s.CITY, partner, total="617431", signed="2025-03-20")))
    assert link.merge(contracts, record)[0]["crz_id"] == expected


def test_second_publication_of_the_same_contract_is_not_counted_twice():
    ministry = ("50349287", "Ministerstvo investícií SR")
    out = merge(s.crz_record(79, "Z/ABC/1", ministry, s.CITY, total="500000.00", signed="2026-03-08"))
    assert len(out) == 4 and out["2026-12"]["crz_id"] == 79


def test_other_publishers_also_number_contracts_like_the_city():
    out = merge(s.crz_record(83, "37/2026", s.FCC, s.CITY, total="12000.00", signed="2026-03-04"))
    assert len(out) == 4 and out["2026-10"]["crz_id"] == 83


def test_copy_goes_to_the_contract_signed_closest():
    contracts = city.parse("contracts", s.export(s.CONTRACT_COLS, [
        ["2026", n, "Iná zmluva", "Reklama", "IČO: 31449697 FCC Trnava, s.r.o.", day, day, "5 000,00"]
        for n, day in (("20", "01.03.2026"), ("21", "06.03.2026"))
    ]))
    copy = crz.city_records(s.crz_zip(s.crz_record(84, "R-1", s.FCC, s.CITY, total="5000", signed="2026-03-05")))
    assert [(c["id"], c["crz_id"]) for c in link.merge(contracts, copy)] == [("2026-20", None), ("2026-21", 84)]


def test_copy_is_found_when_the_city_states_no_amount():
    contracts = city.parse("contracts", s.export(s.CONTRACT_COLS, [
        ["2026", "30", "Iná zmluva", "Servis", "IČO: 31449697 FCC Trnava, s.r.o.", "02.03.2026", "02.03.2026", ""]]))
    copies = crz.city_records(s.crz_zip(
        s.crz_record(100, "30/2026", s.CITY, s.FCC, total="5000"),
        s.crz_record(101, "FCC-77", s.CITY, s.FCC, total="5000"),
    ))
    assert [(c["id"], c["amount"]) for c in link.merge(contracts, copies)] == [("2026-30", Decimal("5000"))]


def test_developer_contribution_is_income():
    out = merge(s.crz_record(86, "903/2026", s.CITY, s.FCC, subject="Zmluva o spolupráci - kontribučná zmluva", total="162515"))
    assert out["crz-86"]["direction"] == "income"


def test_direction_follows_the_copy_published_by_the_city():
    contracts = [c | {"subject": "Zmluva"} for c in city.parse("contracts", s.CONTRACTS)]
    tt_it = ("44102771", "TT-IT, s.r.o.")
    theirs = s.crz_record(60, "TT-5", tt_it, s.CITY, total="900", signed="2025-02-01")
    ours = s.crz_record(61, "13/2025", s.CITY, tt_it, total="900", signed="2025-02-01")
    for records, expected in (((theirs, ours), "spending"), ((theirs,), "unclear")):
        out = {c["id"]: c for c in link.merge(contracts, crz.city_records(s.crz_zip(*records)))}
        assert len(out) == 4 and out["2025-13"]["direction"] == expected
    assert out["2025-13"]["crz_id"] == 60


def test_crz_fills_a_missing_amount():
    out = merge(s.crz_record(80, "11/2026", s.CITY, ("", "Neuvedené"), total="40", signed="2026-03-05"))
    assert (out["2026-11"]["amount"], out["2026-11"]["amount_source"]) == (Decimal("40"), "crz")


def test_direction():
    out = merge(
        s.crz_record(81, "900/2026", s.TTSK, s.CITY, subject="Predaj dreva"),
        s.crz_record(82, "901/2026", s.CITY, s.FCC, subject="Čistenie"),
    )
    assert out["2026-10"]["direction"] == "spending"  # work done for the city
    assert out["2026-12"]["direction"] == "income"  # grant from a ministry
    assert out["2026-11"]["direction"] == "income"  # the city is the landlord
    assert out["crz-81"]["direction"] == "income"
    assert out["crz-82"]["direction"] == "spending"


@pytest.mark.parametrize("subject", ["Zmluva o poskytnutí finančnej dotácie z rozpočtu mesta Trnava v roku 2011",
                                     "Dodatok č. 1 k Zmluve o poskytnutí fin.dotácie z rozpočtu mesta Trnavav roku 2022",
                                     "Zmluva o poskytnutí finančného grantu z rozpočtu mesta Trnava",
                                     "Dodatok č. 1 k zmluve o poskytnutí finančných prostriedkov z rozpočtu mesta Trnava"])
def test_money_from_the_city_budget_is_spending(subject):
    # The recipient publishes it, so CRZ lists the city as the supplier. TTSK also gives grants to the city.
    out = merge(s.crz_record(86, "903/2026", s.TTSK, s.CITY, subject=subject))
    assert out["crz-86"]["direction"] == "spending"


@pytest.mark.parametrize(("expected", "kind", "city_side", "partner", "subject"), [
    # Checked against the text of the contracts.
    ("spending", "Zmluva o spolupráci", "supplier", "Obec Špačince", "Zmluva o vzájomnej spolupráci a finančnej spoluúčasti"),
    ("spending", "Iná zmluva", "supplier", "Trnavský samosprávny kraj",
     'Zmluva o poskytnutí finančných prostriedkov na projekt "Rekonštrukcia športového areálu"'),
    ("spending", "Zmluva o budúcej zmluve", "supplier", "VUJE, a.s.", "Kúpa nehnuteľností, ktorých vlastníkom je spoločnosť VUJE"),
    ("income", link.GRANT, "supplier", "Nadácia EPH", "Zmluva o poskytnutí finančného príspevku č.2026/SPPD05"),
    ("income", link.GRANT, "supplier", "Slovenská akademická asociácia pre medzinárodnú spoluprácu", "Dohoda o grante programu Erasmus+"),
    ("income", "Zmluva podľa § 269 Obchodného zákonníka", "buyer", "Správa majetku mesta Trnava, p.o.", "miniTrnava - sponzoring"),
    ("income", "Iná zmluva", "buyer", "UNITED Real Estate, s. r. o.",
     "Zloženie finančnej zálohy ako účastníka obchodnej verejnej súťaže na predaj nehnuteľnosti vo výlučnom vlastníctve Mesta"),
    ("income", "", "supplier", "Univerzita sv. Cyrila a Metoda v Trnave", "Zmluva o uzatvorení budúcej zmluvy"),
    ("income", "Zmluva o budúcej zmluve", "supplier", "Univerzita sv. Cyrila a Metoda v Trnave",
     "Zmluva o uzatvorení budúcej kúpnej zmluvy po nadobudnutí účinnosti Zmluvy o poskytnutí finančného príspevku z POO"),
    ("income", "Zmluva o spolupráci", "supplier", "VUJE, a.s.", "Záväzok zabezpečiť užívanie 38 parkovacích miest"),
    ("unclear", "Kúpna zmluva", "buyer", "Terra Trnavia, s.r.o.", 'Predaj "SO 7.20 Sadové úpravy" v rámci stavby'),
    ("spending", "Kúpna zmluva", None, "Mária Vzorová", "KZ - predaj mestu Trnava spoluvlastníckych podielov na pozemku"),
    ("income", "Iná zmluva", "supplier", "Sezaland s.r.o.", "Zmluva o finančnej odplate za faktické užívanie nehnuteľností"),
    # Nobody pays for these, or the money is only borrowed.
    ("neither", "Banková zmluva", "buyer", "Všeobecná úverová banka, a.s.", "termínovaný úver č. 43/ZF/2025"),
    ("neither", "Zmluva o výpožičke", "supplier", "Stredisko sociálnej starostlivosti", "Zmluva o výpožičke"),
    ("neither", "", "buyer", "Správa majetku mesta Trnava, p.o.", "Zmluva o zverení majetku do správy - garáž"),
    ("neither", "Iná zmluva", "supplier", "SLOVES", "Kolektívna zmluva 2023"),
    # CRZ often names the wrong side here.
    ("unclear", "Iná zmluva", "supplier", "TT-IT, s.r.o.", "Zmluva o poskytnutí služby"),
    # The city is the landlord unless the land or the room is somebody else's.
    ("income", "Nájomná zmluva", None, "BR-TT s. r. o.", "NZ - letné ext.sedenie - Jeruzalemská 12"),
    ("income", "Nájomná zmluva", "buyer", "Pekáreň KPK s.r.o.", "Prenájom pozemku pod predajným stánkom"),
    ("income", "Nájomná zmluva", None, "Cremi Slovakia, s.r.o.", "NZ - letné ext.sedenie - Hviezdoslavova 4 - bývalá cyklotrasa"),
    ("income", "Nájomná zmluva", None, "Súkromná základná umelecká škola, Bučany", "Zmluva o nájme nebytových priestorov"),
    ("spending", "Kúpna zmluva", "buyer", "Peter Skúšobný",
     "KZ - Peter Skúšobný, MZ č. 1/2024 ku kúpe garáží na Ulici Kornela Mahra, ukončenie zmluvy o výpožičke"),
    ("spending", "Nájomná zmluva", None, "Slovenský pozemkový fond", "prenájom pozemkov v k. ú. Trnava"),
    ("spending", "Nájomná zmluva", None, "Eva Skúšobná", "Prenájom pozemku p. č. 1/3 pod miestnou komunikáciou"),
    ("unclear", "Nájomná zmluva", "buyer", "Trnavan, s.r.o.", "Nájomná zmluva- pozemok a spevnené plochy"),
    # Look like a sale, but are not one.
    ("spending", "Zmluva podľa § 269 Obchodného zákonníka", "buyer", "WOFIS, s.r.o.", "Preprava a montáž predajných stánkov"),
])
def test_direction_follows_the_subject(expected, kind, city_side, partner, subject):
    assert link.direction(kind, subject, [Party(None, partner, False)], city_side) == expected


@pytest.mark.parametrize("subject", ["KZ - MZ 1046/2026", "Dodatok k Nájomnej zmluve", "Zmluva o nájme priestorov"])
def test_direction_of_a_crz_only_sale_or_lease_is_unclear(subject):
    out = merge(s.crz_record(85, "902/2026", s.CITY, s.FCC, subject=subject, total="547900"))
    assert out["crz-85"]["direction"] == "unclear"


@pytest.fixture
def data(tmp_path):
    bodies = {"contracts": s.CONTRACTS, "orders": s.ORDERS, "invoices": s.INVOICES, "grants": s.GRANTS}
    crz.sync(tmp_path / "crz", date(2026, 3, 4), date(2026, 3, 4), lambda d: s.crz_zip(
        s.crz_record(90, "11/2026", s.CITY, ("", "Jana Vzorová"), signed="2026-03-05",
                     subject="Záhrada Vzorovej", file_title="VZOROVA_NAJOM"),
        s.crz_record(91, "607/2026", s.CITY, ("", "Neuvedené"), subject="Člen poroty P. Skúšobný",
                     file_title="SKÚŠOBNÝ_POROTCA", note="Ďalšie zmluvné strany: Peter Skúšobný"),
        s.crz_record(92, "608/2026", s.CITY, ("", "Neuvedené"), file_title="NEZNAMY_POROTCA"),
        s.crz_record(93, "609/2026", s.CITY, s.FCC, file_title="Rozpočet")))
    return tmp_path, bodies


def dump(path):
    con = duckdb.connect(str(path), read_only=True)
    try:
        tables = [t for (t,) in con.execute("SELECT table_name FROM information_schema.tables").fetchall()]
        return {t: con.execute(f'SELECT * FROM "{t}"').fetchall() for t in tables}
    finally:
        con.close()


def test_import_counts_and_no_private_name_in_any_table(data):
    root, bodies = data
    assert importer.run(root, fetch=bodies.__getitem__) == []
    tables = dump(store.current(root))
    kinds = [r[0] for r in tables["records"]]
    assert [kinds.count(k) for k in ("zmluva", "objednavka", "faktura")] == [7, 2, 4]
    text = repr(tables).lower()
    for secret in ("vzorov", "skúšobn", "skusobn", "8001011234", "tajná", "neznamy"):
        assert secret not in text
    assert "záhrad" not in text and "rozpočet" not in text  # subject of a hidden record, title of a document


def test_sole_trader_is_hidden_in_every_table(data):
    root, bodies = data
    partner = s.export(s.ORDER_COLS, [["20260009", "44102771", "Eva Obchodná", "1,00", "10.01.2026", "Kurz Eva Obchodná", "", "0"]])
    asked = s.export(s.GRANT_COLS, [["1", "2026", "", "Eva Obchodná", "Kurz Eva Obchodná", "Schválená", "", "1,00", "1,00", "", ""]])

    def registers(folder, icos):
        folder.mkdir()
        (folder / "companies.json").write_text('{"44102771": {"form": "101"}}', encoding="utf-8")

    importer.run(root, fetch=(bodies | {"orders": partner, "grants": asked}).__getitem__, sync_registers=registers)
    assert "Obchodná" not in repr(dump(store.current(root)))


def test_failed_download_keeps_last_good_data(data):
    root, bodies = data
    importer.run(root, fetch=bodies.__getitem__)

    def fetch(kind):
        if kind == "invoices":
            return s.INVOICES[:-300]
        if kind == "orders":
            raise OSError("down")
        return bodies[kind]

    assert importer.run(root, fetch=fetch) == ["orders", "invoices"]
    tables = dump(store.current(root))
    assert len(tables["records"]) == 13
    status = {r[0]: r for r in tables["imports"]}
    assert status["invoices"][-1] and not status["contracts"][-1]  # error text only where it failed


def test_first_import_without_any_data_publishes_nothing(tmp_path):
    def down(kind):
        raise OSError("down")

    with pytest.raises(SystemExit):
        importer.run(tmp_path, fetch=down)
    assert store.current(tmp_path) is None


def test_supplier_uses_newest_name(data):
    root, bodies = data
    importer.run(root, fetch=bodies.__getitem__)
    names = {r[0]: r[1] for r in dump(store.current(root))["suppliers"]}
    assert names["44102771"] == "TT-IT, s.r.o." and "00313114" not in names


def test_private_name_is_hidden_in_other_records_too(data):
    root, bodies = data
    orders = s.export(s.ORDER_COLS, [
        ["20260009", "44102771", "TT-IT, s.r.o.", "1,00", "10.01.2026", "Oprava - Vzorová Jana, jubileum", "", "0"],
        ["20260010", "44102771", "TT-IT, s.r.o.", "1,00", "10.01.2026", "Vzorová škola a Jana Nová", "", "0"],
    ])
    importer.run(root, fetch=(bodies | {"orders": orders}).__getitem__)
    subjects = {r[1]: r for r in dump(store.current(root))["records"]}
    assert "Oprava - [skryté], jubileum" in subjects["20260009"]
    assert "Jana" not in repr(subjects["20260010"])
