# Testing Haunted Domains

Run these commands from the repository root.

## Offline Python tests

```bash
python3 -m unittest discover -s tests -b
```

Expect a nonzero test count followed by `OK`. The `-b` flag buffers test
output and shows it on failures and errors. The suite uses Python's standard
library, temporary files, and mocks for RDAP requests, clocks and sleeps.
It runs offline without credentials, a server or a browser.

- `tests/test_data.py` covers CSV and JSON exports, deduplication, data
  validation and snapshot preservation on export errors. A row missing a
  required column or a result with zero rows across all pages stops the
  export. An individual empty page is allowed if the merged count matches
  `total_ghosts`.
- `tests/test_rdap.py` covers the 24-hour boundary, missing status even with
  a fresh timestamp, `--force`, `--limit` and `--dry-run`. It also checks
  that a missing `ghosts` key or a missing `domain` on a row due for lookup
  stops the run. An empty list makes no requests or timestamp updates.
  Mocked responses cover IDNA request URLs, preservation of Unicode names
  in the snapshot, HTTP 404 and 429, malformed HTTP 200 response bodies,
  and network retries.

### CI and coverage

The [Offline tests workflow](.github/workflows/ci.yml) runs the offline suite
on pushes and pull requests using Python 3.12 and 3.14 on `ubuntu-latest`.
Each job caches pip downloads using the pinned requirements file and
publishes script coverage in its GitHub Actions summary without enforcing a
minimum. Playwright and standalone snapshot validation are separate local
checks.

To reproduce the coverage run, use an environment where `python3` resolves
to Python 3.12 or 3.14. Repeat with the other version to match the matrix.

```bash
python3 -m pip install -r .github/requirements-ci.txt
python3 -m coverage run --source=scripts -m unittest discover -s tests -b
python3 -m coverage report --format=markdown
```

## Playwright checks

With Node.js and npm available, install the locked test dependencies and
Playwright's Chromium:

```bash
npm --prefix tests/pwcheck ci
npm --prefix tests/pwcheck exec -- playwright install chromium
```

Run the full browser suite:

```bash
node tests/pwcheck/check.js
```

The runner serves the site on an ephemeral local port and exits nonzero if
any check fails. Set `PW_MODULE` to a custom Playwright package path or
`CHROMIUM_PATH` to a custom Chromium binary path if needed.

To list sections or run a single section:

```bash
node tests/pwcheck/check.js --list
node tests/pwcheck/check.js --only search
```

## Standalone data validation

```bash
python3 scripts/validate_data.py
```

This validates the checked-in `data/ghosts.json` without a browser or live
RDAP requests. Expect exit code 0 and zero warnings for the shipped data.
