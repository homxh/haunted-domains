# Troubleshooting Haunted Domains

Run each Bash example from the repository root. Both use temporary files
and deliberately trigger a diagnostic before showing the fix.

## Export reports fewer unique ghosts than expected

Two downloads can cover the same page. The exporter counts each domain
once, so the raw row count can match `total_ghosts` even with a missing page.
Try passing the first page twice, then supply the second page.

```bash
(
  set -e
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT
  exporter="$PWD/scripts/export_to_ghosts.py"
  cd "$work"
  mkdir data
  cat > first.csv <<'CSV'
domain,tld,first_seen,last_seen,days_on_board,days_missing,last_rank,last_score,risk,last_price,last_ends,age_years,backlinks,history,window_start,window_end,total_ghosts
one.test,.test,2026-11-15,2026-11-15,1,1,8,79,Review needed,$1,unknown,2,n/a,unknown,2026-10-06,2026-11-16,2
CSV
  sed 's/one\.test/two.test/' first.csv > second.csv
  if python3 "$exporter" first.csv first.csv; then exit 1; fi
  test ! -e data/ghosts.json
  python3 "$exporter" first.csv second.csv
)
```

The first run reports `merged 1 unique ghosts from 2 rows, but total_ghosts is 2`.
The second prints `wrote data/ghosts.json: 2 ghosts, window 2026-10-06 to 2026-11-16`.
The working directory matters because the exporter writes relative to it.

For real data, check the [query offsets](data/DATA-README.md) for gaps or
repeats. If rows conflict or the pages disagree on the window or total,
download all pages again from the same export.

## Validation reports an incorrect days_missing

For a ghost last seen on October 6, the November 16 window end is 41 days
later. Counting both endpoints gives 42. Reproduce the error on a copy of
the shipped snapshot, then check the original.

```bash
(
  set -e
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT
  python3 - "$work/ghosts.json" <<'PY'
import json
import sys

with open("data/ghosts.json", encoding="utf-8") as source:
    snapshot = json.load(source)
snapshot["ghosts"][0]["days_missing"] += 1
with open(sys.argv[1], "w", encoding="utf-8") as target:
    json.dump(snapshot, target)
PY
  if python3 scripts/validate_data.py "$work/ghosts.json"; then exit 1; fi
  python3 scripts/validate_data.py data/ghosts.json
)
```

The copy fails with `days_missing is 42 but window end 2026-11-16 minus last_seen 2026-10-06 is 41`.
The original passes with 1,199 ghosts and zero warnings. For a new export,
compute the difference from the board window end, independent of today's
date or the RDAP check time.

## RDAP timestamps are empty or the run only shows skips

- **Validation fails just after export.** An empty `meta.rdap_checked_at`
  produces a warning, but empty timestamps on individual ghosts fail
  validation. On the real export, run `python3 scripts/rdap_check.py`
  from the repository root, then validate again. This contacts rdap.org
  and saves results. A dry run leaves the timestamps empty.
- **A limited preview prints only a summary.** If the first three rows
  are fresh and have statuses, `--limit 3 --dry-run` reports `'skipped': 3`
  and stops before row four. The summary's `checked_at` is the run time.
  For a live preview of those same rows, use the
  [forced dry run](README.md#refresh-the-rdap-snapshot).

## Playwright reports an unknown section

Run `node tests/pwcheck/check.js --list` to see exact names. The runner
splits on commas and preserves spaces, so `--only 'search, detail'` looks
for a section named ` detail` with a leading space. Use
`--only search,detail` after [installing Playwright](TESTING.md#playwright-checks).
