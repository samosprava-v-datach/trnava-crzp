// Search, CSV export, record pages, the supplier directory and grants. The data comes from
// data/<year>.json, data/dodavatelia.json and data/dotacie.json, written by site.py. Functions above `start` do not touch the page.

const PAGE_SIZE = 100;
const CITY = "00313114";
const FIRST_YEAR = 2011; // older records are single entries or mistakes in the source
const MONTHS = ["jan", "feb", "mar", "apr", "máj", "jún", "júl", "aug", "sep", "okt", "nov", "dec"];
const ORDERS = {
  datum: ["date", -1],
  datum_rastuco: ["date", 1],
  suma: ["cents", -1],
  suma_rastuco: ["cents", 1],
};

// Text

export const fold = (text) =>
  text.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().split(/\s+/).filter(Boolean).join(" ");

const escape = (text) =>
  String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const number = (n) => String(n).replace(/\B(?=(\d{3})+$)/g, " ");

const decimal = (cents) => {
  const digits = String(Math.abs(cents)).padStart(3, "0");
  return [cents < 0 ? "-" : "", digits.slice(0, -2), digits.slice(-2)];
};

const money = (cents) => {
  if (cents === null) return "neuvedená";
  const [sign, euros, rest] = decimal(cents);
  return `${sign}${number(euros)},${rest} €`;
};

// The same rounding as short_money in format.py.
const shortMoney = (cents) => {
  const euros = Math.abs(cents) / 100;
  const sign = cents < 0 ? "-" : "";
  if (euros >= 999_500) return `${sign}${(euros / 1e6).toFixed(1).replace(".", ",")} mil. €`;
  return euros >= 1000 ? `${sign}${Math.round(euros / 1000)} tis. €` : `${sign}${Math.round(euros)} €`;
};

const day = (iso) => (iso ? iso.split("-").map(Number).reverse().join(". ") : "neuvedený");

const plural = (n, one, few, many) => `${number(n)} ${n === 1 ? one : n >= 2 && n <= 4 ? few : many}`;

// Data

// Cancelled contracts are listed but not added up.
const total = (rows) => rows.reduce((sum, row) => sum + (row.details.cancelled ? 0 : row.cents ?? 0), 0);

/** Read the files of one year, or of all years when `year` is null. */
export async function load(config, read, year = null, progress = () => {}) {
  const years = year === null ? config.years : config.years.filter((y) => y === year);
  let done = 0;
  const files = await Promise.all(
    years.map(async (y) => {
      const rows = await read(y);
      progress(++done, years.length);
      return rows.map(([kind, id, num, date, subject, cents, parties, type, details]) => ({
        kind: config.kinds[kind], id, number: num, year: y, date, subject, cents, type, details,
        parties: parties.map(([ico, name]) => ({ ico, name: name || config.hidden, hidden: !name })),
      }));
    }),
  );
  return { config, rows: files.flat() };
}

const searchText = (row) =>
  (row.text ??= fold(
    [row.number, `${row.number}/${row.year}`, row.subject, row.type]
      .concat(row.parties.flatMap((p) => (p.hidden ? [] : [p.name, p.ico ?? ""])))
      .join(" "),
  ));

// Search

const wholeNumber = (text) => (/^\d{1,6}$/.test(text) ? Number(text) : null);

const amount = (text) => {
  const compact = text.replace(/[\s€]/g, "");
  // 10.000 and 1.250.000,50 use the dot for thousands.
  const plain = (/^-?\d{1,3}(\.\d{3})+(,\d+)?$/.test(compact) ? compact.replaceAll(".", "") : compact).replace(",", ".");
  return /^-?\d+(\.\d+)?$/.test(plain) ? Math.round(Number(plain) * 100) : null;
};

const isoDate = (text) => {
  const date = new Date(`${text}T00:00:00Z`);
  return !Number.isNaN(date.getTime()) && date.toISOString().startsWith(text) && text.length === 10 ? text : null;
};

/** Empty and unreadable values mean "no filter". */
export function readFilters(params) {
  const get = (name) => (params.get(name) ?? "").trim();
  return {
    q: get("q").slice(0, 200),
    typ: ["zmluva", "objednavka", "faktura"].includes(get("typ")) ? get("typ") : "",
    rok: wholeNumber(get("rok")),
    od: isoDate(get("od")),
    do: isoDate(get("do")),
    suma_od: amount(get("suma_od")),
    suma_do: amount(get("suma_do")),
    ico: get("ico"),
    druh: get("druh"),
    tema: get("tema"),
    smer: get("smer"),
    bez_sumy: get("bez_sumy") !== "",
    zoradit: Object.hasOwn(ORDERS, get("zoradit")) ? get("zoradit") : "datum",
    strana: wholeNumber(get("strana")) || 1,
    params,
  };
}

