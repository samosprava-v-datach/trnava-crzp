"""Synthetic source files in the exact format of the official exports."""

import io
import zipfile
from xml.sax.saxutils import escape, quoteattr

CONTRACT_COLS = ["Rok", "Číslo zmluvy", "Typ", "Predmet", "Zmluvné strany",
                 "Dátum podpisu", "Dátum zverejnenia", "Cena celkom"]
ORDER_COLS = ["Číslo objednávky", "IČO", "Dodávateľ", "Objednávka spolu",
              "Dátum vystavenia", "Popis objednávky", "Centrálny rok zmluvy", "Organizácia"]
INVOICE_COLS = ["Interné č. fa ", "IČO", "Dodávateľ", "Dátum evidencie", "Celková cena",
                "Predmet faktúry", "Adresa dodávateľa", "Číslo objednávky", "Organizácia"]

GRANT_COLS = ["Číslo", "Rok", "Oblasť", "Žiadateľ", "Akcia", "Stav", "Celkové", "Požadované", "Schválené",
              "Termín konania od", "Termín konania do"]


def export(cols, rows):
    head = "".join(f'<column name={quoteattr(c)} col_id="col_{i}" />' for i, c in enumerate(cols))
    body = "".join(
        "<row " + " ".join(f"col_{i}={quoteattr(v, {chr(13): '&#13;'})}" for i, v in enumerate(r)) + " />"
        for r in rows
    )
    xml = f'<?xml version="1.0" encoding="utf-8"?><ds><rs name="RS_Data"><def>{head}</def><data>{body}</data></rs></ds>'
    return b"\xef\xbb\xbf" + xml.encode()


CONTRACTS = export(CONTRACT_COLS, [
    ["2026", "10", "Zmluva o dielo", "Oprava chodníka na Hlavnej", "IČO: 31449697 FCC Trnava, s.r.o.",
     "02.03.2026", "03.03.2026", "12 000,00"],
    ["2026", "11", "Nájomná zmluva", "Nájom záhrady - Jana Vzorová", "Jana Vzorová",
     "05.03.2026", "06.03.2026", ""],
    ["2026", "12", "Zmluva o poskytnutí grantu/príspevku", "NFP obnova parku",
     "IČO: 50349287 Ministerstvo investícií SR", "07.03.2026", "08.03.2026", "500 000,00"],
    ["2025", "13", "Iná zmluva", "Servis =HYPERLINK 100% \"súťaž\"", "IČO: 44102771 TT-IT, s.r.o.",
     "01.02.2025", "02.02.2025", "900,00"],
])
ORDERS = export(ORDER_COLS, [
    ["20260001", "44102771   ", "TT-IT, s.r.o.", "  1 000,00", "10.01.2026", "Údržba siete", "", "0"],
    ["20260002", "31449697   ", "FCC Trnava, s.r.o.", "    200,00", "11.01.2026", "Odvoz odpadu", "", "0"],
])
INVOICES = export(INVOICE_COLS, [
    ["1", "44102771   ", "TT-IT, s.r.o.", "15.01.2026", "  1 000,00", "Údržba siete január", "Trhová 2, Trnava", "20260001", "0"],
    ["2", "31449697   ", "FCC Trnava, s.r.o.", "20.02.2026", "  -50,00", "=Dobropis odpad", "Priemyselná 5, Trnava", "", "0"],
    ["3", "8001011234", "Peter Skúšobný", "21.02.2026", "    80,00", "Prednáška P. Skúšobný", "Tajná 1, Trnava", "", "0"],
    ["1", "44102771   ", "TT-IT, s. r. o.", "15.01.2025", "    300,00", "Kabeláž", "Trhová 2, Trnava", "20260002", "0"],
])

# Neither the sole trader nor the person may be named. 10 € of the refused application must not be added.
GRANTS = export(GRANT_COLS, [
    ["1", "2027", "športové aktivity", "Šachový klub Trnava", "Turnaj 2027", "Doručená", "900,00", "  700,00", "", "01.01.2027", "31.12.2027"],
    ["1", "2026", "športové aktivity", "Šachový klub Trnava", "Turnaj <b>2026</b>", "Schválená", "2 000,00", "  1 000,00", "   400,00", "01.01.2026", "31.12.2026"],
    ["2", "2026", "", "TT-IT s.r.o.", "Kurz pre deti", "Schválená", "2 000,00", "   0,00", "   600,00", "01.01.2026", "31.12.2026"],
    ["1", "2026", "aktivity mládeže", "Mgr. Jana Vzorová", "Tábor s Janou Vzorovou", "Zamietnutá", "500,00", "   300,00", "   10,00", "01.01.2026", "31.12.2026"],
    ["3", "2025", "športové aktivity", "Burizon", "Beh", "Schválená", "500,00", "   200,00", "   100,00", "01.01.2025", "31.12.2025"],
])


def crz_record(id, number, buyer, supplier, subject="Zmluva", total="0", signed="2026-03-02",
               status="2", kind="1", file="1.pdf", file_title="Zmluva", note=""):
    """buyer and supplier are (ico, name)."""
    return (
        f"<zmluva><nazov>{escape(number)}</nazov><ID>{id}</ID><zs1>{escape(buyer[1])}</zs1>"
        f"<zs2>{escape(supplier[1])}</zs2><predmet>{escape(subject)}</predmet>"
        f"<poznamka>{escape(note)}</poznamka><suma_zmluva>{total}</suma_zmluva><suma_spolu>{total}</suma_spolu>"
        f"<datum_zverejnene>2026-03-04 10:00:00</datum_zverejnene><ico>{supplier[0]}</ico><stav>{status}</stav>"
        f"<ico1>{buyer[0]}</ico1><typ>{kind}</typ><datum>{signed}</datum><prilohy><priloha><ID>{id}9</ID>"
        f"<nazov>{escape(file_title)}</nazov><dokument>{file}</dokument><dokument1 /></priloha></prilohy></zmluva>"
    )


def crz_zip(*records):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("2026-03-04.xml", '<?xml version="1.0" encoding="utf-8"?><zmluvy>' + "\x02".join(records) + "</zmluvy>")
    return out.getvalue()


CITY = ("00313114", "Mesto Trnava")
MSMT = ("00598135", "Mestské služby mesta Trnava")
TTSK = ("37836901", "Trnavský samosprávny kraj")
FCC = ("31449697", "FCC Trnava, s.r.o.")
