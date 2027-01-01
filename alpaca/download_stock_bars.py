"""Download native historical stock bars from Alpaca Market Data v2."""

import argparse
import hashlib
import os
import re
import sys
import tempfile
import time as clock
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from email.utils import parsedate_to_datetime
from pathlib import Path, PureWindowsPath
from zoneinfo import ZoneInfo

import requests
import simplejson as json
from dotenv import dotenv_values
from filelock import FileLock, Timeout


REPO_ROOT = Path(__file__).resolve().parents[1]
EASTERN = ZoneInfo("America/New_York")
UTC = timezone.utc
DAY = timedelta(days=1)
TICK = timedelta(microseconds=1)
HISTORY_START = date(2016, 1, 1)
ENDPOINT = "https://data.alpaca.markets/v2/stocks/bars"
FIELDS = ("t", "o", "h", "l", "c", "v")
SESSION_OPEN, SESSION_END = time(4), time(20)


class DownloadError(Exception):
    pass


class AccessError(DownloadError):
    pass


@dataclass(frozen=True)
class Config:
    root: Path
    key: str = field(repr=False)
    secret: str = field(repr=False)


def load_config(repo_root=REPO_ROOT):
    env_file = repo_root / ".env"
    if not env_file.is_file():
        raise DownloadError("Create the repository-root .env using .env.example.")
    values = dotenv_values(env_file, interpolate=False, encoding="utf-8-sig")
    for name in ("ALPACA_API_KEY", "ALPACA_API_SECRET", "DATA_ROOT_DIR", "ALPACA_DATA_DIR"):
        if not (values.get(name) or "").strip():
            raise DownloadError(f"Missing {name} in the repository-root .env.")

    root_value = values["DATA_ROOT_DIR"]
    if os.name != "nt" and PureWindowsPath(root_value).drive and not Path(root_value).is_absolute():
        raise DownloadError("A Windows drive or share requires a Windows host.")
    if os.name == "nt" and PureWindowsPath(root_value).anchor and not PureWindowsPath(root_value).is_absolute():
        raise DownloadError("DATA_ROOT_DIR must be absolute or relative to the repository.")
    try:
        root = (repo_root / Path(root_value).expanduser()).resolve()
    except RuntimeError as error:
        raise DownloadError("Cannot resolve DATA_ROOT_DIR home directory.") from error
    subdir = PureWindowsPath(values["ALPACA_DATA_DIR"])
    if subdir.anchor or not subdir.parts or any(not safe_component(part) for part in subdir.parts):
        raise DownloadError("ALPACA_DATA_DIR must be a safe relative subdirectory of DATA_ROOT_DIR.")
    target = root.joinpath(*subdir.parts).resolve()
    if not target.is_relative_to(root) or target == root:
        raise DownloadError("ALPACA_DATA_DIR resolves outside the permitted data subdirectory.")
    if any(path.exists() and not path.is_dir() for path in (target, *target.parents)):
        raise DownloadError("The configured data path contains a file where a directory is required.")
    for name in ("ALPACA_API_KEY", "ALPACA_API_SECRET"):
        if not re.fullmatch(r"[\x21-\x7e]+", values[name]):
            raise DownloadError(f"Invalid {name} in the repository-root .env.")
    return Config(target, values["ALPACA_API_KEY"], values["ALPACA_API_SECRET"])


def safe_component(value):
    return (
        value not in ("", ".", "..") and not value.endswith((".", " "))
        and not re.search(r'[<>:"/\\|?*\x00-\x1f]', value)
        and not PureWindowsPath(value).is_reserved()
    )


@dataclass(frozen=True)
class Frame:
    amount: int
    unit: str

    @property
    def api(self):
        return f"{self.amount}{self.unit}"

    @property
    def format(self):
        return {"Min": "%H:%M", "Hour": "%Y-%m-%dT%H:%M"}.get(self.unit, "%Y-%m-%d")

    def native_period(self, day):
        """Return calendar bounds for requesting a complete provider period."""
        if self.unit == "Week":
            first = day - timedelta(days=day.weekday())
            return first, first + timedelta(days=7)
        if self.unit == "Month":
            month = (day.month - 1) // self.amount * self.amount
            years, last_month = divmod(month + self.amount, 12)
            return date(day.year, month + 1, 1), date(day.year + years, last_month + 1, 1)
        return day, day + DAY

    def query_end(self, stop):
        # A multi-hour bar labeled late in the day can extend beyond midnight.
        extra = self.amount if self.unit == "Hour" and self.amount > 1 else 0
        return midnight(stop) + timedelta(hours=extra)


