import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


SCRIPT = Path(__file__).resolve().parents[1] / "alpaca" / "download_stock_bars.py"
spec = importlib.util.spec_from_file_location("marketfetch_alpaca_bars", SCRIPT)
tool = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = tool
spec.loader.exec_module(tool)


def raw(stamp, close=Decimal("10.1234567890123456789")):
    return {"t": stamp, "o": 10, "h": 12, "l": 9, "c": close, "v": 1234, "n": 5, "vw": 10}


def day(value):
    return date.fromisoformat(value)


def reply(bars=None, token=None, code=200, headers=None):
    return SimpleNamespace(status_code=code, headers=headers or {},
                           content=tool.encoded({"bars": bars, "next_page_token": token}))


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name).resolve()
        self.env = self.root / ".env"

    def settings(self, root="./data", child="alpaca", key="test-key", secret="test-secret"):
        self.env.write_text(f'ALPACA_API_KEY={key}\nALPACA_API_SECRET={secret}\n'
                            f'DATA_ROOT_DIR="{root}"\nALPACA_DATA_DIR="{child}"\n', encoding="utf-8")

    def test_repository_dotenv_and_cwd_independent_resolution(self):
        self.settings(child="datasets/alpaca")
        with patch.dict(os.environ, {"ALPACA_API_KEY": "outside", "DATA_ROOT_DIR": "outside"}):
            config = tool.load_config(self.root)
        self.assertEqual(config.root, self.root / "data" / "datasets" / "alpaca")
        self.assertEqual(config.key, "test-key")
        self.assertNotIn("test-secret", repr(config))
        self.assertEqual(tool.load_config.__defaults__, (SCRIPT.parents[1],))

    def test_home_data_root(self):
        self.settings("~/RawData/MarketFetch/")
        self.assertEqual(tool.load_config(self.root).root, (Path.home() / "RawData/MarketFetch/alpaca").resolve())

    @unittest.skipUnless(os.name == "nt", "Windows filesystem required")
    def test_windows_drive_letters_and_forward_slashes(self):
        self.settings((self.root / "share").as_posix(), "provider/alpaca")
        self.assertEqual(tool.load_config(self.root).root, self.root / "share" / "provider" / "alpaca")

    def test_missing_and_unsafe_configuration(self):
        with self.assertRaisesRegex(tool.DownloadError, "repository-root .env"):
            tool.load_config(self.root)
        self.settings(key="")
        with self.assertRaisesRegex(tool.DownloadError, "ALPACA_API_KEY"):
            tool.load_config(self.root)
        for subdir in ("../escape", "one/../two", "D:escape", "D:/outside", "/absolute", "//host/share", "CON"):
            with self.subTest(subdir=subdir):
                self.settings(child=subdir)
                with self.assertRaisesRegex(tool.DownloadError, "relative subdirectory"):
                    tool.load_config(self.root)
        (self.root / "file").touch()
        self.settings(root="file")
        with self.assertRaisesRegex(tool.DownloadError, "contains a file"):
            tool.load_config(self.root)


