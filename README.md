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
matches the total the export reports. `scripts/rdap_check.py` then records
each ghost's registration snapshot in `rdap_status` and `rdap_checked_at`.
See [the data guide](data/DATA-README.md) for the export query, paging steps
and data rules.

## Data CLI

Run the Python 3 scripts from the repository root. To check the shipped
snapshot offline, go straight to [validation](#validate-a-snapshot).
For common errors and two offline examples, see
[Troubleshooting](TROUBLESHOOTING.md).

### Merge export pages

`python3 scripts/export_to_ghosts.py PAGE [PAGE ...]` takes one or more
file paths. Pass every page from the same export in one command. For
example, for a two-page export:

```bash
python3 scripts/export_to_ghosts.py page1.csv page2.json
```

The script reads `.json` files as arrays of rows (or the first list in a
wrapper object) and other files as CSV. It merges identical domain entries
and rejects conflicts, inconsistent windows or totals, and incomplete
exports. A successful merge **replaces `data/ghosts.json`**, resets each
status to `unknown` and clears the RDAP timestamps. Run a full RDAP refresh
before validating the new export. The validator requires a timestamp on
every row.

### Refresh the RDAP snapshot

`python3 scripts/rdap_check.py [--force] [--limit N] [--dry-run]` reads
and updates `data/ghosts.json` in place. It refuses files marked as sample
data. Use `-h` or `--help` to print the options and exit.

```bash
# Preview the first three rows, including fresh ones. This contacts rdap.org.
python3 scripts/rdap_check.py --force --limit 3 --dry-run

# Refresh all rows due for a check and save the results.
python3 scripts/rdap_check.py
```

- By default, a row is skipped if it has a nonempty `rdap_status` (including
  `unknown`) and a `rdap_checked_at` less than 24 hours old. A missing or empty
  status triggers a refresh even with a recent timestamp. Missing, invalid
  or at least 24-hour-old timestamps also trigger a refresh.
- `--force` bypasses the skip check. `--limit N` considers the first `N` rows,
  including skipped rows. The default (`0`) means unlimited. Negative limits
  trigger a usage error before the script opens the snapshot. `--dry-run`
  performs lookups and prints results without writing the file.
- Refreshed rows get the run's UTC timestamp in `rdap_checked_at`. At least
  one refreshed row is required to update `meta.rdap_checked_at`. A run that
  skips every row leaves the timestamp values intact.

The skip check treats future timestamps as fresh and accepts any nonempty
status. The validator checks that statuses are one of `registered`,
`available` or `unknown`.

### Internationalized domains and lookup results

RDAP uses Python's IDNA codec for non-ASCII names in the request URL. For
example, `bücher.test` is queried as `xn--bcher-kva.test`. The script preserves
the original spelling in the snapshot and sends ASCII names that pass IDNA
encoding as supplied. Blank names and encoding failures (including ASCII
labels over 63 bytes) yield `unknown` without an HTTP request. The
exporter keeps Unicode and Punycode spellings as separate entries.

HTTP 200 yields `registered`, HTTP 404 yields `available` and other HTTP
errors, including 429, yield `unknown` without a retry. Classification uses
the HTTP status, so malformed JSON in a 200 response still yields
`registered`. Requests have a 10-second timeout and a network error can
trigger one retry.

### Validate a snapshot

`python3 scripts/validate_data.py [PATH]` checks the repository's
`data/ghosts.json` by default. Pass one path to check another snapshot.
The validator exits with 0 for success (including warnings) or 1 for
validation errors. Both the validator and exporter treat `--help` as a
file path.

```bash
python3 scripts/validate_data.py
python3 scripts/validate_data.py backups/ghosts.json
```

## Run it and check it

The site is static, with no build step. Serve the folder and open it:

```bash
python3 -m http.server 8000      # then visit http://localhost:8000
```

Opening `index.html` straight from disk does not work, because browsers block
the data fetch. The page shows an error panel that says so.

From the repository root, run the offline Python suite with:

```bash
python3 -m unittest discover -s tests -b
```

After [installing Playwright and Chromium](TESTING.md#playwright-checks),
run all checks with no arguments, list section names with `--list`, or
select one or more comma-separated names with `--only`:

```bash
node tests/pwcheck/check.js
node tests/pwcheck/check.js --list
node tests/pwcheck/check.js --only search,detail
```

See [the testing guide](TESTING.md) for the Python 3.12 and 3.14 CI
coverage commands.

## What's in here

| Path | What it is |
| --- | --- |
| `index.html`, `assets/app.js`, `assets/style.css` | The whole site: HTML, vanilla JS and CSS, no build step |
| `tests/pwcheck/check.js` | Playwright checks: data, cards, search and filters, detail, errors, layouts, accessibility |
| `scripts/validate_data.py` | Validates `data/ghosts.json` (run by the Kiro hook and by the checks) |
| `scripts/export_to_ghosts.py` | Merges the paged Supabase export pages into `data/ghosts.json` |
| `data/DATA-README.md` | Provenance, ghost definition, export query, RDAP method, data rules |
| `scripts/rdap_check.py` | Batch RDAP snapshot with `rdap_status` and `rdap_checked_at` |
| `.kiro/specs/haunted-domains/requirements.md` | EARS-style requirements (8 requirements) |
| `.kiro/specs/haunted-domains/design.md` | Architecture, data model, visual design, testing |
| `.kiro/specs/haunted-domains/tasks.md` | Implementation plan, checkboxed |
| `.kiro/steering/product.md` | Product + data-integrity + honest-framing steering for Kiro |

## The honest-framing rule (non-negotiable)

"Death" in this app means **last seen on the domsect.io Top 60 board** —
nothing more. The data cannot prove a domain expired or was deleted, and
the app must never claim it did. A ghost's "death date" is its `last_seen`
date; its "last price" is its last listed GoDaddy price. The resurrection
status and its `rdap_checked_at` timestamp come from the saved RDAP snapshot.
See Requirement 8.