def parse_frame(value):
    match = re.fullmatch(r"([0-9]{1,3})(min|t|hour|h|day|d|week|w|month|m)", value.lower())
    valid = False
    if match:
        amount = int(match[1])
        unit = {"t": "min", "h": "hour", "d": "day", "w": "week", "m": "month"}.get(match[2], match[2])
        valid = amount in {"min": range(1, 60), "hour": range(1, 24), "day": (1,),
                           "week": (1,), "month": (1, 2, 3, 4, 6, 12)}[unit]
    if not valid:
        raise argparse.ArgumentTypeError("unsupported timeframe (use 1–59Min, 1–23Hour, 1Day, 1Week, or 1/2/3/4/6/12Month)")
    return Frame(amount, unit.title())


def parse_date(value):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value and parsed.year < 9999:
            return parsed
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected a calendar date in YYYY-MM-DD format (year below 9999)")


def parse_symbol(value):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.\-]*", value) or not safe_component(value):
        raise argparse.ArgumentTypeError("expected a stock or ETF ticker usable as a directory name")
    return value.upper()


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols", required=True, nargs="+", type=parse_symbol)
    parser.add_argument("--start", required=True, type=parse_date, help="inclusive Eastern calendar date")
    parser.add_argument("--end", required=True, type=parse_date, help="inclusive Eastern calendar date")
    parser.add_argument("--timeframe", type=parse_frame, default="1Min", help="native Alpaca timeframe (default 1Min)")
    parser.add_argument("--feed", choices=("sip", "iex"), default="sip", help="market data feed (default sip)")
    parser.add_argument("--force", action="store_true", help="refresh finalized dates in the requested range")
    args = parser.parse_args(argv)
    if args.start > args.end:
        parser.error("--start must be on or before --end")
    args.symbols = list(dict.fromkeys(args.symbols))
    return args


def midnight(day):
    return datetime.combine(day, time.min, EASTERN).astimezone(UTC)


def dates(first, stop):
    return (first + timedelta(days=offset) for offset in range((stop - first).days))


def query_windows(days, frame):
    start = stop = None
    for first, after in sorted({frame.native_period(day) for day in days}):
        if stop is not None and first > stop:
            yield start, stop
            start = None
        start = first if start is None else start
        stop = max(after, stop) if stop is not None else after
    if start is not None:
        yield start, stop


