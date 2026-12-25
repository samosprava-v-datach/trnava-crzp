from datetime import date
from decimal import Decimal

import httpx
import pytest
import samples as s

from trnava import city, crz, grants
from trnava.normalise import Party


def test_contract_row():
    row = city.parse("contracts", s.CONTRACTS)[0]
    assert (row["year"], row["number"], row["amount"]) == (2026, "10", Decimal("12000.00"))
    assert row["signed"] == date(2026, 3, 2) and row["parties"][0].ico == "31449697"


def test_missing_and_negative_amounts():
    assert city.parse("contracts", s.CONTRACTS)[1]["amount"] is None
    assert city.parse("invoices", s.INVOICES)[1]["amount"] == Decimal("-50.00")


def test_invoice_is_identified_by_year_and_number():
    rows = city.parse("invoices", s.INVOICES)
    assert [r["id"] for r in rows] == ["2026-1", "2026-2", "2026-3", "2025-1"]


def test_unknown_grant_status_is_rejected():
    with pytest.raises(city.Rejected):
        city.check("grants", s.GRANTS.replace("Doručená".encode(), "Nová".encode()), previous=None)


@pytest.mark.parametrize("form, private", [("701", False), ("101", True), (None, True)])
def test_grant_applicant_needs_proof_that_it_is_an_organisation(form, private):
    rows = [{"applicant": "Dana Skúšobná"}]
    row, = grants.resolve(rows, [Party("44102771", "Dana Skúšobná", False)], {"44102771": {"form": form}})
    assert (row["is_private"], row["ico"]) == (private, None if private else "44102771")


def test_supplier_page_gets_the_ten_newest_grants():
    rows = [{"year": year, "status": status, "approved": Decimal(5) if status == grants.APPROVED else None}
            for year in range(2018, 2024) for status in (grants.APPROVED, grants.REJECTED)]
    found = grants.summary(rows)
    assert (found["n"], found["approved"], found["total"]) == (12, 6, Decimal(30))
    assert [r["year"] for r in found["latest"]] == [y for y in range(2023, 2018, -1) for _ in range(2)]
    assert grants.summary([]) is None


def test_grant_applicant_with_a_name_of_two_companies_is_not_linked():
    partners = [Party("44102771", "Klub Trnava", False), Party("31449697", "Klub Trnava", False)]
    row, = grants.resolve([{"applicant": "Klub Trnava"}], partners, {})
    assert (row["is_private"], row["ico"]) == (False, None)


@pytest.mark.parametrize(
    "body",
    [s.CONTRACTS[:-200], b"<!DOCTYPE html><html><title>Chybova stranka</title></html>", s.ORDERS, b"",
     s.CONTRACTS.replace(b'col_0="2025"', b'col_0=""')],
    ids=["truncated", "error page", "other export", "empty", "unreadable row"],
)
def test_bad_export_is_rejected(body):
    with pytest.raises(city.Rejected):
        city.check("contracts", body, previous=None)


def test_export_that_shrinks_by_more_than_5_percent_is_rejected():
    assert city.check("contracts", s.CONTRACTS, previous=4) == 4
    with pytest.raises(city.Rejected):
        city.check("contracts", s.CONTRACTS, previous=5)


def test_crz_scope_is_decided_by_city_ico():
    body = s.crz_zip(
        s.crz_record(1, "1/2026", s.MSMT, s.FCC),
        s.crz_record(2, "2/2026", s.TTSK, s.FCC),
        s.crz_record(3, "3/2026", s.CITY, s.MSMT),
        s.crz_record(4, "4/2026", s.TTSK, s.CITY),
        # the city's number in a free-text field does not make it a party
        s.crz_record(5, "5/2026", s.MSMT, s.FCC, subject="pozemok mesta 00313114"),
    )
    assert [(r["id"], r["city_side"]) for r in crz.city_records(body)] == [(3, "buyer"), (4, "supplier")]


def test_crz_zero_amount_means_not_stated():
    body = s.crz_zip(s.crz_record(1, "1/2026", s.CITY, s.FCC), s.crz_record(2, "2/2026", s.CITY, s.FCC, total="5.50"))
    assert [r["amount"] for r in crz.city_records(body)] == [None, "5.50"]


def test_crz_is_complete_since_the_last_real_gap(tmp_path):
    def store(*days):
        for day in days:
            (tmp_path / f"{day}.json").write_text("[]")

    assert crz.complete_since(tmp_path) is None
    store("2026-03-01")
    assert crz.complete_since(tmp_path) == date(2026, 3, 1)
    store(*(f"2026-03-{n:02}" for n in range(2, 21)))
    (tmp_path / "2026-03-18.json").unlink()  # may still appear, so it is not a gap
    store("2026-02-20")  # nothing is stored between this day and 1 March
    assert crz.complete_since(tmp_path) == date(2026, 3, 1)


