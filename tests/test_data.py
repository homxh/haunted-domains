import csv
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from scripts import export_to_ghosts as export
from scripts import validate_data as validator


STAMP = "2024-03-01T12:00:00Z"
GHOST = {
    "domain": "alpha.test",
    "tld": ".test",
    "first_seen": "2024-02-28",
    "last_seen": "2024-02-29",
    "days_on_board": 2,
    "days_missing": 1,
    "last_rank": 1,
    "last_score": 100,
    "risk": "low",
    "last_price": "$1,250",
    "last_ends": "Mar 1",
    "age_years": 0,
    "backlinks": "12",
    "history": "Listed twice",
}
ROW = dict(GHOST, window_start="2024-02-28", window_end="2024-03-01", total_ghosts=2)


class ExportTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.output = Path(directory.name) / "ghosts.json"
        self.page = self.output.with_name("page.json")
        output_patch = patch.object(export, "OUT", self.output)
        output_patch.start()
        self.addCleanup(output_patch.stop)

    def test_merge_overlapping_csv_and_wrapped_json(self):
        csv_page = self.page.with_suffix(".csv")
        with csv_page.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=ROW)
            writer.writeheader()
            writer.writerow(dict(ROW, domain=" zulu.test "))
            writer.writerow(ROW)
        self.page.write_text(json.dumps({"rows": [ROW]}))

        export.main([str(csv_page), str(self.page)])

        data = json.loads(self.output.read_text())
        self.assertEqual(data["meta"], {
            "window": "2024-02-28 to 2024-03-01",
            "ghost_count": 2,
            "sample": False,
            "rdap_checked_at": "",
        })
        expected = dict(GHOST, rdap_status="unknown", rdap_checked_at="")
        self.assertEqual(data["ghosts"], [expected, dict(expected, domain="zulu.test")])

    def test_sort_by_last_seen_then_domain_after_deduplication(self):
        earlier = dict(ROW, domain="zulu.test", last_seen="2024-02-28",
                       days_on_board=1, days_missing=2, total_ghosts=3)
        later = dict(ROW, total_ghosts=3)
        self.page.write_text(json.dumps([
            dict(later, domain="beta.test"), earlier, later,
            dict(earlier, domain=" zulu.test "),
        ]))

        export.main([str(self.page)])

        data = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(data["meta"]["ghost_count"], 3)
        self.assertEqual([ghost["domain"] for ghost in data["ghosts"]],
                         ["zulu.test", "alpha.test", "beta.test"])

    def test_case_sensitive_merge_is_independent_of_page_order(self):
        other = self.page.with_name("other.json")
        self.page.write_text(json.dumps([ROW, dict(ROW, domain="Alpha.test")]))
        other.write_text(json.dumps([dict(ROW, domain=" alpha.test ")]))

        for pages in ((self.page, other), (other, self.page)):
            with self.subTest(pages=pages):
                export.main([str(page) for page in pages])
                data = json.loads(self.output.read_text(encoding="utf-8"))
                self.assertEqual([ghost["domain"] for ghost in data["ghosts"]],
                                 ["Alpha.test", "alpha.test"])

    def test_quoted_multiline_csv_and_json_round_trip(self):
        history = 'Listed, "twice"\r\nArchived at C:\\domains\t→ sold'
        row = dict(ROW, history=history, total_ghosts=1)
        csv_page = self.page.with_suffix(".csv")
        with csv_page.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=ROW)
            writer.writeheader()
            writer.writerow(row)
        self.page.write_text(json.dumps([row]), encoding="utf-8")

        export.main([str(csv_page), str(self.page)])

        data = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual([ghost["history"] for ghost in data["ghosts"]], [history])

    def test_unicode_domain_merges_across_csv_and_json(self):
        row = dict(ROW, domain="bücher.test", total_ghosts=1)
        csv_page = self.page.with_suffix(".csv")
        with csv_page.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=ROW)
            writer.writeheader()
            writer.writerow(row)
        self.page.write_text(json.dumps([row]))
        export.main([str(csv_page), str(self.page)])
        snapshot = self.output.read_text(encoding="utf-8")
        self.assertIn("bücher.test", snapshot)
        data = json.loads(snapshot)
        self.assertEqual(data["meta"]["ghost_count"], 1)
        self.assertEqual([ghost["domain"] for ghost in data["ghosts"]], ["bücher.test"])

    def test_empty_page_and_distinct_unicode_and_idna_rows(self):
        empty = self.page.with_name("empty.json")
        empty.write_text("[]")
        domains = ["bücher.test", "xn--bcher-kva.test"]
        self.page.write_text(json.dumps([dict(ROW, domain=name) for name in domains]))

        export.main([str(empty), str(self.page)])

        data = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(data["meta"]["ghost_count"], 2)
        self.assertEqual([ghost["domain"] for ghost in data["ghosts"]], domains)

    def test_missing_csv_column_on_later_page_preserves_snapshot(self):
        self.output.write_text("original")
        self.page.write_text(json.dumps([ROW]))
        csv_page = self.page.with_suffix(".csv")
        row = dict(ROW, domain="beta.test")
        del row["last_rank"]
        with csv_page.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=row)
            writer.writeheader()
            writer.writerow(row)

        with self.assertRaisesRegex(SystemExit, "missing columns: .*last_rank"):
            export.main([str(self.page), str(csv_page)])
        self.assertEqual(self.output.read_text(), "original")

    def test_each_missing_column_is_reported(self):
        for field in ROW:
            with self.subTest(field=field):
                row = dict(ROW, total_ghosts=1)
                del row[field]
                self.page.write_text(json.dumps([row]))
                with self.assertRaisesRegex(SystemExit, f"missing columns: .*{field}"):
                    export.main([str(self.page)])
                self.assertFalse(self.output.exists())

    def test_header_only_csv_and_empty_wrapped_json_preserve_snapshot(self):
        self.output.write_text("original")
        csv_page = self.page.with_suffix(".csv")
        csv_page.write_text(",".join(ROW) + "\n")
        self.page.write_text(json.dumps({"rows": []}))
        with redirect_stdout(StringIO()) as output, self.assertRaisesRegex(SystemExit, "empty export"):
            export.main([str(csv_page), str(self.page)])
        self.assertEqual(output.getvalue().splitlines(), [
            f"{csv_page}: 0 rows",
            f"{self.page}: 0 rows",
        ])
        self.assertEqual(self.output.read_text(), "original")

    def test_bad_exports_preserve_existing_snapshot(self):
        self.output.write_text("original")
        second = dict(ROW, domain="beta.test")
        cases = [
            ([], "empty export"),
            ([{}], "missing columns"),
            ([ROW], "a page is missing"),
            ([ROW, dict(ROW, last_score=42)], "conflicting rows"),
            ([ROW, dict(second, total_ghosts=3)], "disagree on total"),
            ([ROW, dict(second, window_end="2024-03-02")], "disagree on the window"),
            ([dict(ROW, domain="demo.example")], "bad domain"),
            ([dict(ROW, last_rank=True)], "bad integer for last_rank"),
            ([dict(ROW, last_score="high")], "bad integer for last_score"),
            ({"rows": None}, "no row array"),
            (42, "not an array"),
        ]
        for payload, message in cases:
            with self.subTest(message=message):
                self.page.write_text(json.dumps(payload))
                with self.assertRaisesRegex(SystemExit, message):
                    export.main([str(self.page)])
                self.assertEqual(self.output.read_text(), "original")

    def test_missing_arguments_and_unreadable_page(self):
        with self.assertRaisesRegex(SystemExit, "usage"):
            export.main([])
        with self.assertRaisesRegex(SystemExit, "cannot read export"):
            export.main([str(self.page)])


class ValidationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "ghosts.json"
        self.meta = {
            "window": "2024-02-28 to 2024-03-01",
            "ghost_count": 1,
            "sample": False,
            "rdap_checked_at": STAMP,
        }
        self.ghost = dict(GHOST, rdap_status="registered", rdap_checked_at=STAMP)

    def validate(self, *ghosts):
        self.path.write_text(json.dumps({"meta": self.meta, "ghosts": ghosts}))
        return validator.validate(self.path)

    def test_leap_day_and_cli_exit_codes(self):
        self.assertEqual(self.validate(self.ghost), ([], [], 1))
        args = ["validate_data.py", str(self.path)]
        self.assertEqual(validator.main(args), 0)
        self.path.write_text("{")
        self.assertEqual(validator.main(args), 1)
        self.path.unlink()
        self.assertIn("file not found", validator.validate(self.path)[0][0])

    def test_missing_meta_timestamp_only_warns(self):
        self.meta["rdap_checked_at"] = ""
        errors, warnings, count = self.validate(self.ghost)
        self.assertEqual(errors, [])
        self.assertEqual(count, 1)
        self.assertIn("meta.rdap_checked_at is empty", warnings[0])
        self.assertEqual(validator.main(["validate_data.py", str(self.path)]), 0)

    def test_latest_snapshot_must_match_meta(self):
        self.meta["ghost_count"] = 2
        newer = dict(self.ghost, domain="beta.test", rdap_checked_at="2024-03-02T00:00:00Z")
        errors, _, _ = self.validate(newer, self.ghost)
        self.assertIn("latest ghost snapshot", errors[0])
        self.meta["rdap_checked_at"] = newer["rdap_checked_at"]
        self.assertEqual(self.validate(newer, self.ghost), ([], [], 2))

    def test_each_duplicate_points_to_the_first_occurrence(self):
        self.meta["ghost_count"] = 4
        other = dict(self.ghost, domain="beta.test")
        errors, _, _ = self.validate(self.ghost, other, self.ghost, self.ghost)
        self.assertEqual(errors, [
            "ghosts[2] alpha.test: duplicate of ghosts[0]",
            "ghosts[3] alpha.test: duplicate of ghosts[0]",
        ])

    def test_collects_multiple_errors(self):
        self.path.with_name("ghosts.sample.json").touch()
        self.meta.update(sample=True, window="2024-03-01 to 2024-02-28")
        errors, _, count = self.validate(self.ghost, self.ghost)
        self.assertEqual(count, 2)
        for message in ("sample file", "meta.sample", "ghost_count", "starts after", "duplicate"):
            self.assertIn(message, "\n".join(errors))

    def test_invalid_document_shapes(self):
        cases = [
            ([], "top level must be an object"),
            ({"ghosts": []}, "missing 'meta'"),
            ({"meta": self.meta, "ghosts": {}}, "ghosts must be an array"),
            ({"meta": self.meta, "ghosts": []}, "ghosts is empty"),
            ({"meta": None, "ghosts": [self.ghost]}, "meta: must be an object"),
            ({"meta": self.meta, "ghosts": [None]}, "ghosts[0]: must be an object"),
        ]
        for payload, message in cases:
            with self.subTest(message=message):
                self.path.write_text(json.dumps(payload))
                errors, _, _ = validator.validate(self.path)
                self.assertIn(message, "\n".join(errors))

    def test_schema_detects_missing_and_unexpected_fields(self):
        self.meta["extra"] = self.meta.pop("window")
        self.ghost["extra"] = self.ghost.pop("history")
        errors, _, _ = self.validate(self.ghost)
        for label, field in [("meta", "window"), ("ghosts[0] alpha.test", "history")]:
            self.assertIn(f"{label}: missing fields ['{field}']", errors)
            self.assertIn(f"{label}: unexpected fields ['extra']", errors)

    def test_invalid_metadata_types_and_formats(self):
        self.meta.update(ghost_count=True, window="Feb to Mar", rdap_checked_at="yesterday")
        errors, _, _ = self.validate(self.ghost)
        for message in ("ghost_count must be an integer", "window must look", "rdap_checked_at must be"):
            self.assertIn(message, "\n".join(errors))

    def test_invalid_ghost_fields(self):
        cases = [
            ("domain", "alpha.example", "sample domain"),
            ("domain", "Alpha.test", "lower case"),
            ("tld", ".invalid", "does not end"),
            ("tld", "test", "must start"),
            ("history", " ", "history is empty"),
            ("backlinks", 12, "must be a string"),
            ("first_seen", "2023-02-29", "not a YYYY-MM-DD"),
            ("first_seen", "2024-02-27", "before the window start"),
            ("first_seen", "2024-03-01", "is after"),
            ("last_seen", "2024-03-01", "latest board"),
            ("days_missing", 0, "at least 1"),
            ("days_missing", 2, "minus last_seen"),
            ("days_on_board", 3, "exceeds"),
            ("days_on_board", 0, "at least 1"),
            ("last_rank", False, "must be an integer"),
            ("last_rank", 0, "at least 1"),
            ("last_score", 101, "0 to 100"),
            ("age_years", -1, "must not be negative"),
            ("rdap_status", "sold", "must be one of"),
            ("rdap_checked_at", "2024-03-01T25:00:00Z", "must be YYYY"),
        ]
        for field, value, message in cases:
            with self.subTest(field=field, value=value):
                errors, _, _ = self.validate({**self.ghost, field: value})
                self.assertIn(message, "\n".join(errors))