class AlpacaClient:
    def __init__(self, session, wait=clock.sleep):
        self.session = session
        self.wait = wait
        self.requests = 0
        self.retries = 0
        self.next_request = 0

    def page(self, params):
        for attempt in range(4):
            if self.next_request > clock.time():
                pause = self.next_request - clock.time()
                if pause > 120:
                    raise DownloadError("Alpaca's rate limit has not reset. Retry later.")
                print(f"  Waiting {pause:.1f}s for the Alpaca rate limit to reset")
                self.wait(pause)
            self.next_request = 0
            self.requests += 1
            delay = 2 ** attempt
            try:
                response = self.session.get(ENDPOINT, params=params, timeout=(10, 45), allow_redirects=False)
            except (requests.ConnectionError, requests.Timeout):
                reason = "network error"
            except requests.RequestException:
                raise DownloadError("Unable to make the Alpaca request.") from None
            else:
                code = response.status_code
                if code == 200:
                    if response.headers.get("X-RateLimit-Remaining") == "0":
                        self.next_request = clock.time() + rate_limit_delay(response.headers, 1)
                    try:
                        return json.loads(response.content, use_decimal=True)
                    except (ValueError, UnicodeError):
                        raise DownloadError("Alpaca returned invalid JSON.") from None
                if code in (401, 403):
                    raise AccessError(f"Alpaca HTTP {code}. Check credentials, feed permissions, and subscription limits.")
                if code != 429 and not 500 <= code <= 599:
                    raise DownloadError(f"Alpaca rejected the request (HTTP {code}).")
                reason = f"HTTP {code}"
                if code == 429:
                    delay = rate_limit_delay(response.headers, delay)
            if attempt == 3 or delay > 120:
                raise DownloadError(f"Alpaca request failed ({reason}). Retry later.")
            self.retries += 1
            print(f"  Retrying after {reason} in {delay:g}s")
            self.wait(delay)

    def bars(self, symbols, first, stop, frame, feed):
        params = {"symbols": ",".join(symbols), "timeframe": frame.api, "feed": feed,
                  "adjustment": "raw", "asof": "-", "limit": 10000,
                  "start": midnight(first).isoformat(), "end": (frame.query_end(stop) - TICK).isoformat()}
        seen = set()
        while True:
            page = self.page(params)
            if not isinstance(page, dict) or not {"bars", "next_page_token"} <= page.keys():
                raise DownloadError("Invalid Alpaca bars page.")
            payload = page["bars"] if page["bars"] is not None else {}
            if not isinstance(payload, dict):
                raise DownloadError("Invalid Alpaca bars collection.")
            for symbol, bars in payload.items():
                if symbol not in symbols or not isinstance(bars, list):
                    raise DownloadError("Alpaca returned an unexpected symbol or bars collection.")
                for bar in bars:
                    yield symbol, bar
            token = page["next_page_token"]
            if token is None:
                return
            if not isinstance(token, str) or not token or token in seen:
                raise DownloadError("Invalid or repeated Alpaca page token.")
            seen.add(token)
            params["page_token"] = token


def rate_limit_delay(headers, fallback):
    retry_after = headers.get("Retry-After")
    if retry_after:
        try:
            return max(fallback, int(retry_after))
        except ValueError:
            try:
                return max(fallback, parsedate_to_datetime(retry_after).timestamp() - clock.time())
            except (ValueError, TypeError, OverflowError):
                pass
    try:
        return max(fallback, int(headers["X-RateLimit-Reset"]) - clock.time())
    except (KeyError, ValueError):
        return fallback


def validate_prices(bar):
    prices = [bar[key] for key in ("o", "h", "l", "c")]
    for value in prices:
        valid_type = type(value) is int or (type(value) is Decimal and value.is_finite())
        if not valid_type or value <= 0:
            raise DownloadError("Prices must be finite positive JSON numbers.")
    opening, high, low, closing = prices
    if high < max(opening, low, closing) or low > min(opening, high, closing):
        raise DownloadError("Bar violates OHLC price bounds.")
    if type(bar["v"]) is not int or bar["v"] < 0:
        raise DownloadError("Volume must be a non-negative integer.")


def source_bar(raw, frame):
    if not isinstance(raw, dict) or not all(key in raw for key in FIELDS):
        raise DownloadError("Alpaca bar is missing required fields.")
    value = raw["t"]
    pattern = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:00(?:\.0+)?(?:Z|[+-]\d{2}:\d{2})"
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise DownloadError("Alpaca returned an invalid bar timestamp.")
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(EASTERN)
    except (ValueError, OverflowError):
        raise DownloadError("Alpaca returned an invalid bar timestamp.") from None
    bar = {key: raw[key] for key in FIELDS}
    validate_prices(bar)
    bar["t"] = stamp.strftime(frame.format)
    return stamp, bar


def stored_day(bar, frame, partition):
    return partition if frame.unit == "Min" else date.fromisoformat(bar["t"][:10])


def validate_file(bars, frame, partition):
    if not isinstance(bars, list) or not bars:
        raise DownloadError("Expected a non-empty JSON bar array.")
    previous = ""
    for bar in bars:
        if not isinstance(bar, dict) or set(bar) != set(FIELDS) or not isinstance(bar["t"], str):
            raise DownloadError("Invalid stored bar fields.")
        stamp = bar["t"]
        try:
            parsed = datetime.strptime(stamp, frame.format)
        except ValueError:
            raise DownloadError("Invalid stored timestamp.") from None
        if parsed.strftime(frame.format) != stamp or stamp <= previous:
            raise DownloadError("Stored timestamps must be canonical, unique, and ascending.")
        if frame.unit == "Min" and not SESSION_OPEN <= parsed.time() < SESSION_END:
            raise DownloadError("Stored minute bar is outside the session window.")
        if frame.unit != "Min" and parsed.year != partition:
            raise DownloadError("Stored bar is in the wrong yearly partition.")
        validate_prices(bar)
        previous = stamp


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".marketfetch-", suffix=".tmp", delete=False) as output:
            temp_path = Path(output.name)
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def encoded(value):
    return (json.dumps(value, use_decimal=True, indent=2) + "\n").encode("utf-8")


