import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

from scripts import rdap_check as rdap


NOW = "2024-03-02T12:00:00Z"
RECENT = "2024-03-01T12:00:01Z"
EXPIRED = "2024-03-01T12:00:00Z"


class RdapTests(unittest.TestCase):
    def setUp(self):
        self.urlopen = self.patch(rdap.urllib.request, "urlopen")
        self.urlopen.return_value.__enter__.return_value.status = 200
        self.sleep = self.patch(rdap.time, "sleep")
        clock = self.patch(rdap, "datetime", wraps=datetime)
        clock.now.return_value = datetime(2024, 3, 2, 12, tzinfo=timezone.utc)

    def patch(self, obj, name, **kwargs):
        patcher = patch.object(obj, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_registered_request(self):
        self.assertEqual(rdap.check("alpha.test"), "registered")
        self.urlopen.assert_called_once()
        args, kwargs = self.urlopen.call_args
        self.assertEqual(args[0].full_url, "https://rdap.org/domain/alpha.test")
        self.assertEqual(args[0].get_header("Accept"), "application/json")
        self.assertEqual(kwargs["timeout"], 10)

    def test_http_errors_do_not_retry(self):
        for code, expected in [(404, "available"), (503, "unknown")]:
            with self.subTest(code=code):
                self.urlopen.reset_mock()
                self.urlopen.side_effect = HTTPError("", code, "error", {}, None)
                self.assertEqual(rdap.check("alpha.test"), expected)
                self.urlopen.assert_called_once()

    def test_network_error_retries_once(self):
        response = MagicMock()
        response.__enter__.return_value.status = 200
        self.urlopen.side_effect = [URLError("offline"), response]
        self.assertEqual(rdap.check("alpha.test"), "registered")
        self.assertEqual(self.urlopen.call_count, 2)
        self.sleep.assert_called_once_with(1)

    def test_repeated_timeout_returns_unknown(self):
        self.urlopen.side_effect = TimeoutError
        self.assertEqual(rdap.check("alpha.test"), "unknown")
        self.assertEqual(self.urlopen.call_count, 2)

    def test_freshness_boundary(self):
        self.assertTrue(rdap.fresh(RECENT))
        for stamp in (EXPIRED, "", None, "invalid"):
            with self.subTest(stamp=stamp):
                self.assertFalse(rdap.fresh(stamp))

    def run_cli(self, *flags, sample=False):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "ghosts.json"
        self.data = {
            "meta": {"sample": sample, "rdap_checked_at": RECENT},
            "ghosts": [
                {"domain": "alpha.test", "rdap_checked_at": RECENT, "rdap_status": "unknown"},
                {"domain": "beta.test", "rdap_checked_at": EXPIRED, "rdap_status": "unknown"},
            ],
        }
        path.write_text(json.dumps(self.data))
        with patch.object(rdap, "PATH", path), patch("sys.argv", ["rdap_check.py", *flags]):
            rdap.main()
        return json.loads(path.read_text())

    def test_refresh_only_expired_and_update_meta(self):
        result = self.run_cli()
        self.urlopen.assert_called_once()
        self.assertTrue(self.urlopen.call_args.args[0].full_url.endswith("/beta.test"))
        self.sleep.assert_called_once_with(1)
        self.assertEqual(result["ghosts"][0], self.data["ghosts"][0])
        self.assertEqual(result["ghosts"][1]["rdap_status"], "registered")
        self.assertEqual(result["ghosts"][1]["rdap_checked_at"], NOW)
        self.assertEqual(result["meta"]["rdap_checked_at"], NOW)

    def test_limit_with_no_refresh_preserves_meta(self):
        result = self.run_cli("--limit", "1")
        self.urlopen.assert_not_called()
        self.assertEqual(result, self.data)

    def test_force_respects_limit(self):
        result = self.run_cli("--force", "--limit", "1")
        self.urlopen.assert_called_once()
        self.assertEqual(result["ghosts"][0]["rdap_checked_at"], NOW)
        self.assertEqual(result["ghosts"][1], self.data["ghosts"][1])

    def test_dry_run_checks_without_writing(self):
        result = self.run_cli("--dry-run")
        self.urlopen.assert_called_once()
        self.assertEqual(result, self.data)

    def test_sample_refused_before_lookup(self):
        with self.assertRaisesRegex(SystemExit, "sample file"):
            self.run_cli(sample=True)
        self.urlopen.assert_not_called()
