import json
import tempfile
import unittest
from datetime import datetime, timezone
from http.client import BadStatusLine, HTTPConnection, HTTPMessage
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, build_opener
from urllib.response import addinfourl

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

    def test_ascii_request_preserves_domain(self):
        self.assertEqual(rdap.check("Alpha-2.test"), "registered")
        self.urlopen.assert_called_once()
        args, kwargs = self.urlopen.call_args
        self.assertEqual(args[0].full_url, "https://rdap.org/domain/Alpha-2.test")
        self.assertEqual(args[0].get_header("Accept"), "application/json")
        self.assertEqual(kwargs["timeout"], 10)

    def test_http_errors_do_not_retry(self):
        for code in (403, 404, 408, 429, 503, 504):
            with self.subTest(code=code):
                self.urlopen.reset_mock()
                self.urlopen.side_effect = HTTPError("", code, "error", {}, None)
                self.assertEqual(rdap.check("alpha.test"), "available" if code == 404 else "unknown")
                self.urlopen.assert_called_once()
                self.sleep.assert_not_called()

    def test_other_success_statuses_are_unknown(self):
        for code in (201, 204, 206):
            with self.subTest(code=code):
                self.urlopen.reset_mock()
                self.urlopen.return_value.__enter__.return_value.status = code
                self.assertEqual(rdap.check("alpha.test"), "unknown")
                self.urlopen.assert_called_once()
                self.sleep.assert_not_called()

    def test_malformed_status_line_retries_once(self):
        self.urlopen.side_effect = BadStatusLine("invalid status")
        self.assertEqual(rdap.check("alpha.test"), "unknown")
        self.assertEqual(self.urlopen.call_count, 2)
        self.sleep.assert_called_once_with(1)

    def mock_redirects(self, *results):
        redirects = HTTPRedirectHandler()
        # Use a small budget so one interrupted redirect is enough to expose reused history.
        redirects.max_repeats = 1
        opener = build_opener(ProxyHandler({}), redirects)
        responses = []
        for result in results:
            if isinstance(result, Exception):
                responses.append(result)
                continue
            code, location = result
            headers = HTTPMessage()
            if location is not None:
                headers["Location"] = location
            response = addinfourl(BytesIO(b""), headers, None, code)
            response.msg = "test response"
            responses.append(response)
        self.urlopen.side_effect = opener.open
        return self.patch(HTTPSHandler, "https_open", side_effect=responses)

    def test_timeout_after_redirect_retries_with_fresh_redirect_history(self):
        open_https = self.mock_redirects(
            (302, "/registry"), TimeoutError(), (302, "/registry"), (200, None)
        )
        self.assertEqual(rdap.check("alpha.test"), "registered")
        requests = [call.args[0] for call in open_https.call_args_list]
        self.assertEqual([req.selector for req in requests],
                         ["/domain/alpha.test", "/registry", "/domain/alpha.test", "/registry"])
        self.assertEqual([req.timeout for req in requests], [rdap.TIMEOUT_S] * 4)
        self.sleep.assert_called_once_with(1)

    def test_redirect_loop_returns_unknown_without_retry(self):
        open_https = self.mock_redirects((302, "/registry"), (302, "/registry"))
        self.assertEqual(rdap.check("alpha.test"), "unknown")
        self.assertEqual(open_https.call_count, 2)
        self.urlopen.assert_called_once()
        self.sleep.assert_not_called()

    def test_malformed_json_on_http_200_still_means_registered(self):
        response = self.urlopen.return_value.__enter__.return_value
        response.read.return_value = b'{"objectClassName":'
        self.assertEqual(rdap.check("alpha.test"), "registered")
        self.urlopen.assert_called_once()
        response.read.assert_not_called()

    def test_timeout_then_404_returns_available(self):
        self.urlopen.side_effect = [TimeoutError(), HTTPError("", 404, "not found", {}, None)]
        self.assertEqual(rdap.check("alpha.test"), "available")
        self.assertEqual(self.urlopen.call_count, 2)
        self.sleep.assert_called_once_with(1)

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
        self.sleep.assert_called_once_with(1)

    def test_rate_limit_on_retry_waits_before_next_domain(self):
        events = []
        outcomes = iter([
            URLError("offline"),
            HTTPError("", 429, "too many requests", {}, None),
            self.urlopen.return_value,
        ])

        def lookup(request, timeout):
            events.append(request.selector)
            outcome = next(outcomes)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        self.urlopen.side_effect = lookup
        self.sleep.side_effect = lambda seconds: events.append(seconds)
        result = self.run_cli("--force")
        self.assertEqual(events, [
            "/domain/alpha.test", 1, "/domain/alpha.test", 1, "/domain/beta.test", 1,
        ])
        self.assertEqual([g["rdap_status"] for g in result["ghosts"]], ["unknown", "registered"])

    def test_freshness_boundary(self):
        self.assertTrue(rdap.fresh(RECENT))
        for stamp in (EXPIRED, "", None, "invalid"):
            with self.subTest(stamp=stamp):
                self.assertFalse(rdap.fresh(stamp))

    def run_cli(self, *flags, sample=False, data=None):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "ghosts.json"
        self.data = data if data is not None else {
            "meta": {"sample": sample, "rdap_checked_at": RECENT},
            "ghosts": [
                {"domain": "alpha.test", "rdap_checked_at": RECENT, "rdap_status": "unknown"},
                {"domain": "beta.test", "rdap_checked_at": EXPIRED, "rdap_status": "unknown"},
            ],
        }
        path.write_text(json.dumps(self.data))
        with patch.object(rdap, "PATH", path), patch("sys.argv", ["rdap_check.py", *flags]):
            rdap.main()
        return json.loads(path.read_text(encoding="utf-8"))

    def test_missing_snapshot_fields_and_meta_are_created(self):
        result = self.run_cli(data={"ghosts": [{"domain": "alpha.test"}]})
        self.urlopen.assert_called_once()
        self.assertEqual(result["ghosts"], [
            {"domain": "alpha.test", "rdap_status": "registered", "rdap_checked_at": NOW}
        ])
        self.assertEqual(result["meta"]["rdap_checked_at"], NOW)

    def test_missing_required_fields_stop_before_lookup(self):
        for data, message in [
            ({"meta": {}}, "missing ghosts"),
            ({"ghosts": [{}]}, "ghosts\\[0\\]: missing domain"),
        ]:
            with self.subTest(data=data), self.assertRaisesRegex(SystemExit, message):
                self.run_cli(data=data)
        self.urlopen.assert_not_called()

    def test_empty_ghosts_preserve_snapshot(self):
        data = {"meta": {"rdap_checked_at": RECENT}, "ghosts": []}
        self.assertEqual(self.run_cli(data=data), data)
        self.urlopen.assert_not_called()
        self.sleep.assert_not_called()

    def test_unicode_domain_uses_idna_only_for_lookup(self):
        def prepare_request(request, timeout):
            # putrequest encodes the request line without opening a socket.
            HTTPConnection(request.host).putrequest("GET", request.selector)
            return self.urlopen.return_value

        self.urlopen.side_effect = prepare_request
        result = self.run_cli(data={"ghosts": [{"domain": "bücher.test"}]})
        self.assertEqual(result["ghosts"], [
            {"domain": "bücher.test", "rdap_status": "registered", "rdap_checked_at": NOW}
        ])
        self.urlopen.assert_called_once()
        request = self.urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://rdap.org/domain/xn--bcher-kva.test")

    def test_fresh_timestamp_refreshes_missing_status(self):
        data = {"ghosts": [{"domain": "alpha.test", "rdap_checked_at": RECENT}]}
        result = self.run_cli(data=data)
        self.urlopen.assert_called_once()
        self.assertEqual(result["ghosts"][0]["rdap_status"], "registered")
        self.assertEqual(result["ghosts"][0]["rdap_checked_at"], NOW)
        self.assertEqual(result["meta"]["rdap_checked_at"], NOW)

    def test_force_on_empty_list_does_not_create_meta(self):
        data = {"ghosts": []}
        self.assertEqual(self.run_cli("--force", data=data), data)
        self.urlopen.assert_not_called()
        self.sleep.assert_not_called()

    def test_unicode_404_preserves_original_domain(self):
        self.urlopen.side_effect = HTTPError("", 404, "not found", {}, None)
        result = self.run_cli(data={"ghosts": [{"domain": "例子.测试"}]})
        self.urlopen.assert_called_once()
        request = self.urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://rdap.org/domain/xn--fsqu00a.xn--0zwm56d")
        self.assertEqual(result["ghosts"], [
            {"domain": "例子.测试", "rdap_status": "available", "rdap_checked_at": NOW}
        ])

    def test_absolute_idn_and_punycode_use_the_same_lookup_url(self):
        for domain in ("BÜCHER.test.", "xn--bcher-kva.test."):
            with self.subTest(domain=domain):
                self.urlopen.reset_mock()
                self.assertEqual(rdap.check(domain), "registered")
                self.urlopen.assert_called_once()
                self.assertEqual(
                    self.urlopen.call_args.args[0].full_url,
                    "https://rdap.org/domain/xn--bcher-kva.test.",
                )

    def test_max_length_ascii_label_is_accepted(self):
        domain = "a" * 63 + ".test"
        self.assertEqual(rdap.check(domain), "registered")
        self.assertEqual(self.urlopen.call_args.args[0].full_url, rdap.RDAP_URL % domain)

    def test_invalid_domains_return_unknown_without_lookup(self):
        self.urlopen.side_effect = HTTPError("", 404, "not found", {}, None)
        for domain in ("", " \t ", "alpha..test", "a" * 64 + ".test", "ü" * 64 + ".test"):
            with self.subTest(domain=domain):
                self.urlopen.reset_mock()
                self.assertEqual(rdap.check(domain), "unknown")
                self.urlopen.assert_not_called()

    def test_refresh_only_expired_and_update_meta(self):
        result = self.run_cli()
        self.urlopen.assert_called_once()
        self.assertTrue(self.urlopen.call_args.args[0].full_url.endswith("/beta.test"))
        self.sleep.assert_called_once_with(1)
        self.assertEqual(result["ghosts"][0], self.data["ghosts"][0])
        self.assertEqual(result["ghosts"][1]["rdap_status"], "registered")
        self.assertEqual(result["ghosts"][1]["rdap_checked_at"], NOW)
        self.assertEqual(result["meta"]["rdap_checked_at"], NOW)

    def test_skipping_fresh_rows_preserves_lookup_and_snapshot_order(self):
        fresh = {"domain": "beta.test", "rdap_checked_at": RECENT, "rdap_status": "unknown"}
        data = {"ghosts": [{"domain": "zulu.test"}, fresh, {"domain": "alpha.test"}]}

        result = self.run_cli(data=data)

        self.assertEqual([call.args[0].selector for call in self.urlopen.call_args_list],
                         ["/domain/zulu.test", "/domain/alpha.test"])
        self.assertEqual([row["domain"] for row in result["ghosts"]],
                         ["zulu.test", "beta.test", "alpha.test"])
        self.assertEqual(result["ghosts"][1], fresh)

    def test_future_timestamp_skips_lookup_and_preserves_snapshot(self):
        data = {
            "meta": {"rdap_checked_at": RECENT},
            "ghosts": [{
                "domain": "alpha.test",
                "rdap_status": "available",
                "rdap_checked_at": "2024-03-02T12:00:01Z",
            }],
        }
        result = self.run_cli(data=data)
        self.urlopen.assert_not_called()
        self.assertEqual(result, data)

    def test_missing_or_invalid_timestamp_refreshes_cached_status(self):
        for fields in ({}, {"rdap_checked_at": "invalid"}, {"rdap_checked_at": None}):
            with self.subTest(fields=fields):
                self.urlopen.reset_mock()
                ghost = {"domain": "alpha.test", "rdap_status": "available", **fields}
                result = self.run_cli(data={"meta": {"rdap_checked_at": RECENT}, "ghosts": [ghost]})
                self.urlopen.assert_called_once()
                self.assertEqual(result["ghosts"][0]["rdap_status"], "registered")
                self.assertEqual(result["ghosts"][0]["rdap_checked_at"], NOW)
                self.assertEqual(result["meta"]["rdap_checked_at"], NOW)

    def test_invalid_limit_rejected_before_snapshot_access(self):
        snapshot = self.patch(rdap, "open", create=True, wraps=open)
        for values in ((), ("",), ("abc",), ("1.5",), ("-1",)):
            with self.subTest(values=values):
                with self.assertRaises(SystemExit) as error:
                    self.run_cli("--limit", *values)
                self.assertEqual(error.exception.code, 2)
                snapshot.assert_not_called()
                self.urlopen.assert_not_called()

    def test_zero_and_above_row_count_limits_match_unlimited_default(self):
        default = self.run_cli("--force")
        self.assertEqual([row["rdap_checked_at"] for row in default["ghosts"]], [NOW, NOW])
        for limit in ("0", "3"):
            with self.subTest(limit=limit):
                self.urlopen.reset_mock()
                self.assertEqual(self.run_cli("--force", "--limit", limit), default)
                self.assertEqual(self.urlopen.call_count, 2)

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
