# Haunted Domains — Kiroween 2026 Costume Contest

A Halloween-themed interactive graveyard for domains that vanished from the
domsect.io leaderboard, plus a resurrection-value radar: which domains died,
when they were last seen, what they last listed for, whether they are
registered right now, and whether they are worth sniping. Static site — no
backend, no login, no API keys.

Live demo: https://homxh.github.io/haunted-domains/

## Built with Kiro

Haunted Domains was built with Kiro from a written spec: requirements, design
and a task plan in `.kiro/specs/haunted-domains/`, and product and
data-integrity rules in `.kiro/steering/product.md`. A Kiro hook in
`.kiro/hooks/` is set up to run the data validator when `data/ghosts.json` is
saved. The site is static: HTML, CSS and vanilla JavaScript, with no build
step and no backend.

## The data

The ghost list comes from the domsect.io leaderboard. It is exported from
Supabase in pages, and `scripts/export_to_ghosts.py` merges the pages into
`data/ghosts.json`. It refuses to write the file unless the merged count
matches the total the export reports. `scripts/rdap_check.py` then adds a
saved registration snapshot, with its `checked_at` time, to every ghost. The
export query and its paging steps, the definition of a ghost, the snapshot
method and the data rules are in [`data/DATA-README.md`](data/DATA-README.md).

## Run it and check it

The site is static, with no build step. Serve the folder and open it:

```bash
python3 -m http.server 8000      # then visit http://localhost:8000
```

Opening `index.html` straight from disk does not work, because browsers block
the data fetch. The page shows an error panel that says so.

### Offline data tests

From the repository root, run the suite with Python 3 (CI uses 3.12):

```bash
python3 -m unittest discover -s tests -b
```

The suite uses only the Python standard library. It writes synthetic data to
temporary directories and mocks RDAP requests, time and sleeps. You can run it
offline without credentials, a server or a browser.

- `tests/test_data.py` checks CSV and JSON exports, deduplication, snapshot
  preservation on errors and data validation. With [#13](https://github.com/homxh/haunted-domains/pull/13),
  it also checks that the exporter rejects a rank of `1.9` and exports `2.0` as `2`.
- `tests/test_rdap.py` checks response handling, retries, the 24-hour freshness
  cutoff and refresh options such as `--dry-run`.

Look for a nonzero test count followed by `OK`. If discovery reports zero tests,
check that you're at the repository root and both test files are present.
The `-b` flag shows captured output only for failures and errors.

#### Export and RDAP edge cases

- A row missing a required column or an export with zero rows across all
  pages stops the export and preserves the previous snapshot. Individual
  empty pages are fine if the merged count matches `total_ghosts`.
- Export keeps `bücher.test` and `xn--bcher-kva.test` as separate entries.
  RDAP uses IDNA for the request and keeps the original spelling in the
  snapshot, including when HTTP 404 yields `available`.
- RDAP exits on a missing `ghosts` key or a missing `domain` on a row due
  for lookup. An empty list triggers no requests or timestamp updates.
  RDAP skips rows with a nonempty `rdap_status` and a timestamp less than
  24 hours old unless you use `--force`. A missing status triggers a lookup.

### Continuous integration

The [Offline tests workflow](.github/workflows/ci.yml) runs the same command
on `ubuntu-latest` for every push and pull request. In GitHub Actions, open
**Offline tests**, select the run for your commit and expand the unittest
step in the **test** job to see the results.

### Browser checks and standalone validation

The Playwright checks start their own server, so nothing else needs to be running:

```bash
cd tests/pwcheck && npm install && npx playwright install chromium && cd ../..
node tests/pwcheck/check.js                  # about a minute, exit 0 when everything passes
node tests/pwcheck/check.js --only search    # one section (see --list)
python3 scripts/validate_data.py             # the data validator on its own
```

If Playwright or Chromium live somewhere unusual, set `PW_MODULE` (a path to
the `playwright` package) and `CHROMIUM_PATH` (a browser binary). The tooling
in `tests/pwcheck` is for testing only; the site has no dependencies.

## What's in here

| Path | What it is |
| --- | --- |
| `index.html`, `assets/app.js`, `assets/style.css` | The whole site: HTML, vanilla JS and CSS, no build step |
| `tests/pwcheck/check.js` | Playwright checks: data, cards, search and filters, detail, errors, layouts, accessibility |
| `scripts/validate_data.py` | Validates `data/ghosts.json` (run by the Kiro hook and by the checks) |
| `scripts/export_to_ghosts.py` | Merges the paged Supabase export pages into `data/ghosts.json` |
| `data/DATA-README.md` | Provenance, ghost definition, export query, RDAP method, data rules |
| `scripts/rdap_check.py` | Batch RDAP snapshot: attaches `rdap_status` + `checked_at` to ghosts |
| `.kiro/specs/haunted-domains/requirements.md` | EARS-style requirements (8 requirements) |
| `.kiro/specs/haunted-domains/design.md` | Architecture, data model, visual design, testing |
| `.kiro/specs/haunted-domains/tasks.md` | Implementation plan, checkboxed |
| `.kiro/steering/product.md` | Product + data-integrity + honest-framing steering for Kiro |

## The honest-framing rule (non-negotiable)

"Death" in this app means **last seen on the domsect.io Top 60 board** —
nothing more. The data cannot prove a domain expired or was deleted, and
the app must never claim it did. A ghost's "death date" is its `last_seen`
date; its "last price" is its last listed GoDaddy price. The resurrection
status is an RDAP snapshot with a `checked_at` timestamp, not a live check.
See Requirement 8.