class CliTests(unittest.TestCase):
    baseline = ["--symbols", "qqq", "TQQQ", "QQQ", "BRK.B", "--start", "2024-01-01", "--end", "2024-02-29"]

    def test_cli_and_aliases(self):
        args = tool.arguments(self.baseline)
        self.assertEqual(args.symbols, ["QQQ", "TQQQ", "BRK.B"])
        self.assertEqual(args.feed, "sip")
        self.assertEqual(args.timeframe.api, "1Min")
        for value, result in (("05t", "5Min"), ("23H", "23Hour"), ("59Min", "59Min"), ("1D", "1Day"),
                              ("1W", "1Week"), ("12M", "12Month"), ("6Month", "6Month")):
            self.assertEqual(tool.arguments(self.baseline + ["--timeframe", value]).timeframe.api, result)

    def test_invalid_cli_arguments(self):
        for argv in ([], self.baseline + ["--feed", "other"], self.baseline + ["--start", "2024-03-01"],
                     self.baseline + ["--start", "20240101"], self.baseline + ["--start", "2024-02-30"],
                     self.baseline + ["--symbols", "../QQQ"], self.baseline + ["--symbols", "NUL"],
                     *(self.baseline + ["--timeframe", value] for value in ("0Min", "60Min", "24H", "2W", "5M"))):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                tool.arguments(argv)
            self.assertEqual(error.exception.code, 2)

    def test_script_help_from_different_working_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            result = subprocess.run([sys.executable, str(SCRIPT), "--help"], cwd=temp, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--symbols", result.stdout)


class ApiTests(unittest.TestCase):
    def fetch(self, *replies):
        self.session = Mock()
        self.session.get.side_effect = replies
        self.sleep = Mock()
        self.client = tool.AlpacaClient(self.session, self.sleep)
        return self.client.bars(["QQQ", "TQQQ"], day("2024-03-09"), day("2024-03-11"), tool.parse_frame("5Min"), "iex")

    def test_pagination_multiple_symbols_and_timezone_bounds(self):
        one = raw("2024-03-09T15:00:00Z")
        two = raw("2024-03-10T14:00:00Z")
        result = self.fetch(reply({"QQQ": [one]}, "next"), reply({"TQQQ": [two]}))
        self.assertEqual(list(result), [("QQQ", one), ("TQQQ", two)])
        params = self.session.get.call_args.kwargs["params"]
        self.assertEqual(params["page_token"], "next")
        self.assertEqual(params["symbols"], "QQQ,TQQQ")
        self.assertEqual(params["adjustment"], "raw")
        self.assertEqual(params["asof"], "-")
        self.assertEqual(params["feed"], "iex")
        self.assertEqual(params["start"], "2024-03-09T05:00:00+00:00")
        self.assertEqual(params["end"], "2024-03-11T03:59:59.999999+00:00")
        self.assertEqual(params["timeframe"], "5Min")

    def test_rate_limit_transient_error_and_network_retry(self):
        result = self.fetch(reply(code=429, headers={"Retry-After": "7"}), reply(code=503),
                            tool.requests.Timeout(), reply())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(list(result), [])
        self.assertEqual([call.args[0] for call in self.sleep.call_args_list], [7, 2, 4])
        self.assertEqual(self.client.requests, 4)

    def test_auth_errors_and_retry_exhaustion_do_not_expose_payloads(self):
        for code in (401, 403):
            rows = self.fetch(reply({"private": ["secret"]}, code=code))
            with self.assertRaisesRegex(tool.AccessError, f"HTTP {code}") as error:
                list(rows)
            self.assertNotIn("secret", str(error.exception))
            self.sleep.assert_not_called()
        rows = self.fetch(*(reply(code=503) for _ in range(4)))
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(tool.DownloadError, "HTTP 503"):
            list(rows)

    def test_repeated_page_token_and_malformed_page(self):
        for pages in ((reply({}, "first"), reply({}, "first")),
                      (SimpleNamespace(status_code=200, headers={}, content=b'{"bars":{}}'),)):
            with self.subTest(pages=pages), self.assertRaises(tool.DownloadError):
                list(self.fetch(*pages))


class DownloadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.now = datetime(2025, 7, 15, 17, tzinfo=tool.UTC)
        self.feed = "sip"

    def download(self, start, end, frame, pages=(), force=False, symbols=("QQQ",)):
        args = SimpleNamespace(start=day(start), end=day(end), timeframe=tool.parse_frame(frame),
                               symbols=symbols, feed=self.feed, force=force)
        session = Mock()
        session.get.side_effect = pages
        client = tool.AlpacaClient(session, Mock())
        counts = Counter()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            tool.acquire(args, self.root, client, self.now, counts)
        return counts, session.get

    def partition(self, frame, date_value, symbol="QQQ"):
        return tool.output_partition(self.root, self.feed, tool.parse_frame(frame), symbol, day(date_value))

    def bars(self, frame, date_value, symbol="QQQ"):
        return tool.json.loads(self.partition(frame, date_value, symbol).path.read_bytes(), use_decimal=True)

    def coverage(self, frame, date_value, symbol="QQQ"):
        return tool.json.loads(self.partition(frame, date_value, symbol).state_path.read_bytes())

    def test_minute_index_is_loaded_once_and_written_per_batch(self):
        first, last = "2024-01-02", "2024-01-16"
        partition = self.partition("1Min", first)
        other = self.partition("1Min", last)
        atomic_write = tool.atomic_write
        publications = []

        def check_publication(target, contents):
            if target == partition.state_path:
                days = tool.json.loads(contents)["days"]
                for label, entry in days.items():
                    if entry["status"] == "bars":
                        data = (target.parent / f"{label}.json").read_bytes()
                        self.assertEqual(entry["sha256"], tool.digest(data))
                publications.append(days)
            atomic_write(target, contents)

        with patch.object(tool.MinuteCoverage, "read", wraps=tool.MinuteCoverage.read) as load, \
                patch.object(tool, "atomic_write", side_effect=check_publication):
            counts, get = self.download(first, last, "1Min", [
                reply({"QQQ": [raw(f"{first}T14:30:00Z")]}), reply({"QQQ": [raw(f"{last}T14:30:00Z")]}),
            ])
        load.assert_called_once_with(partition.state_path)
        self.assertEqual(get.call_count, 2)
        self.assertEqual(counts["created"], 2)
        self.assertEqual(counts["empty"], 13)
        self.assertEqual(other.state_path, partition.state_path)
        self.assertEqual(partition.state_path.name, "coverage.json")
        self.assertEqual(len(publications), 2)
        self.assertNotIn(last, publications[0])
        self.assertEqual(len(publications[1]), 15)
        self.assertEqual(publications[1]["2024-01-03"], {"status": "empty", "sha256": None})
        self.assertFalse(self.partition("1Min", "2024-01-03").path.exists())
        self.assertFalse(list(partition.path.parent.glob("*.coverage.json")))
        count, get = self.download(first, last, "1Min")
        self.assertEqual(count["covered"], 15)
        get.assert_not_called()

    def test_minute_coverage_isolated_by_year_symbol_feed_and_timeframe(self):
        first, last = "2024-12-31", "2025-01-01"
        for feed, frame in (("sip", "1Min"), ("iex", "1Min"), ("sip", "5Min")):
            self.feed = feed
            counts, _ = self.download(first, last, frame, [reply(), reply()], symbols=("QQQ", "TQQQ"))
            self.assertEqual(counts["empty"], 4)
            for symbol in ("QQQ", "TQQQ"):
                for label in (first, last):
                    self.assertEqual(self.coverage(frame, label, symbol), {
                        "version": 1, "days": {label: {"status": "empty", "sha256": None}},
                    })
        self.assertEqual(len(list(self.root.rglob("coverage.json"))), 12)
        counts, _ = self.download(first, first, "1Hour", [reply()])
        hourly = self.partition("1Hour", first)
        self.assertEqual(counts["empty"], 1)
        self.assertEqual(hourly.state_path.name, "2024.coverage.json")
        self.assertEqual(self.coverage("1Hour", first), {"version": 1, "sha256": None, "days": {first: "empty"}})

    def test_daily_integrity_failures_only_requery_the_affected_date(self):
        first, last = "2024-01-02", "2024-01-03"
        bars = {label: raw(f"{label}T14:30:00Z") for label in (first, last)}
        self.download(first, last, "1Min", [reply({"QQQ": list(bars.values())})])
        first_file = self.partition("1Min", first).path
        other_file = self.partition("1Min", last).path
        other_original = other_file.read_bytes()
        other_coverage = self.coverage("1Min", last)["days"][last]
        for problem in ("missing", "corrupted", "checksum mismatch"):
            with self.subTest(problem=problem):
                if problem == "missing":
                    first_file.unlink()
                elif problem == "corrupted":
                    first_file.write_bytes(b"bad JSON")
                else:
                    first_file.write_bytes(first_file.read_bytes() + b"\n")
                counts, get = self.download(first, last, "1Min", [reply({"QQQ": [bars[first]]})])
                get.assert_called_once()
                self.assertEqual(get.call_args.kwargs["params"]["end"], "2024-01-03T04:59:59.999999+00:00")
                self.assertEqual(counts["covered"], 1)
                self.assertEqual(counts["failed"], 0)
                self.assertEqual(self.coverage("1Min", first)["days"], {
                    first: {"status": "bars", "sha256": tool.digest(first_file.read_bytes())}, last: other_coverage,
                })
                self.assertEqual(other_file.read_bytes(), other_original)

    def test_minute_empty_entry_requires_daily_file_to_be_absent(self):
        label = "2024-01-02"
        self.download(label, label, "1Min", [reply()])
        partition = self.partition("1Min", label)
        provider_bar = raw(f"{label}T14:30:00Z")
        _, bar = tool.source_bar(provider_bar, partition.frame)
        partition.path.write_bytes(tool.encoded([bar]))
        counts, get = self.download(label, label, "1Min", [reply({"QQQ": [provider_bar]})])
        get.assert_called_once()
        self.assertEqual(counts["duplicates"], 1)
        self.assertEqual(self.coverage("1Min", label)["days"][label], {
            "status": "bars", "sha256": tool.digest(partition.path.read_bytes()),
        })

    def test_minute_publication_failure_and_corrupted_index_recovery(self):
        first, last = "2024-01-02", "2024-01-03"
        first_bar, last_bar = (raw(f"{label}T14:30:00Z") for label in (first, last))
        first_part, last_part = (self.partition("1Min", label) for label in (first, last))
        replace_file = tool.os.replace

        def fail_data(source, target):
            if target == first_part.path:
                raise PermissionError("data replacement failed")
            replace_file(source, target)

        with patch.object(tool.os, "replace", side_effect=fail_data):
            counts, _ = self.download(first, last, "1Min", [reply({"QQQ": [first_bar, last_bar]})])
        self.assertEqual(counts["failed"], 1)
        self.assertFalse(first_part.path.exists())
        self.assertEqual(set(self.coverage("1Min", first)["days"]), {last})
        self.assertFalse(list(first_part.path.parent.glob("*.tmp")))
        last_original = last_part.path.read_bytes()
        last_part.path.with_suffix(".coverage.json").write_bytes(tool.encoded({
            "version": 1, "sha256": tool.digest(last_original), "days": {last: "bars"},
        }))
        first_part.state_path.write_bytes(b"{invalid")
        counts, _ = self.download(first, last, "1Min", [reply({"QQQ": [first_bar, last_bar]})])
        self.assertEqual(counts["covered"], 0)
        self.assertEqual(counts["duplicates"], 1)
        self.assertEqual(set(self.coverage("1Min", first)["days"]), {first, last})
        self.assertEqual(last_part.path.read_bytes(), last_original)

    def test_minute_mixed_refresh_recovers_after_annual_replace_is_interrupted(self):
        outside, first, last = "2024-01-02", "2024-01-03", "2024-01-04"
        bars = {label: raw(f"{label}T14:30:00Z") for label in (outside, first, last)}
        self.download(outside, last, "1Min", [reply({"QQQ": list(bars.values())})])
        first_part, last_part = (self.partition("1Min", label) for label in (first, last))
        original = first_part.path.read_bytes()
        revised = bars[last] | {"c": 11}
        replace_file = tool.os.replace

        def interrupt_coverage(source, target):
            if target == first_part.state_path and self.bars("1Min", last)[0]["c"] == 11:
                raise OSError("interrupted annual replacement")
            replace_file(source, target)

        with patch.object(tool.os, "replace", side_effect=interrupt_coverage):
            counts, _ = self.download(first, last, "1Min", [reply({"QQQ": [revised]})], force=True)
        self.assertEqual(counts["failed"], 2)
        self.assertEqual(counts["updated"], 1)
        self.assertEqual(first_part.path.read_bytes(), original)
        self.assertEqual(self.bars("1Min", last)[0]["c"], 11)
        self.assertFalse(list(first_part.path.parent.glob("*.tmp")))
        days = self.coverage("1Min", first)["days"]
        self.assertNotIn(first, days)
        self.assertNotEqual(days[last]["sha256"], tool.digest(last_part.path.read_bytes()))
        counts, get = self.download(outside, last, "1Min", [reply({"QQQ": [bars[first], revised]})])
        get.assert_called_once()
        self.assertEqual(get.call_args.kwargs["params"]["start"], "2024-01-03T05:00:00+00:00")
        self.assertEqual(counts["covered"], 1)
        self.assertEqual(counts["failed"], 0)
        self.assertEqual(first_part.path.read_bytes(), original)

    def test_minute_force_http_failure_is_retryable(self):
        label = "2024-01-02"
        bar = raw(f"{label}T14:30:00Z")
        self.download(label, label, "1Min", [reply({"QQQ": [bar]})])
        counts, _ = self.download(label, label, "1Min", [reply(code=400)], force=True)
        self.assertEqual(counts["failed"], 1)
        self.assertEqual(self.bars("1Min", label)[0]["c"], bar["c"])
        self.assertEqual(self.coverage("1Min", label)["days"], {})
        counts, get = self.download(label, label, "1Min", [reply({"QQQ": [bar]})])
        get.assert_called_once()
        self.assertEqual(counts["duplicates"], 1)

    def test_legacy_coverage_import_validates_daily_files_and_preserves_them(self):
        first, conflict, empty, stale = "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"
        bars = {label: raw(f"{label}T14:30:00Z") for label in (first, conflict, stale)}
        self.download(first, stale, "1Min", [reply({"QQQ": list(bars.values())})])
        state_path = self.partition("1Min", first).state_path
        state_path.unlink()
        market_data = {self.partition("1Min", label).path: self.partition("1Min", label).path.read_bytes()
                       for label in bars}
        legacy = {}
        for label, status in ((first, "bars"), (conflict, "empty"), (empty, "empty"), (stale, "bars")):
            data_path = self.partition("1Min", label).path
            checksum = "obsolete" if label == stale else tool.digest(market_data.get(data_path))
            path = data_path.with_suffix(".coverage.json")
            legacy[path] = tool.encoded({"version": 1, "sha256": checksum, "days": {label: status}})
            path.write_bytes(legacy[path])

        counts, get = self.download(first, conflict, "1Min", [reply()])
        get.assert_called_once()
        self.assertEqual(counts["covered"], 1)
        self.assertEqual(counts["failed"], 1)
        self.assertEqual(set(self.coverage("1Min", first)["days"]), {first, empty})
        self.assertEqual(market_data, {path: path.read_bytes() for path in market_data})
        self.assertEqual(legacy, {path: path.read_bytes() for path in legacy})

        counts, get = self.download(conflict, stale, "1Min", [
            reply({"QQQ": [bars[conflict]]}), reply({"QQQ": [bars[stale]]}),
        ])
        self.assertEqual(get.call_count, 2)
        self.assertEqual(counts["covered"], 1)
        self.assertEqual(counts["duplicates"], 2)
        annual_original = state_path.read_bytes()
        counts, get = self.download(first, stale, "1Min")
        get.assert_not_called()
        self.assertEqual(counts["covered"], 4)
        self.assertEqual(state_path.read_bytes(), annual_original)

        # A valid old sidecar cannot make an explicitly unresolved date covered again.
        counts, _ = self.download(first, first, "1Min", [reply()], force=True)
        self.assertEqual(counts["failed"], 1)
        counts, get = self.download(first, first, "1Min", [reply({"QQQ": [bars[first]]})])
        get.assert_called_once()
        self.assertEqual(counts["duplicates"], 1)
        self.assertEqual(legacy, {path: path.read_bytes() for path in legacy})

    def test_minute_sessions_dst_sort_deduplicate_and_incremental(self):
        before = raw("2024-03-08T08:59:00Z")
        opened = raw("2024-03-08T09:00:00Z")
        last = raw("2024-03-09T00:59:00Z")
        closed = raw("2024-03-09T01:00:00Z")
        monday = raw("2024-03-11T08:00:00Z")
        count, _ = self.download("2024-03-08", "2024-03-11", "1Min", [
            reply({"QQQ": [closed, last, opened, before, opened, monday]}),
        ])
        self.assertEqual(count["created"], 2)
        self.assertEqual(count["duplicates"], 1)
        self.assertEqual(count["empty"], 2)
        bars = self.bars("1Min", "2024-03-08")
        self.assertEqual([bar["t"] for bar in bars], ["04:00", "19:59"])
        self.assertEqual(set(bars[0]), set(tool.FIELDS))
        self.assertEqual(bars[0]["c"], opened["c"])
        self.assertEqual(self.bars("1Min", "2024-03-11")[0]["t"], "04:00")
        self.assertFalse(self.partition("1Min", "2024-03-09").path.exists())
        count, get = self.download("2024-03-08", "2024-03-11", "1Min")
        self.assertEqual(count["covered"], 4)
        self.assertEqual(count["skipped"], 2)
        get.assert_not_called()
        self.feed = "iex"
        count, _ = self.download("2024-03-08", "2024-03-08", "1Min", [reply({"QQQ": [opened]})])
        self.assertEqual(count["created"], 1)
        self.assertIn("iex", self.partition("1Min", "2024-03-08").path.parts)

    def test_incremental_batch_keeps_each_symbol_coverage_separate(self):
        first = raw("2024-01-02T14:30:00Z")
        second = raw("2024-01-03T14:30:00Z", 11)
        self.download("2024-01-02", "2024-01-02", "1Min", [reply({"QQQ": [first]})])
        counts, get = self.download("2024-01-02", "2024-01-03", "1Min", [
            reply({"QQQ": [second]}), reply({"TQQQ": [first, second]}),
        ], symbols=("QQQ", "TQQQ"))
        self.assertEqual(counts["covered"], 1)
        self.assertEqual(counts["created"], 3)
        self.assertEqual([call.kwargs["params"]["symbols"] for call in get.call_args_list], ["QQQ", "TQQQ"])
        self.assertEqual(self.bars("1Min", "2024-01-03", "TQQQ")[0]["c"], 11)
        counts, get = self.download("2024-01-03", "2024-01-03", "1Min", [
            reply({"QQQ": [second]}, "next"), reply({"TQQQ": [second | {"c": 10}]}),
        ], force=True, symbols=("QQQ", "TQQQ"))
        self.assertEqual(counts["updated"], 1)
        self.assertEqual(get.call_args.kwargs["params"]["symbols"], "QQQ,TQQQ")
        self.assertEqual(self.bars("1Min", "2024-01-03", "TQQQ")[0]["c"], 10)

    def test_yearly_gaps_merge_and_empty_force_preserves_file(self):
        start = raw("2024-01-02T05:00:00Z")
        gap = raw("2024-01-03T05:00:00Z")
        end = raw("2024-01-04T05:00:00Z")
        for date_value, bar in (("2024-01-02", start), ("2024-01-04", end)):
            count, _ = self.download(date_value, date_value, "1Day", [reply({"QQQ": [bar]})])
            self.assertEqual(count["failed"], 0)
        count, get = self.download("2024-01-02", "2024-01-04", "1Day", [reply({"QQQ": [gap]})])
        self.assertEqual(count["covered"], 2)
        self.assertTrue(get.call_args.kwargs["params"]["start"].startswith("2024-01-03"))
        partition = self.partition("1Day", "2024-01-02")
        self.assertEqual(len(self.bars("1Day", "2024-01-02")), 3)
        original = partition.path.read_bytes()
        count, _ = self.download("2024-01-03", "2024-01-03", "1Day", [reply()], force=True)
        self.assertEqual(count["failed"], 1)
        self.assertEqual(count["empty"], 0)
        self.assertEqual(partition.path.read_bytes(), original)
        partition.load()
        self.assertEqual(partition.coverage, {"2024-01-02": "bars", "2024-01-04": "bars"})
        count, _ = self.download("2024-01-02", "2024-01-04", "1Day", [reply()], force=True)
        self.assertEqual(count["failed"], 3)
        self.assertEqual(count["removed"], 0)
        self.assertEqual(partition.path.read_bytes(), original)
        count, get = self.download("2024-01-02", "2024-01-04", "1Day", [reply({"QQQ": [start, gap, end]})])
        get.assert_called_once()
        self.assertEqual(count["duplicates"], 3)

    def test_incremental_empty_with_existing_bars_and_untrusted_coverage(self):
        date_value = "2024-01-02"
        bar = raw("2024-01-02T05:00:00Z")
        self.download(date_value, date_value, "1Day", [reply({"QQQ": [bar]})])
        partition = self.partition("1Day", date_value)
        original = partition.path.read_bytes()
        for scenario in ("missing", "wrong checksum", "legacy empty with stored bars"):
            with self.subTest(scenario=scenario):
                if scenario == "missing":
                    partition.state_path.unlink()
                else:
                    checksum = "stale" if scenario == "wrong checksum" else tool.digest(original)
                    partition.state_path.write_bytes(tool.encoded({
                        "version": 1, "sha256": checksum, "days": {date_value: "empty"},
                    }))
                count, get = self.download(date_value, date_value, "1Day", [reply()])
                get.assert_called_once()
                self.assertEqual(count["failed"], 1)
                self.assertEqual(count["empty"], 0)
                self.assertEqual(partition.path.read_bytes(), original)
                state = tool.json.loads(partition.state_path.read_bytes())
                self.assertEqual(state["sha256"], tool.digest(original))
                self.assertNotIn(date_value, state["days"])
        count, get = self.download(date_value, date_value, "1Day", [reply({"QQQ": [bar]})])
        get.assert_called_once()
        self.assertEqual(count["duplicates"], 1)
        partition.load()
        self.assertEqual(partition.coverage, {date_value: "bars"})

    def test_daily_empty_force_reports_incomplete_and_can_retry(self):
        date_value = "2024-01-02"
        bar = raw("2024-01-02T14:30:00Z")
        self.download(date_value, date_value, "1Min", [reply({"QQQ": [bar]})])
        partition = self.partition("1Min", date_value)
        original = partition.path.read_bytes()
        config = tool.Config(self.root, "test-key", "test-secret")
        argv = ["--symbols", "QQQ", "--start", date_value, "--end", date_value, "--force"]
        with patch.object(tool, "load_config", return_value=config), patch.object(tool.requests, "Session") as factory, \
                contextlib.redirect_stdout(io.StringIO()) as stdout, contextlib.redirect_stderr(io.StringIO()) as stderr:
            factory.return_value.__enter__.return_value.get.return_value = reply()
            self.assertEqual(tool.main(argv), 1)
        self.assertIn("Status: incomplete", stdout.getvalue())
        self.assertIn("Unexpected empty response for QQQ on 2024-01-02", stderr.getvalue())
        self.assertEqual(partition.path.read_bytes(), original)
        partition.load()
        self.assertNotIn(date_value, partition.coverage)
        count, get = self.download(date_value, date_value, "1Min", [reply({"QQQ": [bar]})])
        get.assert_called_once()
        self.assertEqual(count["failed"], 0)

    def test_mixed_force_refresh_replaces_only_nonempty_dates(self):
        first, last, empty_date = "2024-01-02", "2024-01-04", "2024-01-05"
        second = "2024-01-03"
        bars = {label: raw(f"{label}T05:00:00Z") for label in (first, second, last)}
        self.download(first, last, "1Day", [reply({"QQQ": list(bars.values())})])

        revised = bars[last] | {"c": 11}
        count, _ = self.download(second, empty_date, "1Day", [reply({"QQQ": [revised]})], force=True)
        self.assertEqual(count["updated"], 1)
        self.assertEqual(count["failed"], 1)
        self.assertEqual(count["empty"], 1)
        persisted = self.bars("1Day", first)
        self.assertEqual([bar["t"] for bar in persisted], [first, second, last])
        self.assertEqual([bar["c"] for bar in persisted], [bars[first]["c"], bars[second]["c"], 11])
        partition = self.partition("1Day", first)
        partition.load()
        self.assertEqual(partition.coverage, {first: "bars", last: "bars", empty_date: "empty"})

        count, get = self.download(first, empty_date, "1Day", [reply({"QQQ": [bars[second]]})])
        get.assert_called_once()
        params = get.call_args.kwargs["params"]
        self.assertEqual(params["start"], "2024-01-03T05:00:00+00:00")
        self.assertEqual(params["end"], "2024-01-04T04:59:59.999999+00:00")
        self.assertEqual(count["covered"], 3)
        self.assertEqual(count["failed"], 0)

    def test_empty_force_preserves_weekly_bar_by_its_native_label(self):
        label, week_end = "2024-01-01", "2024-01-07"
        bar = raw("2024-01-01T05:00:00Z")
        self.download(label, week_end, "1Week", [reply({"QQQ": [bar]})])
        count, _ = self.download(label, week_end, "1Week", [reply()], force=True)
        self.assertEqual(count["failed"], 1)
        self.assertEqual(count["empty"], 6)
        self.assertEqual(self.bars("1Week", label)[0]["t"], label)
        count, get = self.download(label, week_end, "1Week", [reply({"QQQ": [bar]})])
        get.assert_called_once()
        self.assertEqual(count["covered"], 6)
        self.assertEqual(count["duplicates"], 1)

    def test_week_month_year_boundaries_and_date_selection(self):
        self.download("2024-12-31", "2025-01-03", "1Week", [
            reply({"QQQ": [raw("2024-12-30T05:00:00Z")]}),
            reply({"QQQ": [raw("2024-12-30T05:00:00Z")]}),
        ])
        self.assertFalse(self.partition("1Week", "2024-12-31").path.exists())
        count, get = self.download("2024-12-30", "2024-12-30", "1Week", [
            reply({"QQQ": [raw("2024-12-30T05:00:00Z")]}),
        ])
        self.assertEqual(count["created"], 1)
        self.assertIn("2025-01-06T04:59", get.call_args.kwargs["params"]["end"])
        self.assertFalse(self.partition("1Week", "2025-01-01").path.exists())
        count, get = self.download("2024-03-01", "2024-03-02", "2Month", [
            reply({"QQQ": [raw("2024-03-01T05:00:00Z")]}),
        ])
        self.assertEqual(count["created"], 1)
        self.assertIn("2024-05-01T03:59", get.call_args.kwargs["params"]["end"])
        self.assertEqual(self.bars("2Month", "2024-03-01")[0]["t"], "2024-03-01")

    def test_hour_native_label_and_padding_without_extra_day(self):
        count, get = self.download("2024-12-31", "2024-12-31", "4Hour", [reply({"QQQ": [
            raw("2024-12-31T08:00:00Z"), raw("2025-01-01T05:00:00Z"),
        ]})])
        self.assertEqual(count["created"], 1)
        self.assertIn("2025-01-01T08:59", get.call_args.kwargs["params"]["end"])
        self.assertEqual(self.bars("4Hour", "2024-12-31")[0]["t"], "2024-12-31T03:00")
        self.assertFalse(self.partition("4Hour", "2025-01-01").path.exists())

    def test_deferred_periods_and_unsupported_history(self):
        for frame, date_value, count in (("1Min", "2025-07-15", "deferred"), ("1Week", "2025-07-14", "deferred"),
                                         ("1Month", "2025-07-01", "deferred"), ("1Day", "2015-12-31", "unavailable")):
            counts, get = self.download(date_value, date_value, frame)
            self.assertEqual(counts[count], 1)
            self.assertFalse(self.partition(frame, date_value).state_path.exists())
            get.assert_not_called()
        self.now = datetime(2025, 7, 15, 4, 10, tzinfo=tool.UTC)
        counts, get = self.download("2025-07-14", "2025-07-14", "1Day")
        self.assertEqual(counts["deferred"], 1)
        get.assert_not_called()

    def test_download_failures_and_source_conflicts_preserve_original(self):
        stamp = "2024-01-02T05:00:00Z"
        partition = self.partition("1Day", "2024-01-02")
        self.download("2024-01-02", "2024-01-02", "1Day", [reply({"QQQ": [raw(stamp)]})])
        original, state = partition.path.read_bytes(), partition.state_path.read_bytes()
        for pages in ([reply({"QQQ": [raw(stamp)]}, "next"), reply(code=400)],
                      [reply({"QQQ": [raw(stamp), raw(stamp, 11)]})],
                      [reply({"QQQ": [raw(stamp) | {"v": True}]})]):
            counts, _ = self.download("2024-01-02", "2024-01-02", "1Day", pages, force=True)
            self.assertEqual(counts["failed"], 1)
            self.assertEqual(partition.path.read_bytes(), original)
            self.assertEqual(partition.state_path.read_bytes(), state)
        partition.state_path.unlink()
        counts, _ = self.download("2024-01-02", "2024-01-02", "1Day", [reply({"QQQ": [raw(stamp, 11)]})])
        self.assertEqual(counts["failed"], 1)
        self.assertEqual(partition.path.read_bytes(), original)

    def test_failed_replace_and_metadata_recovery(self):
        stamp = "2024-01-02T05:00:00Z"
        partition = self.partition("1Day", "2024-01-02")
        self.download("2024-01-02", "2024-01-02", "1Day", [reply({"QQQ": [raw(stamp)]})])
        original = partition.path.read_bytes()
        with patch.object(tool.os, "replace", side_effect=PermissionError):
            counts, _ = self.download("2024-01-02", "2024-01-02", "1Day", [reply({"QQQ": [raw(stamp, 11)]})], force=True)
        self.assertEqual(counts["failed"], 1)
        self.assertEqual(partition.path.read_bytes(), original)
        self.assertFalse(list(partition.path.parent.glob("*.tmp")))

        def fail_state(target, contents):
            if target == partition.state_path:
                raise OSError("interrupted before publishing coverage")
            atomic_write(target, contents)

        atomic_write = tool.atomic_write
        with patch.object(tool, "atomic_write", side_effect=fail_state):
            counts, _ = self.download("2024-01-02", "2024-01-02", "1Day", [reply({"QQQ": [raw(stamp, 11)]})], force=True)
        self.assertEqual(counts["failed"], 1)
        self.assertEqual(self.bars("1Day", "2024-01-02")[0]["c"], 11)
        counts, get = self.download("2024-01-02", "2024-01-02", "1Day", [reply({"QQQ": [raw(stamp, 11)]})])
        get.assert_called_once()
        self.assertEqual(counts["duplicates"], 1)
        counts, get = self.download("2024-01-02", "2024-01-02", "1Day")
        get.assert_not_called()
        self.assertEqual(counts["covered"], 1)

    def test_interrupted_mixed_refresh_cannot_reuse_stale_coverage(self):
        first, last = "2024-01-02", "2024-01-03"
        old = raw(f"{first}T05:00:00Z")
        other = raw(f"{last}T05:00:00Z")
        revised = other | {"c": 11}
        self.download(first, last, "1Day", [reply({"QQQ": [old, other]})])
        partition = self.partition("1Day", first)
        original_state = partition.state_path.read_bytes()
        atomic_write = tool.atomic_write

        def interrupt_coverage(target, contents):
            if target == partition.state_path:
                raise OSError("interrupted before publishing coverage")
            atomic_write(target, contents)

        with patch.object(tool, "atomic_write", side_effect=interrupt_coverage):
            count, _ = self.download(first, last, "1Day", [reply({"QQQ": [revised]})], force=True)
        self.assertEqual(count["failed"], 2)
        self.assertEqual(partition.state_path.read_bytes(), original_state)
        self.assertEqual([bar["c"] for bar in self.bars("1Day", first)], [old["c"], 11])
        partition.load()
        self.assertEqual(partition.coverage, {})

        count, get = self.download(first, last, "1Day", [reply({"QQQ": [revised]})])
        get.assert_called_once()
        self.assertEqual(count["failed"], 1)
        self.assertEqual(count["covered"], 0)
        partition.load()
        self.assertEqual(partition.coverage, {last: "bars"})
        count, get = self.download(first, last, "1Day", [reply({"QQQ": [old]})])
        get.assert_called_once()
        self.assertEqual(count["failed"], 0)
        self.assertEqual(count["covered"], 1)

    def test_daily_corruption_can_be_retrieved_and_yearly_corruption_is_preserved(self):
        for frame in ("1Min", "1Day"):
            partition = self.partition(frame, "2024-01-02")
            partition.path.parent.mkdir(parents=True, exist_ok=True)
            partition.path.write_bytes(b"invalid")
        counts, _ = self.download("2024-01-02", "2024-01-02", "1Min", [reply({"QQQ": [raw("2024-01-02T14:30:00Z")]})])
        self.assertEqual(counts["updated"], 1)
        self.assertEqual(self.bars("1Min", "2024-01-02")[0]["t"], "09:30")
        counts, get = self.download("2024-01-02", "2024-01-02", "1Day")
        get.assert_not_called()
        self.assertEqual(counts["failed"], 1)
        self.assertEqual(self.partition("1Day", "2024-01-02").path.read_bytes(), b"invalid")

    def test_invalid_source_and_storage_records(self):
        stamp = "2024-01-02T05:00:00Z"
        for extra in ({"h": 8}, {"l": 11}, {"o": 0}, {"c": Decimal("Infinity")}, {"o": True}, {"v": -1},
                      {"v": Decimal("2.0")}, {"t": "2024-01-02T05:00:00.000000001Z"}, {"t": "2024-01-02T05:00:00"}):
            with self.subTest(extra=extra), self.assertRaises(tool.DownloadError):
                tool.source_bar(raw(stamp) | extra, tool.parse_frame("1Day"))
        _, valid = tool.source_bar(raw(stamp), tool.parse_frame("1Day"))
        for bars in ([valid, valid], [valid | {"t": "2025-01-01"}], [valid | {"extra": 0}],
                     [valid | {"t": "2024-01-03"}, valid]):
            with self.subTest(bars=bars), self.assertRaises(tool.DownloadError):
                tool.validate_file(bars, tool.parse_frame("1Day"), 2024)

    def test_main_returns_incomplete_and_blocks_concurrent_writers(self):
        config = tool.Config(self.root, "test-key", "test-secret")
        argv = ["--symbols", "QQQ", "--start", "3000-01-01", "--end", "3000-01-01"]
        with patch.object(tool, "load_config", return_value=config), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as stderr:
            self.assertEqual(tool.main(argv), 1)
            with tool.FileLock(self.root / ".marketfetch.lock"):
                self.assertEqual(tool.main(argv), 1)
        self.assertIn("Another downloader holds the lock", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