def digest(data):
    return None if data is None else hashlib.sha256(data).hexdigest()


@dataclass
class Partition:
    path: Path
    key: date | int
    frame: Frame
    existing: list = field(default_factory=list)
    data: bytes | None = None
    coverage: dict = field(default_factory=dict)
    invalid: bool = False

    @property
    def state_path(self):
        if self.frame.unit == "Min":
            return self.path.with_name("coverage.json")
        return self.path.with_suffix(".coverage.json")

    def load_data(self):
        if self.path.is_symlink():
            raise DownloadError("Refusing to update a symlinked data file.")
        try:
            self.data = self.path.read_bytes()
        except FileNotFoundError:
            pass
        if self.data is not None:
            try:
                bars = json.loads(self.data, use_decimal=True)
                validate_file(bars, self.frame, self.key)
                self.existing = bars
            except (DownloadError, ValueError, UnicodeError):
                if self.frame.unit != "Min":
                    raise DownloadError("Invalid yearly file; restore or move it aside before retrying.") from None
                self.invalid = True
                print(f"  Invalid daily file, will retrieve it again: {self.path.name}")

    def daily_entry(self):
        return {"status": "bars" if self.existing else "empty", "sha256": digest(self.data)}

    def load(self, minute_coverage=None):
        if self.frame.unit != "Min" and self.state_path.is_symlink():
            raise DownloadError("Refusing to update a symlinked coverage file.")
        self.load_data()
        if self.invalid:
            return
        if self.frame.unit == "Min":
            index = minute_coverage if minute_coverage is not None else MinuteCoverage.read(self.state_path)
            label = self.key.isoformat()
            entry = self.daily_entry()
            if index is not None and index.days.get(label) == entry:
                self.coverage[label] = entry["status"]
            return
        try:
            state = json.loads(self.state_path.read_bytes())
            if (isinstance(state, dict) and state.get("version") == 1
                    and "sha256" in state and state["sha256"] == digest(self.data)
                    and isinstance(state.get("days"), dict)):
                stored_labels = {stored_day(bar, self.frame, self.key).isoformat() for bar in self.existing}
                self.coverage = {day: status for day, status in state["days"].items()
                                 if status == ("bars" if day in stored_labels else "empty")}
            else:
                print(f"  Coverage does not match {self.path.name}; will query requested dates again.")
        except FileNotFoundError:
            pass
        except (ValueError, UnicodeError):
            print(f"  Invalid coverage for {self.path.name}; will query requested dates again.")

    def publish(self, days, incoming, force):
        incoming_days = {stored_day(bar, self.frame, self.key) for bar in incoming}
        existing_days = {stored_day(bar, self.frame, self.key) for bar in self.existing}
        unresolved = (days & existing_days) - incoming_days
        replace_days = incoming_days if force else set()
        merged = {bar["t"]: bar for bar in self.existing
                  if stored_day(bar, self.frame, self.key) not in replace_days}
        duplicates = 0
        for bar in incoming:
            stamp = bar["t"]
            if stamp in merged:
                if bar != merged[stamp]:
                    raise DownloadError(f"Conflicting stored record at {stamp}; retry with --force to refresh it.")
                duplicates += 1
            merged[stamp] = bar
        bars = [merged[stamp] for stamp in sorted(merged)]
        if bars:
            validate_file(bars, self.frame, self.key)
        new_data = self.data
        if bars == self.existing and not self.invalid:
            action = "unchanged"
        elif not bars:
            self.path.unlink(missing_ok=True)
            new_data = None
            action = "removed"
        else:
            new_data = encoded(bars)
            atomic_write(self.path, new_data)
            action = "created" if self.data is None else "updated"
        stored_days = {stored_day(bar, self.frame, self.key) for bar in bars}
        completed = days - unresolved
        if self.frame.unit == "Min":
            self.existing, self.data = bars, new_data
        else:
            unresolved_labels = {day.isoformat() for day in unresolved}
            coverage = {label: status for label, status in self.coverage.items() if label not in unresolved_labels}
            coverage.update({day.isoformat(): "bars" if day in stored_days else "empty" for day in sorted(completed)})
            atomic_write(self.state_path, encoded({"version": 1, "sha256": digest(new_data), "days": coverage}))
        return action, duplicates, len(completed - stored_days), unresolved


