import csv
import io
import json
import re
import subprocess
from datetime import date
from html import unescape
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
import samples as s

from trnava import crz, importer, site

BODIES = {"contracts": s.CONTRACTS, "orders": s.ORDERS, "invoices": s.INVOICES, "grants": s.GRANTS}


def write_registers(folder, icos):
    folder.mkdir()
    company = {"form": "112", "checked": "2026-12-23"}
    (folder / "companies.json").write_text(json.dumps({"44102771": company, "31449697": company}), encoding="utf-8")


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    root = tmp_path_factory.mktemp("data")
    crz.sync(root / "crz", date(2026, 3, 4), date(2026, 3, 4), lambda d: s.crz_zip(
        s.crz_record(70, "10/2026", s.CITY, s.FCC, total="13000", file="a.pdf", file_title="Zmluva o dielo"),
        s.crz_record(71, "950/2026", s.CITY, s.FCC, subject="Zimná údržba", total="77", status="3"),
        s.crz_record(72, "951/2026", s.CITY, ("", "Neuvedené"), subject="Porota <b>P. Skúšobný</b>",
                     file_title="SKÚŠOBNÝ", note="Ďalšie zmluvné strany: Peter Skúšobný", total="1"),
    ))
    importer.run(root, fetch=BODIES.__getitem__, sync_registers=write_registers)
    out = tmp_path_factory.mktemp("web") / "repo"
    site.build(root, out, base="/repo/")
    return out