def test_crz_sync_resumes_and_newest_version_wins(tmp_path):
    days = {
        date(2026, 3, 1): s.crz_zip(s.crz_record(1, "1/2026", s.CITY, s.FCC, subject="stará")),
        date(2026, 3, 2): s.crz_zip(),
        date(2026, 3, 3): s.crz_zip(s.crz_record(1, "1/2026", s.CITY, s.FCC, subject="nová")),
    }
    calls = []

    def fetch(day):
        calls.append(day)
        return days[day]

    crz.sync(tmp_path, date(2026, 3, 1), date(2026, 3, 3), fetch)
    crz.sync(tmp_path, date(2026, 3, 1), date(2026, 3, 3), fetch)
    assert len(calls) == 3
    assert [r["subject"] for r in crz.load(tmp_path)] == ["nová"]


def test_crz_day_that_fails_is_retried_next_time(tmp_path):
    def broken(day):
        raise OSError("down")

    assert crz.sync(tmp_path, date(2026, 3, 1), date(2026, 3, 1), broken) == [date(2026, 3, 1)]
    assert crz.sync(tmp_path, date(2026, 3, 1), date(2026, 3, 1), lambda d: s.crz_zip()) == []


@pytest.mark.parametrize("known_file_status, blocked", [(200, False), (403, True)])
def test_crz_403_means_missing_file_unless_known_files_fail_too(monkeypatch, known_file_status, blocked):
    monkeypatch.setattr(crz.time, "sleep", lambda s: None)
    monkeypatch.setattr(crz.httpx, "get", lambda url, **k: httpx.Response(403, request=httpx.Request("GET", url)))
    monkeypatch.setattr(crz.httpx, "head", lambda url, **k: httpx.Response(known_file_status))
    if blocked:
        with pytest.raises(httpx.HTTPStatusError):
            crz.download(date(2026, 11, 30))
    else:
        assert crz.download(date(2026, 11, 30)) == b""


@pytest.mark.parametrize(
    "note, expected",
    [
        ("Ďalšie zmluvné strany: Jana Vzorová", [["", "Jana Vzorová"]]),
        ("Ďalšie zmluvné strany: Mesto Trnava, IČO: 00313114", []),
        ("Ďalšie zmluvné strany: TT-IT, s.r.o., IČO: 44102771", [["44102771", "TT-IT, s.r.o."]]),
        ("Ďalšie zmluvné strany: TT-IT, s.r.o., IČO: 44102771, Ing. Jana Vzorová, PhD., Peter Skúšobný",
         [["44102771", "TT-IT, s.r.o."], ["", "Ing. Jana Vzorová, PhD."], ["", "Peter Skúšobný"]]),
        ("Ďalšie zmluvné strany: Základná škola, Vančurova 38, Trnava, IČO: 31875394, VODNÝ PODNIK, štátny podnik, IČO: 36022047",
         [["31875394", "Základná škola"], ["36022047", "VODNÝ PODNIK, štátny podnik"]]),
        # a person after a company must never become part of the company's name
        ("Ďalšie zmluvné strany: TT-IT, s.r.o., IČO: 44102771, Jana Vzorová.",
         [["44102771", "TT-IT, s.r.o."], ["", "Jana Vzorová."]]),
        ("Ďalšie zmluvné strany: TT-IT, s.r.o., IČO: 44102771, Mgr. Jana Vzorová PhD.",
         [["44102771", "TT-IT, s.r.o."], ["", "Mgr. Jana Vzorová PhD."]]),
        ("Ďalšie zmluvné strany: TT-IT, s.r.o., IČO: 44102771, Vzorová, manž. Peter Skúšobný, Jana Vzorová nar. 1.1.1980",
         [["44102771", "TT-IT, s.r.o."], ["", "Vzorová"], ["", "manž. Peter Skúšobný"], ["", "Jana Vzorová nar. 1.1.1980"]]),
        ("Ďalšie zmluvné strany: TT-IT, s.r.o., IČO: 44102771, Štefan Čučo, jana vzorová",
         [["44102771", "TT-IT, s.r.o."], ["", "Štefan Čučo"], ["", "jana vzorová"]]),
        ("Zverejnené oneskorene", []),
        ("", []),
    ],
)
def test_crz_parties_named_only_in_the_note(note, expected):
    record, = crz.city_records(s.crz_zip(s.crz_record(1, "1/2026", s.CITY, ("", "Neuvedené"), note=note)))
    assert crz.parties(record) == expected
