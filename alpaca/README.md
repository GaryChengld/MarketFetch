# Alpaca historical stock and ETF bar downloader

This standalone Python command downloads native historical bars through the Alpaca Market Data v2 API. It supports SIP and IEX, writes raw OHLCV to JSON, and resumes using local coverage records.

## Installation and configuration

Use Python 3.10 or later. From the repository root, install the downloader dependencies in your Python environment.

```bash
python -m pip install -r requirements.txt
```

The dependencies are `requests` for HTTPS, `python-dotenv` for configuration, `simplejson` for decimal-preserving JSON, `filelock` for single-writer access, and `tzdata` for Eastern Time on Windows and other systems without an IANA timezone database.

Copy the repository-root `.env.example` to `.env` if you have not already created one. Set `ALPACA_API_KEY`, `ALPACA_API_SECRET`, `DATA_ROOT_DIR`, and `ALPACA_DATA_DIR` there. The command always loads this file relative to its own source directory. It uses the values in that file, without shell variable expansion.

```dotenv
ALPACA_API_KEY=
ALPACA_API_SECRET=
DATA_ROOT_DIR=./data
ALPACA_DATA_DIR=alpaca
```

Relative `DATA_ROOT_DIR` values are resolved against the repository root. On Windows, drive-letter paths with forward slashes also work. `ALPACA_DATA_DIR` is a relative subdirectory under that data root, so this example writes under `<repository>/data/alpaca`. The command creates directories as needed. The configured drive or share must be visible and writable from the process that runs the command.

## Usage

```bash
python alpaca/download_stock_bars.py --symbols QQQ TQQQ SQQQ --start 2024-01-02 --end 2024-01-05
python alpaca/download_stock_bars.py --symbols QQQ --start 2024-01-02 --end 2024-01-05 --timeframe 4Hour --feed iex
python alpaca/download_stock_bars.py --symbols QQQ --start 2024-01-02 --end 2024-01-05 --timeframe 1Day --force
```

`--symbols`, `--start`, and `--end` are required. Use a space-separated list of symbols and two inclusive `YYYY-MM-DD` dates in Eastern Time. `--timeframe` defaults to `1Min`, `--feed` defaults to `sip`, and `--help` shows the command options. Symbols are normalized to uppercase. Tickers that cannot be used as portable directory names, including Windows reserved names, are rejected.

| Native timeframe | Accepted shorthand | File partition |
| --- | --- | --- |
| `1Min` through `59Min` | `1T` through `59T` | Daily |
| `1Hour` through `23Hour` | `1H` through `23H` | Yearly |
| `1Day` | `1D` | Yearly |
| `1Week` | `1W` | Yearly |
| `1Month`, `2Month`, `3Month`, `4Month`, `6Month`, `12Month` | `1M`, `2M`, `3M`, `4M`, `6M`, `12M` | Yearly |

Timeframes are case-insensitive and aliases share the same output directory. The API receives an explicit feed and `adjustment=raw`. Historical ticker mapping is disabled (`asof=-`), so use the ticker active during the dates you need. SIP and IEX have different market coverage. Recent SIP data can require a subscription, and Alpaca advertises US equities history from 2016. The command follows every page token and retries network failures, HTTP 429, and server errors with bounded waits. Check credentials and feed entitlement when HTTP 401 or 403 is reported.

## Sessions, timestamps, and range selection

- Timestamps are converted to `America/New_York` with daylight saving time. Minute-level records use `HH:mm` and retain bars with starts from 04:00 through 19:59 ET. Alpaca determines each bar's contents, so a multi-minute bar beginning before 20:00 may extend past 20:00.
- Hour-level records use `YYYY-MM-DDTHH:mm`. Alpaca's aggregation and start times are preserved, including native starts outside the minute-level filter. Multi-hour queries extend past the final midnight by the selected bar duration, and only bars with labels in the requested dates are kept.
- Daily, weekly, and monthly records use the provider timestamp's Eastern calendar date. Weekly queries cover complete Monday–Sunday windows. Month-based queries cover complete calendar periods aligned from January. Only provider bar dates within the requested dates are kept. For example, if a weekly bar is labeled Monday, a request starting Tuesday of that week excludes it. A bar spanning New Year belongs to the year of its label.
- The current Eastern date, future dates, and dates that require still-open native periods are deferred. SIP requests also allow for the documented 15-minute entitlement delay. For multi-hour bars this can defer part of the prior calendar day's selection until there is enough time for all its bars to close. Run the command again after those periods become eligible.
- Weekends, holidays, early closes, and naturally missing trades require no synthetic bars. An empty response records that Alpaca returned no matching bars for the queried labels. It cannot establish whether a symbol traded or even existed in that period.

Provider references include the [historical stock bars endpoint](https://docs.alpaca.markets/us/reference/stockbars), the [bar aggregation and feed FAQ](https://docs.alpaca.markets/us/docs/market-data-faq), and the [subscription limits](https://docs.alpaca.markets/us/docs/about-market-data-api).

## Storage, incremental downloads, and refreshes

The path begins with `<DATA_ROOT_DIR>/<ALPACA_DATA_DIR>/<feed>/<timeframe>/<SYMBOL>/`. Feed and timeframe directory names are lowercase. These paths show the daily and yearly layouts.

```text
sip/1min/QQQ/2024/2024-01-02.json
iex/4hour/QQQ/2024.json
sip/1day/QQQ/2024.json
```

Each data file is a UTF-8 JSON array in chronological order. Each object has exactly `t` for the timestamp or date, `o`, `h`, `l`, and `c` for numeric prices, and `v` for integer volume. Identical duplicate bars are deduplicated. Conflicting rows and invalid prices, volumes, or timestamps fail the affected update. Empty selections produce coverage metadata only.

Each partition uses a neighboring `.coverage.json` file to record the successfully queried dates, whether they contained a matching bar label, and the data file's checksum. A date is eligible for skipping only when its coverage record matches the validated data file or the recorded absence of a file. Dates without a bar label are normal for weekly and monthly selections. Deferred and failed dates remain eligible. Existing yearly data is merged with missing dates while preserving earlier downloads. Existing data without trustworthy coverage is rechecked.

`--force` re-queries eligible dates and replaces their bars after all pages and validation succeed. Bars outside the refreshed range remain in place. A successful empty refresh removes any previously stored bars for those dates. The data file is removed if that leaves it empty.

Files are written to temporary siblings and atomically replaced before publishing coverage. A lock permits one writer per configured Alpaca data directory. After an interruption, rerun the same command. If the data file was published but coverage was interrupted, the checksum causes the dates to be queried again. The next run can ignore stale temporary files. An invalid daily file is retrieved again. An invalid yearly file is preserved because a partial-year request cannot safely recover its other dates. Restore a valid copy or move the invalid file aside before downloading the full range you need.

Exit status is `0` when all requested dates are covered or successfully queried, `1` for failed, unavailable, or deferred acquisition, and `2` for CLI or configuration errors. Earlier successfully published partitions remain available after a later failure. Use `--force` to refresh a finalized range if the provider issues historical corrections.

## Tests

```bash
python -m unittest discover -s tests -v
```

Tests use synthetic bars, mocked HTTP responses, and temporary directories. They require no Alpaca credentials.
