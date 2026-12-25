// Runs the published app.js against published data files, without a browser.
// stdin: [["search" | "record" | "csv" | "suppliers" | "grants", query], ...]; stdout: a JSON list of results.
import { readFileSync } from "node:fs";

const site = process.argv[2];
const source = readFileSync(`${site}/static/app.js`);
const app = await import(`data:text/javascript;base64,${source.toString("base64")}`);
const page = readFileSync(`${site}/hladat/index.html`, "utf8");
const config = JSON.parse(page.match(/<script type="application\/json" id="config">(.*?)<\/script>/s)[1]);
const read = async (year) => JSON.parse(readFileSync(`${site}/data/${year}.json`, "utf8"));

const run = {
  async search(query) {
    const filters = app.readFilters(new URLSearchParams(query));
    const { rows, html } = app.searchPage(await app.load(config, read, filters.rok), filters, "../");
    return { ids: rows.map((row) => `${row.kind}/${row.id}`), html };
  },
  async csv(query) {
    const filters = app.readFilters(new URLSearchParams(query));
    const { rows } = app.searchPage(await app.load(config, read, filters.rok), filters, "../");
    return app.toCsv(rows, config, "https://example.github.io/repo/");
  },
  async suppliers(query) {
    const rows = app.readSuppliers(await read("dodavatelia"));
    return app.suppliersPage(rows, new URLSearchParams(query), config, "../");
  },
  async grants(query) {
    return app.grantsPage(app.readGrants(await read("dotacie")), new URLSearchParams(query), config, "../");
  },
  async record(query) {
    return app.recordPage(config, read, new URLSearchParams(query), "../");
  },
};

const out = [];
for (const [name, query] of JSON.parse(readFileSync(0, "utf8"))) out.push(await run[name](query));
process.stdout.write(JSON.stringify(out));