def browser(pages, *calls):
    result = subprocess.run(
        ["node", str(Path(__file__).with_name("browser.mjs")), str(pages)],
        input=json.dumps(calls), capture_output=True, encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def ids(pages, query):
    """Records with a person have a random address, so they are all called "s"."""
    return [re.sub(r"/s-.*", "/s", id) for id in browser(pages, ["search", query])[0]["ids"]]


def html(pages, path):
    return (pages / path / "index.html").read_text(encoding="utf-8")


# Search in the browser

@pytest.mark.parametrize(
    "query, expected",
    [
        ("q=udrzba+siete", {"objednavka/20260001", "faktura/2026-1"}),
        ("q=44102771&typ=zmluva", {"zmluva/2025-13"}),
        ("q=10/2026", {"zmluva/2026-10"}),
        ("typ=faktura&rok=2025", {"faktura/2025-1"}),
        ("typ=objednavka&od=2026-01-11", {"objednavka/20260002"}),
        ("typ=objednavka&do=2026-01-10", {"objednavka/20260001"}),
        ("typ=faktura&suma_od=300&suma_do=1+000,00", {"faktura/2026-1", "faktura/2025-1"}),
        ("bez_sumy=1", {"zmluva/s"}),
        ("druh=Iná+zmluva", {"zmluva/2025-13"}),
        ("ico=31449697&typ=faktura", {"faktura/2026-2"}),
        ("q=100%25", {"zmluva/2025-13"}),
        ("q=%22sutaz%22", {"zmluva/2025-13"}),
        ("q=_", set()),
        ("q=.*", set()),
        ("q='", set()),
    ],
)
def test_search(pages, query, expected):
    assert set(ids(pages, query)) == expected


def test_direction_filter(pages):
    income, spending, neither, unclear = (
        set(ids(pages, f"smer={value}")) for value in ("income", "spending", "neither", "unclear"))
    assert "zmluva/2026-12" in income and all(i.startswith("zmluva/") for i in income)
    assert "zmluva/2026-10" in spending
    # The city pays its orders and invoices.
    assert set(ids(pages, "typ=objednavka")) | set(ids(pages, "typ=faktura")) <= spending
    assert sum(len(ids(pages, f"smer={value}")) for value in ("income", "spending", "neither", "unclear")) == len(ids(pages, ""))
    assert set(ids(pages, "smer=income&rok=2026")) <= income
    assert ids(pages, "smer=toString") == ids(pages, "smer=x") == ids(pages, "")
    text = browser(pages, ["search", "smer=income&typ=zmluva"])[0]["html"]
    assert "Zrušiť filter Príjem mesta" in text and 'href="?typ=zmluva"' in text


def test_empty_and_broken_filters_are_ignored(pages):
    everything = ids(pages, "")
    assert len(everything) == 12
    assert ids(pages, "q=&typ=&rok=&od=&do=&suma_od=&suma_do=&ico=&druh=&zoradit=&strana=") == everything
    assert ids(pages, "rok=abc&od=2026-99-99&suma_od=x&typ=x&zoradit=x&strana=-4") == everything
    assert ids(pages, "rok=1990") == []


def test_sort(pages):
    assert ids(pages, "typ=faktura")[0] == "faktura/s"
    assert ids(pages, "typ=faktura&zoradit=suma")[0] == "faktura/2026-1"
    assert ids(pages, "typ=faktura&zoradit=suma_rastuco")[0] == "faktura/2026-2"
    assert ids(pages, "typ=zmluva&zoradit=suma_rastuco")[-1] == "zmluva/s"  # missing amount comes last


def test_cancelled_contracts_are_listed_but_not_added_to_totals(pages):
    found, = browser(pages, ["search", "typ=zmluva&ico=31449697"])
    assert "zmluva/crz-71" in found["ids"]
    for text in (found["html"], html(pages, "dodavatel/31449697")):
        assert "12 000,00 €" in text and "12 077,00 €" not in text and "bez zrušených" in text


def test_dot_as_thousands_separator_in_the_amount_filter(pages):
    assert ids(pages, "suma_od=10.000&typ=zmluva") == ids(pages, "suma_od=10000&typ=zmluva") != ids(pages, "suma_od=10&typ=zmluva")


def test_invoice_links_to_an_order_without_a_date(tmp_path):
    orders = s.ORDERS.replace(b'"10.01.2026"', b'""')
    importer.run(tmp_path / "data", fetch=(BODIES | {"orders": orders}).__getitem__)
    site.build(tmp_path / "data", tmp_path / "site")
    assert "typ=objednavka&amp;id=20260001&amp;rok=0" in record(tmp_path / "site", "typ=faktura&id=2026-1&rok=2026")


def columns(pages, query):
    text = browser(pages, ["search", query])[0]["html"]
    return re.findall(r"<th[^>]*>([^<]*)</th>", text)


def test_list_columns_follow_the_record_type(pages):
    common = ["Číslo", "Predmet", "Zmluvná strana", "Suma", "Dátum"]
    assert columns(pages, "") == [*common, "Typ", "Druh zmluvy", "IČO"]
    assert columns(pages, "typ=zmluva") == [*common, "Druh zmluvy", "IČO"]
    assert columns(pages, "typ=faktura") == [*common, "IČO"]


def test_list_row_shows_the_status_and_the_range(pages):
    valid, cancelled, everything = browser(pages, ["search", "q=10/2026"], ["search", "q=950/2026"], ["search", ""])
    assert "Zrušená" in cancelled["html"] and "Zrušená" not in valid["html"]
    assert "Strana 1 z 1 (1 – 12)" in everything["html"]


def test_missing_amount_is_not_shown_as_zero(pages):
    text = browser(pages, ["search", "bez_sumy=1"])[0]["html"]
    assert "neuvedená" in text and "0,00" not in text


def test_source_text_and_query_are_escaped(pages):
    first, second = browser(pages, ["grants", "q=turnaj"], ["search", "q=<script>alert(1)</script>"])
    assert "&lt;b&gt;2026" in first and "<b>" not in first
    assert "<script" not in second["html"]


def test_csv_has_the_same_rows_and_is_safe_in_a_spreadsheet(pages):
    text, = browser(pages, ["csv", "typ=faktura"])
    assert text.startswith("\ufeff")
    rows = list(csv.DictReader(io.StringIO(text[1:]), delimiter=";"))
    assert len(rows) == 4
    credit = next(r for r in rows if r["cislo"] == "2")
    assert credit["suma"] == "-50,00" and credit["predmet"] == "'=Dobropis odpad"
    assert credit["odkaz"] == "https://example.github.io/repo/zaznam/?typ=faktura&id=2026-2&rok=2026"


# Record page in the browser

def record(pages, query):
    return browser(pages, ["record", query])[0]


def test_order_and_invoice_link_both_ways(pages):
    assert "typ=objednavka&amp;id=20260001&amp;rok=2026" in record(pages, "typ=faktura&id=2026-1&rok=2026")
    assert "typ=faktura&amp;id=2026-1&amp;rok=2026" in record(pages, "typ=objednavka&id=20260001&rok=2026")


def test_invoice_with_an_order_of_another_supplier_is_not_linked(pages):
    assert "20260002" not in record(pages, "typ=faktura&id=2025-1&rok=2025")
    assert "2025-1" not in record(pages, "typ=objednavka&id=20260002&rok=2026")


def test_contract_page_shows_source_and_amount_difference_but_no_document(pages):
    text = record(pages, "typ=zmluva&id=2026-10&rok=2026")
    assert "/data/att/" not in text and "https://www.crz.gov.sk/zmluva/70/" in text
    assert "12 000,00 €" in text and "13 000,00 €" in text and "../dodavatel/31449697/" in text
    assert "Zrušená" in record(pages, "typ=zmluva&id=crz-71&rok=2026")


def test_record_link_works_without_the_year_and_unknown_records_say_so(pages):
    assert "Kabeláž" in record(pages, "typ=faktura&id=2025-1")
    for query in ("typ=zmluva&id=x", "typ=faktura&id=2026-99&rok=2026", "typ=x&id='&rok=1", ""):
        assert "nenašli" in record(pages, query)


# Pages built in advance

def test_supplier_page_keeps_totals_apart(pages):
    text = html(pages, "dodavatel/44102771")
    assert "TT-IT, s.r.o." in text and "Trhová" not in text
    assert "1 300,00 €" in text  # invoices
    assert "1 000,00 €" in text  # orders
    assert "2 300,00 €" not in text and "3 200,00 €" not in text
    assert not (pages / "dodavatel" / "00313114").exists()


def test_dashboard_separates_totals_and_reports_excluded_contracts(pages):
    text = html(pages, "rok/2026")
    assert "1 030,00 €" in text  # invoices: 1000 - 50 + 80
    assert "1 200,00 €" in text  # orders
    assert "12 001,00 €" in text  # spending contracts, without the cancelled one
    assert re.search(r"3 zmluvy z 5", text)  # one income, one unclear, one cancelled
    assert "13 031,00 €" not in text and "13 201,00 €" not in text
    assert "1 330,00 €" in html(pages, "rok/vsetky")


def test_methodology_shows_sources(pages):
    text = html(pages, "metodika")
    assert "creativecommons.org" in text and str(date.today().year) in text
    assert "Úplné od 4. 3. 2026" in text and "Staršie dni ešte dopĺňame" in text


# Topics, comparison and the supplier directory

def test_search_by_topic(pages):
    assert ids(pages, "tema=digital") == ["faktura/2026-1", "faktura/2025-1"]
    assert ids(pages, "tema=neznama") == ids(pages, "")


def test_record_page_says_the_topic_is_an_estimate(pages):
    text = record(pages, "typ=faktura&id=2026-1&rok=2026")
    assert "Počítače a digitálne služby" in text and "automatický odhad" in text


def test_each_filter_can_be_removed_on_its_own(pages):
    found, = browser(pages, ["search", "q=siete&rok=2026&strana=2"])
    assert 'href="?rok=2026"' in found["html"] and 'href="?q=siete"' in found["html"]
    nothing, = browser(pages, ["search", "q=neexistuje&rok=2026"])
    assert nothing["ids"] == [] and 'href="?rok=2026"' in nothing["html"]


def test_timeline_narrows_the_search_and_keeps_the_other_filters(pages):
    years, months = browser(pages, ["search", "typ=faktura"], ["search", "typ=faktura&rok=2026"])
    assert 'href="?typ=faktura&amp;rok=2025"' in years["html"] and "300,00 €" in years["html"]
    assert "od=2026-02-01&amp;do=2026-02-28" in months["html"]


def test_timeline_counts_records_when_types_are_mixed(pages):
    text = browser(pages, ["search", ""])[0]["html"]
    assert "Počet záznamov podľa rokov" in text


def test_search_offers_the_page_of_a_matching_supplier(pages):
    assert '<p class="hits">Dodávatelia: <a href="../dodavatel/44102771/">' in browser(pages, ["search", "q=tt-it"])[0]["html"]
    assert 'class="hits"' not in browser(pages, ["search", "q=udrzba"])[0]["html"]


def test_order_page_shows_how_much_was_invoiced(pages):
    text = record(pages, "typ=objednavka&id=20260001&rok=2026")
    assert "Spolu 1 000,00 €" in text and "bez DPH" in text


def test_directory_finds_suppliers(pages):
    everything, by_name, by_topic, nothing = browser(
        pages, ["suppliers", ""], ["suppliers", "q=FCC"], ["suppliers", "tema=digital"], ["suppliers", "q=<b>"])
    assert "../dodavatel/44102771/" in everything and "../dodavatel/31449697/" in everything
    assert "../dodavatel/31449697/" in by_name and "44102771" not in by_name
    assert "../dodavatel/44102771/" in by_topic and "31449697" not in by_topic
    assert "Žiadny dodávateľ" in nothing
    assert "../dodavatel/44102771/" in html(pages, "dodavatelia")  # works without JavaScript


def test_dashboard_compares_the_running_year_with_the_same_part_of_the_last_one(pages):
    # 1 030 € until 21 February 2026, 300 € until then in 2025
    text = html(pages, "rok/2026")
    assert "730\u00a0€ viac ako v rovnakom čase roku 2025" in text
    assert "?tema=digital&amp;rok=2026" in text


# Grants

def test_grants_page_counts_only_decided_applications(pages):
    text = html(pages, "dotacie")
    assert "Na rok 2026 mesto schválilo 2 žiadosti z 3 posúdených" in text
    assert "Na rok 2027 prišlo 1 žiadosť o 700\u00a0€" in text
    assert "2 z 3" in text and "1 z 1" in text
    assert "../dodavatel/44102771/" in text and "Kurz pre deti" in text  # works without JavaScript


def test_grant_filters(pages):
    everything, year, area, status, ico, nothing = browser(
        pages, *(["grants", q] for q in ("", "rok=2026", "oblast=športové+aktivity&rok=2025", "stav=1", "q=44102771", "q=<b>x")))
    assert "5 žiadostí" in everything and "1 100,00 €" in everything  # without the refused 10 €
    assert "3 žiadosti" in year and "1 000,00 €" in year
    assert "100,00 €" in area and "Beh" not in area and "Kurz" not in area  # nothing proves that Burizon is an organisation
    assert "zamietnutá" in status and "Turnaj" not in status
    assert "Kurz pre deti" in ico and "žiadali neuvedená" in ico and "Beh" not in ico
    assert "Žiadna žiadosť" in nothing


def test_grant_applicants_who_may_be_persons_are_hidden(pages):
    text, = browser(pages, ["grants", ""])
    assert "Šachový klub Trnava" in text and "Burizon" not in text
    assert text.count("Fyzická osoba alebo neoverený subjekt") == 2
    assert "&lt;b&gt;2026" in text


def test_supplier_page_shows_grants_apart(pages):
    text = html(pages, "dodavatel/44102771")
    assert "600,00 €</strong>, schválené 1 z 1 žiadosti" in text and "Kurz pre deti" in text
    assert "dotacie/?q=44102771" not in text  # everything is already listed
    assert "Dotácie od mesta" not in html(pages, "dodavatel/31449697")


# The published folder

def test_no_private_name_in_any_published_file(pages):
    files = [p for p in pages.rglob("*") if p.is_file() and p.suffix != ".woff2"]
    assert len(files) > 10
    for path in files:
        text = path.read_text(encoding="utf-8").lower()
        assert not re.search(r"vzorov|sk[uú]šobn|8001011234|tajná|\\u0", text), path


def test_every_page_says_where_to_report_a_mistake(pages):
    link = 'href="mailto:samosprava.data.opravy@gmail.com"'
    assert [p for p in pages.rglob("*.html") if link not in p.read_text(encoding="utf-8")] == []


def test_only_expected_files_are_published(pages):
    assert {p.name for p in pages.iterdir()} == {
        "index.html", "404.html", ".nojekyll", "static", "data", "hladat", "zaznam", "metodika", "rok", "dodavatel", "dodavatelia", "dotacie"}
    assert {p.suffix for p in pages.rglob("*") if p.is_file()} == {"", ".html", ".css", ".js", ".json", ".woff2", ".txt", ".svg"}


def test_every_internal_link_is_relative_and_exists(pages):
    checked = 0
    for page in pages.rglob("*.html"):
        for link in re.findall(r'(?:href|src|action)="([^"]*)"', page.read_text(encoding="utf-8")):
            url = urlsplit(unescape(link))
            if url.scheme or url.netloc or not url.path:
                continue
            path = unquote(url.path)
            if page.name == "404.html":  # served at any depth, so it needs the full path
                assert path.startswith("/repo/"), link
                target = pages / path.removeprefix("/repo/")
            else:
                assert not path.startswith("/"), (page, link)
                target = page.parent / path
            target = target / "index.html" if path.endswith("/") else target
            assert target.is_file(), (page, link)
            if url.fragment:
                assert f'id="{url.fragment}"' in target.read_text(encoding="utf-8"), (page, link)
            checked += 1
    assert checked > 50


def test_site_over_the_github_limit_is_refused(tmp_path, monkeypatch):
    importer.run(tmp_path / "data", fetch=BODIES.__getitem__)
    out = tmp_path / "site"
    site.build(tmp_path / "data", out)
    before = (out / "index.html").read_bytes()
    monkeypatch.setattr(site, "MAX_SITE_BYTES", 1000)
    with pytest.raises(SystemExit):
        site.build(tmp_path / "data", out)
    assert (out / "index.html").read_bytes() == before


def test_build_never_replaces_a_folder_it_did_not_make(tmp_path):
    importer.run(tmp_path / "data", fetch=BODIES.__getitem__)
    out = tmp_path / "documents"
    out.mkdir()
    (out / "thesis.txt").write_text("keep")
    with pytest.raises(SystemExit):
        site.build(tmp_path / "data", out)
    assert (out / "thesis.txt").read_text() == "keep"


def test_build_without_data_stops(tmp_path):
    with pytest.raises(SystemExit):
        site.build(tmp_path, tmp_path / "site")