@dataclass
class MinuteCoverage:
    path: Path
    days: dict = field(default_factory=dict)

    @classmethod
    def read(cls, path):
        if path.is_symlink():
            raise DownloadError("Refusing to update a symlinked coverage file.")
        try:
            state = json.loads(path.read_bytes())
            if (isinstance(state, dict) and type(state.get("version")) is int
                    and state["version"] == 1 and isinstance(state.get("days"), dict)):
                return cls(path, state["days"])
        except FileNotFoundError:
            return None
        except (ValueError, UnicodeError):
            pass
        print(f"  Invalid coverage for {path.parent.name}/{path.name}; will query requested dates again.")
        return cls(path)

    @classmethod
    def open(cls, partition):
        index = cls.read(partition.state_path)
        if index is not None:
            return index
        # Bootstrap only when the annual index is absent. A missing entry in an
        # existing index may have been deliberately cleared after a refresh.
        index = cls(partition.state_path)
        imported = {}
        for path in index.path.parent.glob("????-??-??.coverage.json"):
            label = path.name.removesuffix(".coverage.json")
            try:
                day = date.fromisoformat(label)
                if day.year != partition.key.year or label != day.isoformat() or path.is_symlink():
                    continue
                state = json.loads(path.read_bytes())
                if (not isinstance(state, dict) or type(state.get("version")) is not int
                        or state["version"] != 1 or "sha256" not in state):
                    continue
                days = state.get("days")
                if not isinstance(days, dict) or set(days) != {label}:
                    continue
                daily = Partition(path.with_name(f"{label}.json"), day, partition.frame)
                daily.load_data()
                entry = daily.daily_entry()
                if not daily.invalid and entry == {"status": days[label], "sha256": state["sha256"]}:
                    imported[label] = entry
            except (DownloadError, OSError, ValueError, UnicodeError):
                continue
        index.update(imported)
        if imported:
            print(f"  Imported {len(imported)} legacy coverage entries into {index.path.parent.name}/coverage.json.")
        return index

    def update(self, entries, remove=()):
        days = {label: entry for label, entry in self.days.items() if label not in remove}
        days.update(entries)
        if days != self.days:
            atomic_write(self.path, encoded({"version": 1, "days": dict(sorted(days.items()))}))
            self.days = days


def output_partition(root, feed, frame, symbol, day):
    folder = root / feed / frame.api.lower() / symbol
    key = day.year
    if frame.unit == "Min":
        folder = folder / str(day.year)
        key = day
    if not folder.resolve().is_relative_to(root):
        raise DownloadError("A storage directory resolves outside the configured Alpaca directory.")
    return Partition(folder / f"{key}.json", key, frame)


def download_group(client, symbols, pending, frame, feed, counts):
    results = {symbol: defaultdict(dict) for symbol in symbols}
    duplicates = 0
    for first, stop in query_windows(pending, frame):
        print(f"  Query {', '.join(symbols)} {first} through {stop - DAY} ET")
        first_stamp, stop_stamp = midnight(first), frame.query_end(stop)
        for symbol, raw in client.bars(symbols, first, stop, frame, feed):
            stamp, bar = source_bar(raw, frame)
            day = stamp.date()
            if not first_stamp <= stamp < stop_stamp:
                raise DownloadError("Alpaca returned a bar outside the API query bounds.")
            if not first <= day < stop or day not in pending:
                continue
            if frame.unit == "Min" and not SESSION_OPEN <= stamp.time() < SESSION_END:
                continue
            records = results[symbol][day]
            record = (stamp.astimezone(UTC), bar)
            if bar["t"] in records:
                if record != records[bar["t"]]:
                    raise DownloadError(f"Conflicting Alpaca rows for {symbol} at {day} {bar['t']}.")
                duplicates += 1
            records[bar["t"]] = record
            counts["bars"] += 1
    counts["duplicates"] += duplicates
    return results