const knownTopic = (f, config) => (Object.hasOwn(config.topics, f.tema) ? f.tema : "");
const knownDirection = (f, config) => (Object.hasOwn(config.directions, f.smer) ? f.smer : "");

function find(rows, f, config) {
  const topic = knownTopic(f, config);
  const direction = knownDirection(f, config);
  const words = fold(f.q).split(" ").filter(Boolean);
  const found = rows.filter(
    (row) =>
      (!f.typ || row.kind === f.typ) &&
      (f.rok === null || row.year === f.rok) &&
      (!f.od || (row.date && row.date >= f.od)) &&
      (!f.do || (row.date && row.date <= f.do)) &&
      (f.suma_od === null || (row.cents !== null && row.cents >= f.suma_od)) &&
      (f.suma_do === null || (row.cents !== null && row.cents <= f.suma_do)) &&
      (!f.ico || row.parties.some((p) => p.ico === f.ico)) &&
      (!f.druh || row.type === f.druh) &&
      (!topic || row.details.topic === topic) &&
      // Only contracts have a stored direction. The city pays its orders and invoices.
      (!direction || (row.details.direction ?? "spending") === direction) &&
      (!f.bez_sumy || row.cents === null) &&
      words.every((word) => searchText(row).includes(word)),
  );
  const [key, sign] = ORDERS[f.zoradit];
  return found.sort((a, b) => {
    if (a[key] === b[key]) return a.kind < b.kind ? -1 : a.kind > b.kind ? 1 : a.id < b.id ? -1 : 1;
    if (a[key] === null || b[key] === null) return a[key] === null ? 1 : -1;
    return a[key] < b[key] ? -sign : sign;
  });
}

// HTML

const recordQuery = (row) =>
  "zaznam/?" + new URLSearchParams({ typ: row.kind, id: row.id, rok: row.year }).toString();

/** Records with a natural person have no number. */
const recordNumber = (row) => (row.number ? ` č. ${escape(row.number)}` : "");

const partyNames = (row) => [...new Set(row.parties.map((p) => p.name))].join(", ") || "neuvedená";

function table(rows, config, root) {
  const line = (row) => `<tr>
<td class="date">${day(row.date)}</td>
<td><a class="title" href="${escape(root + recordQuery(row))}">${escape(row.subject || "Bez uvedeného predmetu")}</a>
<span class="meta"><span class="tag ${row.kind}">${config.labels[row.kind]}</span>${recordNumber(row)}${row.type ? ` · ${escape(row.type)}` : ""}${row.details.cancelled ? " · <strong>Zrušená</strong>" : ""}</span></td>
<td>${escape(partyNames(row))}</td>
<td class="num${row.cents === null ? " none" : ""}">${money(row.cents)}</td>
</tr>`;
  return `<table class="stack">
<thead><tr><th>Dátum</th><th>Predmet</th><th>Zmluvná strana</th><th class="num">Suma</th></tr></thead>
<tbody>${rows.map(line).join("")}</tbody></table>`;
}

