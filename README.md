# Výdavky mesta Trnava

Search the contracts, orders, invoices and grants of the City of Trnava (IČO 00313114)
with organisations. The result is a static website.

Data: [city open data](https://egov.trnava.sk/default.aspx?NavigationState=1100:0:) and the
[Central Register of Contracts](https://www.crz.gov.sk/), both CC BY. Legal forms:
[Register účtovných závierok](https://www.registeruz.sk/). This is not an official site of the city.

## What is not published

`src/trnava/privacy.py` hides natural persons before the database is written:

- Only organisations are named. Sole traders are natural persons, so they are hidden
  too, and so is a supplier whose legal form is unknown.
- A record with such a party keeps its type, dates, topic and amount. The name, IČO,
  number, subject and source link are left out.
- Contact details and names are removed from the other subjects. A capitalised word is
  published only when it is in `src/trnava/words.txt` or in the name of the organisation.
  The import lists hidden words in `unknown-words.txt` in the data folder. Add a word to
  `words.txt` only when it cannot name a person.
- A record is also hidden when its subject names a person together with their health, death,
  boarding school, lawsuit or debt.
- Addresses of suppliers and documents of contracts are left out.
- The site shows source data and totals. It does not rate suppliers.

To hide an organisation on request, add its IČO to `blocked.txt` in the data folder. To hide
one record, add its type and ID to `hide.txt` there, for example `faktura 2026-15`. Then
import with the three `--skip` options, build and publish again.

## Design

`samosprava.css`, `theme.js`, `logo/` and `fonts/` in `src/trnava/static/` are copies from
the shared [design repository](https://github.com/samosprava-v-datach/design). Change them
there and copy them here. `style.css` has only what this site adds.

## Build the site

You need [uv](https://docs.astral.sh/uv/). The tests also need Node.js.

```bash
uv sync
uv run trnava-import                      # download the data
uv run trnava-site --base /trnava-crzp/   # generate site/
uv run python -m http.server -d site
uv run pytest
```

The first import reads every day of the register since 2011 and takes hours because of
its rate limits. It can be interrupted. Use `--crz-from 2022-01-01` for a shorter history.

## Never commit the raw data

The raw files name private persons. They are stored outside the repository, in
`../trnava-crzp-data`, or in the folder in `TRNAVA_DATA`. Do not run the import in
GitHub Actions: caches and artifacts of a public repository can be read by others.

## Publish

GitHub Pages serves the `gh-pages` branch. Each publication replaces it with one commit.

```bash
rm -rf ../trnava-crzp-data/pages.git && git init -q --bare ../trnava-crzp-data/pages.git
pages() { git --git-dir=../trnava-crzp-data/pages.git -c core.bare=false -c core.autocrlf=false --work-tree=site "$@"; }
pages symbolic-ref HEAD refs/heads/gh-pages
pages add -A . && pages commit -q -m "chore: publish site"
pages push --force https://github.com/samosprava-v-datach/trnava-crzp.git gh-pages
```