def plan_batch(args, root, start, eligible, counts, minute_indexes):
    frame = args.timeframe
    assignments = [(day, {day}) for day in sorted(eligible)] if frame.unit == "Min" else [(start, eligible)]
    groups = defaultdict(dict)
    for symbol in args.symbols:
        partitions = []
        pending = set()
        for day, selected in assignments:
            if not selected:
                continue
            try:
                partition = output_partition(root, args.feed, frame, symbol, day)
                if frame.unit == "Min" and symbol not in minute_indexes:
                    minute_indexes[symbol] = MinuteCoverage.open(partition)
                partition.load(minute_indexes.get(symbol))
            except (DownloadError, OSError) as error:
                reason = str(error) if isinstance(error, DownloadError) else type(error).__name__
                print(f"  Failed to read {symbol} partition for {day}: {reason}", file=sys.stderr)
                counts["failed"] += len(selected)
                continue
            missing = {d for d in selected if args.force or d.isoformat() not in partition.coverage}
            counts["covered"] += len(selected - missing)
            if missing:
                partitions.append((partition, missing))
                pending.update(missing)
            elif partition.data is not None:
                counts["skipped"] += 1
        if pending:
            groups[frozenset(pending)][symbol] = partitions
    return groups


def publish_batch(root, symbol, partitions, results, force, counts, minute_index=None):
    updates, failed = {}, set()
    if minute_index is not None:
        unresolved_labels = {p.key.isoformat() for p, _ in partitions if p.existing and not results.get(p.key)}
        # Invalidate prior coverage before other dates in a mixed batch are
        # written. These retained files will still match their old checksums.
        try:
            minute_index.update({}, unresolved_labels)
        except OSError as error:
            counts["failed"] += len(partitions)
            print(f"  Failed to clear unresolved coverage for {symbol}: {type(error).__name__}", file=sys.stderr)
            return
    for partition, selected in partitions:
        incoming = [bar for day in sorted(selected) for _, bar in results.get(day, {}).values()]
        try:
            action, duplicates, empty, unresolved = partition.publish(selected, incoming, force)
        except (DownloadError, OSError) as error:
            reason = str(error) if isinstance(error, DownloadError) else type(error).__name__
            counts["failed"] += len(selected)
            print(f"  Failed to publish {symbol}/{partition.path.name}: {reason}", file=sys.stderr)
            if minute_index is not None:
                failed.add(partition.key.isoformat())
            continue
        if minute_index is not None and not unresolved:
            updates[partition.key.isoformat()] = partition.daily_entry()
        counts["duplicates"] += duplicates
        counts["empty"] += empty
        counts["failed"] += len(unresolved)
        if unresolved:
            labels = ", ".join(day.isoformat() for day in sorted(unresolved))
            print(f"  Unexpected empty response for {symbol} on {labels} ET. "
                  "Kept existing bars and left these dates eligible for retry.", file=sys.stderr)
        if action != "unchanged":
            counts[action] += 1
            print(f"  {action.capitalize()} {partition.path.relative_to(root)}")
    if minute_index is not None:
        try:
            minute_index.update(updates, failed)
        except OSError as error:
            counts["failed"] += len(updates)
            print(f"  Failed to publish annual coverage for {symbol}: {type(error).__name__}", file=sys.stderr)