/** The search results: one line per record, cut text is in the tooltip. */
function list(rows, typ, config, root) {
  const text = (value) => `<span title="${escape(value)}">${escape(value)}</span>`;
  const contracts = !typ || typ === "zmluva";
  const columns = [
    ["cislo", "Číslo", (row) => text(row.number)],
    ["predmet", "Predmet", (row) => {
      const subject = escape(row.subject || "Bez uvedeného predmetu");
      return `${row.details.cancelled ? '<span class="tag off">Zrušená</span> ' : ""}<a href="${escape(root + recordQuery(row))}" title="${subject}">${subject}</a>`;
    }],
    ["strana", "Zmluvná strana", (row) => text(partyNames(row))],
    ["num", "Suma", (row) => (row.cents === null ? '<span class="none">neuvedená</span>' : money(row.cents))],
    ["date", "Dátum", (row) => day(row.date)],
    !typ && ["typ", "Typ", (row) => `<span class="tag ${row.kind}">${config.labels[row.kind]}</span>`],
    contracts && ["druh", "Druh zmluvy", (row) => text(row.type)],
    ["ico", "IČO", (row) => text(row.parties.map((p) => p.ico).filter(Boolean).join(", "))],
  ].filter(Boolean);
  return `<table class="list">
<thead><tr>${columns.map(([name, title]) => `<th class="${name}">${title}</th>`).join("")}</tr></thead>
<tbody>${rows.map((row) => `<tr>${columns.map(([name, , cell]) => `<td class="${name}">${cell(row)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
}

/** A search address with some filters changed. The value null removes a filter. */
function searchLink(params, changes) {
  const kept = Object.fromEntries([...params].filter(([name, value]) => value.trim() && name !== "strana"));
  const all = Object.entries({ ...kept, ...changes }).filter(([, value]) => value !== null);
  return escape("?" + new URLSearchParams(all).toString());
}

/** The filters in use. Each one can be removed on its own. */
function chips(f, config) {
  const euros = (cents) => money(cents).replace(",00 ", " ");
  const topic = knownTopic(f, config);
  const direction = knownDirection(f, config);
  const used = [
    f.q && ["q", `„${f.q}“`],
    f.typ && ["typ", config.plurals[f.typ]],
    direction && ["smer", config.directions[direction]],
    topic && ["tema", config.topics[topic]],
    f.druh && ["druh", f.druh],
    f.ico && ["ico", `IČO ${f.ico}`],
    f.suma_od !== null && ["suma_od", `od ${euros(f.suma_od)}`],
    f.suma_do !== null && ["suma_do", `do ${euros(f.suma_do)}`],
    f.bez_sumy && ["bez_sumy", "bez uvedenej sumy"],
    f.rok !== null && ["rok", `rok ${f.rok}`],
    f.od && ["od", `od ${day(f.od)}`],
    f.do && ["do", `do ${day(f.do)}`],
  ].filter(Boolean);
  if (!used.length) return "";
  return `<ul class="chips" aria-label="Použité filtre">${used.map(([name, text]) =>
    `<li><a href="${searchLink(f.params, { [name]: null })}" aria-label="Zrušiť filter ${escape(text)}">${escape(text)} <span aria-hidden="true">×</span></a></li>`).join("")}${
    used.length > 1 ? '<li><a class="clear" href="?">Zrušiť všetky filtre</a></li>' : ""}</ul>`;
}

/** Results over time: years, or months when one year is selected. A column narrows the search. */
function timeline(rows, f, config) {
  const kinds = new Set(rows.map((row) => row.kind));
  // Amounts of different record types are never added together, so a mix is counted.
  const amounts = kinds.size === 1 && rows.some((row) => row.cents !== null);
  const groups = new Map();
  for (const row of rows) {
    const period = f.rok === null ? row.year : row.date && Number(row.date.slice(5, 7));
    if (!period || (f.rok === null && period < FIRST_YEAR)) continue;
    if (!groups.has(period)) groups.set(period, []);
    groups.get(period).push(row);
  }
  if (groups.size < 2) return "";
  const [from, to] = f.rok === null ? [Math.min(...groups.keys()), Math.max(...groups.keys())] : [1, 12];
  const columns = Array.from({ length: to - from + 1 }, (_, i) => {
    const own = groups.get(from + i) ?? [];
    return { period: from + i, n: own.length, value: amounts ? total(own) : own.length };
  });
  const top = Math.max(...columns.map((c) => c.value), 1);
  const link = ({ period }) => {
    if (f.rok === null) return searchLink(f.params, { rok: period });
    const month = `${f.rok}-${String(period).padStart(2, "0")}`;
    const last = new Date(Date.UTC(f.rok, period, 0)).getUTCDate();
    return searchLink(f.params, { od: `${month}-01`, do: `${month}-${last}` });
  };
  const column = (c) => {
    const name = f.rok === null ? String(c.period) : MONTHS[c.period - 1];
    const exact = `${name}: ${amounts ? money(c.value) + ", " : ""}${plural(c.n, "záznam", "záznamy", "záznamov")}`;
    const inside = `<span class="track"><span class="bar" style="--size:${(Math.max(c.value, 0) / top * 100).toFixed(1)}%"></span></span>` +
      `<span class="value">${amounts ? shortMoney(c.value) : number(c.value)}</span><span class="label">${name}</span>`;
    const part = f.rok === null && c.period === config.running ? ' class="part"' : ""; // the year is not over
    return c.n ? `<li${part}><a href="${link(c)}" title="${exact}" aria-label="${exact}">${inside}</a></li>` : `<li><span class="empty">${inside}</span></li>`;
  };
  const what = amounts ? `${config.plurals[[...kinds][0]]}: suma` : "Počet záznamov";
  return `<details class="timeline" open><summary>${what} podľa ${f.rok === null ? "rokov" : "mesiacov"}</summary><ol class="columns">${columns.map(column).join("")}</ol></details>`;
}

/** Suppliers whose name or IČO matches the text, most records first. */
function matchingSuppliers(rows, f, root) {
  const words = fold(f.q).split(" ").filter(Boolean);
  if (!words.length || f.ico) return "";
  const found = new Map();
  const known = new Map();
  for (const party of rows.flatMap((row) => row.parties)) {
    if (!party.ico || party.ico === CITY || party.hidden) continue;
    if (!known.has(party.ico)) known.set(party.ico, words.every((word) => `${fold(party.name)} ${party.ico}`.includes(word)));
    if (known.get(party.ico)) found.set(party.ico, { ...party, n: (found.get(party.ico)?.n ?? 0) + 1 });
  }
  const best = [...found.values()].sort((a, b) => b.n - a.n).slice(0, 5);
  return best.length
    ? `<p class="hits">Dodávatelia: ${best.map((p) => `<a href="${root}dodavatel/${escape(p.ico)}/">${escape(p.name)}</a>`).join(", ")}${found.size > best.length ? ` a <a href="${root}dodavatelia/?${escape(new URLSearchParams({ q: f.q }))}">ďalší</a>` : ""}</p>`
    : "";
}

/** All matching rows and the HTML of one results page. */
export function searchPage({ config, rows: all }, filters, root) {
  const rows = find(all, filters, config);
  if (!rows.length) {
    return { rows, html: chips(filters, config) + '<p>Nič sme nenašli. Skúste menej slov alebo zrušte niektorý filter. <a href="?">Zrušiť všetky filtre</a></p>' };
  }
  const pages = Math.ceil(rows.length / PAGE_SIZE);
  const page = Math.min(filters.strana, pages);
  const supplier = filters.ico && rows[0].parties.find((p) => p.ico === filters.ico);
  // Amounts of different record types are never added together.
  const kinds = config.kinds
    .map((kind) => [kind, rows.filter((row) => row.kind === kind)])
    .filter(([, own]) => own.length)
    .map(([kind, own]) =>
      `<li><a href="${searchLink(filters.params, { typ: kind })}">${config.plurals[kind]}: ${number(own.length)}</a>` +
      (own.some((row) => row.cents !== null) ? ` <span class="meta">spolu ${money(total(own))}${own.some((row) => row.details.cancelled) ? " bez zrušených" : ""}</span>` : "") + "</li>");
  const first = (page - 1) * PAGE_SIZE;
  const shown = rows.slice(first, first + PAGE_SIZE);
  const step = (target, sign, name) =>
    target >= 1 && target <= pages && target !== page
      ? `<a href="${searchLink(filters.params, { strana: target })}" aria-label="${name}" title="${name}">${sign}</a>`
      : `<span class="off" aria-hidden="true">${sign}</span>`;
  const pager = (place) => `<nav class="pages ${place}" aria-label="Stránky výsledkov">
<span>Strana ${number(page)} z ${number(pages)} (${number(first + 1)} – ${number(first + shown.length)})</span>
${step(1, "«", "Prvá strana")}${step(page - 1, "‹", "Predchádzajúca strana")}${step(page + 1, "›", "Ďalšia strana")}${step(pages, "»", "Posledná strana")}</nav>`;
  const html = `${chips(filters, config)}<div class="results"><p><strong>${plural(rows.length, "záznam", "záznamy", "záznamov")}</strong></p>
${pager("above")}<span class="tools"><button type="button" class="quiet" data-copy>Kopírovať odkaz</button> <button type="button" class="quiet" id="csv">Stiahnuť CSV</button></span>
<ul class="kinds">${kinds.join("")}</ul>${supplier ? `<p>Zmluvná strana: <a href="${root}dodavatel/${escape(supplier.ico)}/">${escape(supplier.name)}</a></p>` : ""}${matchingSuppliers(rows, filters, root)}</div>
${timeline(rows, filters, config)}
${list(shown, filters.typ, config, root)}
${pager("below")}`;
  return { rows, html };
}

export function toCsv(rows, config, base) {
  // A leading apostrophe stops a spreadsheet from running source text as a formula.
  const cell = (text) => {
    const safe = /^[=+\-@\t\r]/.test(text) ? `'${text}` : text;
    return /[;"\r\n]/.test(safe) ? `"${safe.replaceAll('"', '""')}"` : safe;
  };
  const lines = rows.map((row) => [
    row.kind, cell(row.number), row.date ?? "", cell(row.subject), cell(partyNames(row)),
    row.parties.map((p) => p.ico).filter(Boolean).join(", "),
    row.cents === null ? "" : decimal(row.cents).join("").replace(/(\d\d)$/, ",$1"),
    cell(row.type), config.directions[row.details.direction] ?? "", row.details.cancelled ? "áno" : "",
    config.topics[row.details.topic] ?? "",
    base + recordQuery(row),
  ].join(";"));
  const head = "typ;cislo;datum;predmet;zmluvna_strana;ico;suma;druh_zmluvy;smer;zrusena;tema_odhad;odkaz";
  return "\ufeff" + [head, ...lines].join("\r\n") + "\r\n";
}

// Record page

const CITY_LIST = { zmluva: 778, objednavka: 781, faktura: 779 };

function contractFacts(row, config) {
  const d = row.details;
  return [
    ["Smer platby", escape(config.directions[d.direction])],
    row.type && ["Druh", escape(row.type)],
    ["Dátum podpisu", day(d.signed)],
    ["Dátum zverejnenia", day(d.published)],
  ];
}

export async function recordPage(config, read, params, root) {
  const [kind, id] = [params.get("typ"), params.get("id")];
  const cache = new Map();
  const get = async (year, wantedKind, wantedId) => {
    if (!cache.has(year)) cache.set(year, load(config, read, year));
    return (await cache.get(year)).rows.find((row) => row.kind === wantedKind && row.id === wantedId);
  };
  // Old links may lack the year or contain a different one.
  const hint = wholeNumber(params.get("rok") ?? "");
  let row = hint === null ? undefined : await get(hint, kind, id);
  row ??= config.kinds.includes(kind) && id ? await get(null, kind, id) : undefined;
  if (!row) {
    return `<h1>Tento záznam sme nenašli</h1><p>Mohol zmeniť číslo. <a href="${root}hladat/">Skúste ho vyhľadať</a>.</p>`;
  }

  const d = row.details;
  const link = (other, text) => `<a href="${escape(root + recordQuery(other))}">${escape(text)}</a>`;
  const party = (p) =>
    p.ico && p.ico !== CITY
      ? `<a href="${root}dodavatel/${escape(p.ico)}/">${escape(p.name)}</a> <span class="meta">IČO ${escape(p.ico)}</span>`
      : escape(p.name);

  const facts = [
    ["Suma", `<span class="big">${money(row.cents)}</span>${d.amount_from_crz ? ' <span class="meta">podľa CRZ, mesto sumu neuvádza</span>' : ""}`],
    d.crz_cents && ["Suma v CRZ", `${money(d.crz_cents)} <span class="meta">líši sa od údaja mesta</span>`],
    [kind === "zmluva" ? "Zmluvné strany" : "Dodávateľ", row.parties.map(party).join("<br>") || "neuvedená"],
    ...(kind === "zmluva"
      ? contractFacts(row, config)
      : [[kind === "faktura" ? "Dátum evidencie" : "Dátum vystavenia", day(row.date)]]),
  ];

  let extra = "";
  if (kind === "faktura") {
    facts.push(["Téma", `<a href="${root}hladat/?tema=${d.topic}">${escape(config.topics[d.topic])}</a> <span class="meta">automatický odhad podľa predmetu</span>`]);
    const order = d.order_year === undefined ? undefined : await get(d.order_year, "objednavka", d.order);
    facts.push(["Objednávka", order
      ? `${link(order, `č. ${order.number}: ${order.subject || "bez predmetu"}`)} <span class="meta">${money(order.cents)}</span>`
      : "neuvedená"]);
  }
  if (kind === "objednavka") {
    const listed = d.invoices ?? [];
    const invoices = await Promise.all(listed.map(([year, invoice]) => get(year, "faktura", invoice)));
    extra = invoices.length
      ? `<section><h2>Faktúry k objednávke</h2>${table(invoices, config, root)}<p>Spolu ${money(total(invoices))}. Objednávka môže byť uvedená bez DPH.</p></section>`
      : "";
  }
  if (!row.number) {
    extra = `<p>Zmluvnou stranou je fyzická osoba, živnostník alebo subjekt, ktorého právnu formu sme neoverili. <a href="${root}metodika/#sukromie">Prečo podrobnosti nezverejňujeme</a></p>`;
  }

  const sources = [];
  if (d.crz) sources.push(`<a href="${escape(config.crz.replace("{id}", d.crz))}">Záznam v Centrálnom registri zmlúv</a>`);
  if (!row.id.startsWith("crz-")) {
    sources.push(`<a href="https://egov.trnava.sk/default.aspx?NavigationState=${CITY_LIST[kind]}:0:">egov.trnava.sk</a>` +
      (row.number ? `, ${config.labels[kind].toLowerCase()} č. ${escape(row.number)}${row.year ? ` z roku ${row.year}` : ""}` : ""));
  }
  facts.push(["Zdroj", sources.join("<br>")]);

  return `<p class="crumb"><span class="tag ${kind}">${config.labels[kind]}</span>${recordNumber(row)}${d.cancelled ? " · <strong>Zrušená</strong>" : ""}</p>
<h1>${escape(row.subject || "Bez uvedeného predmetu")}</h1>
<p><button type="button" class="quiet" data-copy>Kopírovať odkaz</button></p>
<dl class="facts">${facts.filter(Boolean).map(([name, value]) => `<dt>${name}</dt><dd>${value}</dd>`).join("")}</dl>${extra}`;
}

// Supplier directory

const SUPPLIER_ORDERS = {
  suma: (a, b) => b.cents - a.cents,
  nazov: (a, b) => byName.compare(a.name, b.name),
  posledny: (a, b) => (a.last === b.last ? 0 : (a.last ?? "") < (b.last ?? "") ? 1 : -1),
};
const byName = new Intl.Collator("sk");

export const readSuppliers = (rows) =>
  rows.map(([ico, name, cents, invoices, orders, contracts, last, topic]) => ({
    ico, name, cents, invoices, orders, contracts, last, topic, text: `${fold(name)} ${ico}`,
  }));

/** Suppliers that match the filters. `count` is the number of rows on the page. */
export function suppliersPage(all, params, config, root, count = PAGE_SIZE) {
  const words = fold(params.get("q") ?? "").split(" ").filter(Boolean);
  const topic = Object.hasOwn(config.topics, params.get("tema") ?? "") ? params.get("tema") : "";
  const order = Object.hasOwn(SUPPLIER_ORDERS, params.get("zoradit") ?? "") ? params.get("zoradit") : "suma";
  const rows = all
    .filter((s) => (!topic || s.topic === topic) && words.every((word) => s.text.includes(word)))
    .sort(SUPPLIER_ORDERS[order]);
  if (!rows.length) return '<p>Žiadny dodávateľ nevyhovuje. Skúste kratší názov alebo inú tému.</p>';
  const parts = (s) => [
    s.invoices && plural(s.invoices, "faktúra", "faktúry", "faktúr"),
    s.orders && plural(s.orders, "objednávka", "objednávky", "objednávok"),
    s.contracts && plural(s.contracts, "zmluva", "zmluvy", "zmlúv"),
  ].filter(Boolean).join(", ");
  const line = (s) => `<tr>
<td><a href="${root}dodavatel/${escape(s.ico)}/">${escape(s.name)}</a> <span class="meta">${parts(s)}, <span class="whole">naposledy ${day(s.last)}</span></span></td>
<td>${escape(config.topics[s.topic] ?? "")}</td>
<td class="num${s.invoices ? "" : " none"}">${s.invoices ? money(s.cents) : "bez faktúr"}</td></tr>`;
  return `<p aria-live="polite"><strong>${plural(rows.length, "dodávateľ", "dodávatelia", "dodávateľov")}</strong></p>
<table class="stack directory"><thead><tr><th>Dodávateľ</th><th>Hlavná téma</th><th class="num">Faktúry spolu</th></tr></thead>
<tbody>${rows.slice(0, count).map(line).join("")}</tbody></table>
${rows.length > count ? `<p class="more"><button type="button" id="viac">Zobraziť ďalších ${number(Math.min(PAGE_SIZE, rows.length - count))}</button></p>` : ""}`;
}

// Grants

const APPROVED = 0; // position in STATUSES in grants.py
const GRANT_NOTES = ["", "zamietnutá", "bez rozhodnutia", "nevyhovujúca"];
const GRANT_ORDERS = {
  rok: () => 0, // the file starts with the newest year
  schvalene: (a, b) => (b.approved ?? -1) - (a.approved ?? -1),
  pozadovane: (a, b) => (b.requested ?? -1) - (a.requested ?? -1),
};

export const readGrants = (rows) =>
  rows.map(([year, area, applicant, ico, project, status, requested, approved]) => ({
    year, area, applicant, ico, project, status, requested, approved, text: fold(`${applicant || ""} ${ico} ${project}`),
  }));

/** Applications that match the filters. `count` is the number of rows on the page. */
export function grantsPage(all, params, config, root, count = PAGE_SIZE) {
  const words = fold(params.get("q") ?? "").split(" ").filter(Boolean);
  const [year, area, status] = ["rok", "oblast", "stav"].map((name) => params.get(name) ?? "");
  const order = Object.hasOwn(GRANT_ORDERS, params.get("zoradit") ?? "") ? params.get("zoradit") : "rok";
  const rows = all
    .filter((g) => (!year || String(g.year) === year) && (!area || g.area === area) &&
      (!status || String(g.status) === status) && words.every((word) => g.text.includes(word)))
    .sort(GRANT_ORDERS[order]);
  if (!rows.length) return "<p>Žiadna žiadosť nevyhovuje. Skúste kratší názov alebo menej filtrov.</p>";
  const sum = rows.reduce((cents, g) => cents + (g.approved ?? 0), 0);
  const name = (g) => (g.ico ? `<a href="${root}dodavatel/${escape(g.ico)}/">${escape(g.applicant)}</a>` : escape(g.applicant || config.hidden));
  const line = (g) => `<tr><td class="date">${g.year}</td>
<td>${escape(g.project)}<span class="meta">${escape(g.area || "oblasť neuvedená")}</span></td>
<td>${name(g)}</td>
<td class="num${g.status === APPROVED ? "" : " none"}">${g.status === APPROVED ? money(g.approved) : GRANT_NOTES[g.status]}<span class="meta">žiadali ${money(g.requested)}</span></td></tr>`;
  return `<p aria-live="polite"><strong>${plural(rows.length, "žiadosť", "žiadosti", "žiadostí")}</strong>, schválené spolu <span class="whole">${money(sum)}</span></p>
<table class="stack"><thead><tr><th>Rok</th><th>Projekt</th><th>Žiadateľ</th><th class="num">Schválené</th></tr></thead>
<tbody>${rows.slice(0, count).map(line).join("")}</tbody></table>
${rows.length > count ? `<p class="more"><button type="button" id="viac">Zobraziť ďalších ${number(Math.min(PAGE_SIZE, rows.length - count))}</button></p>` : ""}`;
}

// Page

const LISTS = {
  dodavatelia: { parse: readSuppliers, render: suppliersPage },
  dotacie: { parse: readGrants, render: grantsPage },
};

/** A list with filters above it. The id of the form is also the name of its data file. */
async function startDirectory(form, output, config) {
  const { parse, render } = LISTS[form.id];
  const response = await fetch(`../data/${form.id}.json?v=${config.version}`);
  if (!response.ok) throw new Error(`data/${form.id}.json: ${response.status}`);
  const all = parse(await response.json());
  let count = PAGE_SIZE;
  const fill = () => {
    const params = new URLSearchParams(location.search);
    for (const field of form.elements) {
      field.value = params.get(field.name) ?? "";
      if (field.selectedIndex < 0) field.selectedIndex = 0;
    }
  };
  const show = () => { output.innerHTML = render(all, new URLSearchParams(new FormData(form)), config, "../", count); };
  const change = () => {
    count = PAGE_SIZE;
    const used = [...form.elements].filter((f) => f.value.trim() && f.selectedIndex !== 0).map((f) => [f.name, f.value.trim()]);
    history.replaceState(null, "", used.length ? "?" + new URLSearchParams(used) : location.pathname);
    show();
  };
  form.addEventListener("input", change);
  form.addEventListener("submit", (event) => { event.preventDefault(); change(); });
  output.addEventListener("click", (event) => {
    if (event.target.id !== "viac") return;
    const next = count;
    count += PAGE_SIZE;
    show();
    output.querySelectorAll("tbody tr")[next]?.querySelector("a")?.focus({ preventScroll: true });
  });
  fill();
  show();
}

async function copyLink(button) {
  const label = button.textContent;
  try {
    await navigator.clipboard.writeText(location.href);
    button.textContent = "Odkaz skopírovaný";
  } catch {
    button.textContent = "Skopírujte adresu z prehliadača";
  }
  setTimeout(() => { button.textContent = label; }, 2500);
}

function start() {
  const output = document.getElementById("vystup");
  if (!output) return;
  const config = JSON.parse(document.getElementById("config").textContent);
  output.addEventListener("click", (event) => {
    if (event.target.matches("[data-copy]")) copyLink(event.target);
  });
  const directory = document.getElementById("dodavatelia") ?? document.getElementById("dotacie");
  if (directory) {
    // The short list in the page stays when the data cannot be loaded.
    startDirectory(directory, output, config).catch((error) => {
      console.error(error);
      output.insertAdjacentHTML("afterbegin", "<p>Celý zoznam sa nepodarilo načítať. Zobrazujeme len položky s najvyššou sumou.</p>");
    });
    return;
  }
  const files = new Map();
  const read = (year) => {
    if (!files.has(year)) {
      const request = fetch(`../data/${year}.json?v=${config.version}`).then((response) => {
        if (!response.ok) throw new Error(`data/${year}.json: ${response.status}`);
        return response.json();
      });
      request.catch(() => files.delete(year));
      files.set(year, request);
    }
    return files.get(year);
  };
  const failed = (error) => {
    console.error(error);
    output.innerHTML = "<p>Údaje sa nepodarilo načítať. Skontrolujte pripojenie a obnovte stránku.</p>";
  };
  const form = document.getElementById("filtre");
  if (!form) {
    recordPage(config, read, new URLSearchParams(location.search), "../").then((html) => {
      output.innerHTML = html;
      document.title = `${output.querySelector("h1").textContent} | Výdavky mesta Trnava`;
    }, failed);
    return;
  }

  // The filters are a side panel on a wide screen and a closed section on a narrow one.
  const panel = form.querySelector("details");
  const wide = matchMedia("(min-width: 1200px)");
  const arrange = () => { panel.open = wide.matches; };
  wide.addEventListener("change", arrange);
  arrange();
  // A panel taller than the window sticks by its bottom edge, so it needs no scrollbar.
  new ResizeObserver(() => form.style.setProperty("--height", `${form.offsetHeight}px`)).observe(form);

  let found = [];
  let latest = 0;
  const data = new Map();
  async function show() {
    const turn = ++latest;
    const filters = readFilters(new URLSearchParams(location.search));
    for (const field of form.elements) {
      if (field.type === "checkbox") field.checked = filters[field.name];
      else if (field.name) {
        const raw = filters.params.get(field.name) ?? "";
        field.value = field.name === "zoradit" ? filters.zoradit : ["", null].includes(filters[field.name]) ? "" : raw;
      }
    }
    const used = [...panel.querySelectorAll("input, select")]
      .filter((f) => (f.type === "checkbox" ? f.checked : f.value && f.name !== "zoradit")).length;
    panel.querySelector("summary").textContent = used ? `Filtre (${used})` : "Filtre";
    output.setAttribute("aria-busy", "true");
    const key = filters.rok;
    if (!data.has(key)) {
      const request = load(config, read, key, (done, all) => {
        if (turn === latest) output.innerHTML = `<p>Načítavam údaje: ${done} z ${all} rokov</p>`;
      });
      request.catch(() => data.delete(key));
      data.set(key, request);
    }
    try {
      const loaded = await data.get(key);
      if (turn !== latest) return;
      const result = searchPage(loaded, filters, "../");
      found = result.rows;
      output.innerHTML = result.html;
    } catch (error) {
      if (turn === latest) failed(error);
    }
    output.removeAttribute("aria-busy");
  }
  const go = async (query) => {
    history.pushState(null, "", query || "?");
    await show();
    if (output.getBoundingClientRect().top < 0) output.scrollIntoView();
  };
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const filled = [...new FormData(form)].filter(([name, value]) => value.trim() && !(name === "zoradit" && value === "datum"));
    arrange();
    go("?" + new URLSearchParams(filled));
  });
  const follow = (event) => {
    const link = event.target.closest('a[href^="?"]');
    if (link && !event.ctrlKey && !event.metaKey && !event.shiftKey && event.button === 0) {
      event.preventDefault();
      arrange();
      go(link.getAttribute("href"));
    }
  };
  form.addEventListener("click", follow);
  output.addEventListener("click", (event) => {
    if (event.target.id === "csv") {
      const file = new Blob([toCsv(found, config, new URL("../", location.href).href)], { type: "text/csv" });
      const link = Object.assign(document.createElement("a"), { href: URL.createObjectURL(file), download: "trnava.csv" });
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
      return;
    }
    follow(event);
  });
  addEventListener("popstate", show);
  show();
}

if (typeof document !== "undefined") start();