def acquire(args, root, client, now, counts):
    frame = args.timeframe
    today = now.astimezone(EASTERN).date()
    # Keep the current date and any provider period spanning it eligible for a later run.
    cutoff = now.astimezone(UTC) - timedelta(minutes=15 if args.feed == "sip" else 0)
    requested_stop = args.end + DAY
    start = max(args.start, HISTORY_START)
    counts["unavailable"] += max(0, (min(requested_stop, HISTORY_START) - args.start).days) * len(args.symbols)
    counts["deferred"] += max(0, (requested_stop - max(start, today)).days) * len(args.symbols)
    stop = min(requested_stop, today)
    if counts["unavailable"]:
        print(f"  Unavailable dates before {HISTORY_START} (Alpaca's documented historical start year).")
    if counts["deferred"]:
        print(f"  Deferred current or future dates from {max(start, today)} ET.")

    minute_indexes = {}
    while start < stop:
        batch_stop = min(stop, date(start.year + 1, 1, 1))
        if frame.unit == "Min":
            batch_stop = min(batch_stop, start + timedelta(days=14))
        eligible = set()
        for day in dates(start, batch_stop):
            if frame.query_end(frame.native_period(day)[1]) > cutoff:
                counts["deferred"] += len(args.symbols)
            else:
                eligible.add(day)
        if len(eligible) != (batch_stop - start).days:
            print(f"  Deferred dates with unfinalized periods in {start} through {batch_stop - DAY} ET.")
        groups = plan_batch(args, root, start, eligible, counts, minute_indexes)
        for pending, by_symbol in groups.items():
            symbols = list(by_symbol)
            for offset in range(0, len(symbols), 50):
                batch = symbols[offset:offset + 50]
                try:
                    results = download_group(client, batch, pending, frame, args.feed, counts)
                except DownloadError as error:
                    counts["failed"] += len(batch) * len(pending)
                    if minute_indexes:
                        labels = {day.isoformat() for day in pending}
                        for symbol in batch:
                            try:
                                minute_indexes[symbol].update({}, labels)
                            except OSError as state_error:
                                print(f"  Failed to clear coverage for {symbol}: {type(state_error).__name__}",
                                      file=sys.stderr)
                    if isinstance(error, AccessError):
                        raise
                    print(f"  Acquisition failed for {', '.join(batch)}: {error}", file=sys.stderr)
                    continue
                for symbol in batch:
                    publish_batch(root, symbol, by_symbol[symbol], results[symbol], args.force, counts,
                                  minute_indexes.get(symbol))
        if batch_stop.year != start.year:
            minute_indexes.clear()
        start = batch_stop


def main(argv=None):
    args = arguments(argv)
    counts = Counter()
    try:
        config = load_config()
        config.root.mkdir(parents=True, exist_ok=True)
    except (DownloadError, OSError, ValueError) as error:
        reason = str(error) if isinstance(error, DownloadError) else type(error).__name__
        print(f"Configuration failed: {reason}", file=sys.stderr)
        return 2

    print(f"{', '.join(args.symbols)} | {args.start} through {args.end} ET | {args.timeframe.api} | {args.feed}")
    print(f"Data directory: {config.root}")
    with requests.Session() as session:
        session.headers.update({"APCA-API-KEY-ID": config.key, "APCA-API-SECRET-KEY": config.secret})
        client = AlpacaClient(session)
        try:
            lock_path = config.root / ".marketfetch.lock"
            if lock_path.is_symlink():
                raise DownloadError("Refusing to use a symlinked writer lock.")
            with FileLock(lock_path, timeout=0):
                acquire(args, config.root, client, datetime.now(UTC), counts)
        except (DownloadError, Timeout, OSError, KeyboardInterrupt) as error:
            if isinstance(error, Timeout):
                reason = "Another downloader holds the lock for this data directory."
            elif isinstance(error, DownloadError):
                reason = str(error)
            else:
                reason = type(error).__name__
            counts["aborted"] += 1
            print(f"Acquisition stopped: {reason}", file=sys.stderr)

    incomplete = any(counts[name] for name in ("failed", "aborted", "unavailable", "deferred"))
    print(f"Status: {'incomplete' if incomplete else 'complete'} | "
          f"{client.requests} API requests ({client.retries} retries) | {counts['bars']} bars, "
          f"{counts['duplicates']} identical duplicates | files: {counts['created']} created, "
          f"{counts['updated']} updated, {counts['removed']} removed, {counts['skipped']} skipped | "
          f"symbol-dates: {counts['covered']} already covered, {counts['empty']} queried without bars, "
          f"{counts['failed']} failed, {counts['deferred']} deferred, {counts['unavailable']} unavailable")
    return int(incomplete)


if __name__ == "__main__":
    sys.exit(main())
