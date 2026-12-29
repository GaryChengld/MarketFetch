# MarketFetch

**A lightweight, multi-provider collection of command-line tools for market data acquisition.**

MarketFetch is an independent project for retrieving and storing raw financial market data from multiple external providers, such as [Alpaca](https://alpaca.markets/). Its responsibility is deliberately narrow: **fetch data and preserve it for downstream consumers**. MarketFetch runs locally from the command line and exits when the requested acquisition completes. It requires no application server, web application, REST API, container deployment, or continuously running background service.

> **Project status:** Early development. The capabilities below describe the intended scope, not features that are already implemented.

## Goals

- Provide independent command-line tools or scripts for different data providers and data types.
- Download historical market data for selected symbols and time ranges.
- Support incremental retrieval to fetch newly available data without unnecessarily repeating prior downloads.
- Support reliable acquisition with appropriate handling of provider errors, rate limits, retries, and interruptions.
- Store retrieved data so other applications can access it without repeatedly calling external providers.
- Keep acquisition logic separate from downstream applications. A shared provider interface or unified CLI is not required.

Downloads are initiated explicitly through individual commands or scripts. Each may define its own arguments, configuration, and execution flow according to the provider and data type. Repeated downloads can optionally be triggered by external scripts or operating-system schedulers.

## Scope

| In scope | Out of scope |
| --- | --- |
| Provider API integrations | Technical indicators and signals |
| Historical data retrieval | Data cleaning, enrichment, or transformation |
| Incremental downloads | Quantitative analysis or strategy evaluation |
| Command-line execution and retry handling | Backtesting and trade execution |
| Raw data persistence | Web applications, REST APIs, dashboards, and reporting |
| Acquisition status and operational logging | Investment recommendations |

**Raw-data principle:** MarketFetch aims to retain provider-delivered market data without applying analytical or business transformations. Any minimal metadata needed to identify the source, retrieval time, symbol, or request may be stored separately.

## Conceptual architecture

```text
   External Market Data Providers
    Alpaca  |  Other Providers
                |
                v
       Independent Downloaders
                |
                v
        MarketFetch Tools    
       - Historical retrieval
       - Incremental fetching
       - Retry handling        
                |
                v
          Raw Data Storage
                |
                v
     Independent Data Consumers
    (e.g., TradeEvo, research tools)
```

MarketFetch is intended to be usable independently of [TradeEvo](https://github.com/GaryChengld/TradeEvo). Data consumers are responsible for their own parsing, processing, analysis, and trading logic.

## Planned development

- [ ] Identify required datasets and define the corresponding downloader commands or scripts.
- [ ] Implement an Alpaca market data integration.
- [ ] Add historical data download support.
- [ ] Add configurable raw data persistence.
- [ ] Implement incremental retrieval and download progress tracking.
- [ ] Add rate-limit handling, retry policies, and operational logging.
- [ ] Introduce additional data providers.
- [ ] Document CLI commands and configuration examples.

The implementation language, supported asset classes, storage formats, and exact CLI syntax are not yet finalized. No server deployment is required.

## Getting started

MarketFetch is not yet available for execution. Local setup instructions and CLI usage documentation will be added as the implementation takes shape.

Different datasets may use different commands or scripts. There is no requirement for a single executable, shared command syntax, or common provider abstraction. Exact commands and arguments will be documented individually as each downloader is implemented.

Each downloader is intended to run on demand from a terminal or script, retrieve the requested data, save it locally or to a configured storage path, and exit with an appropriate status code.

## Environment configuration

All API keys, API secrets, and configurable local directory paths must be defined in a `.env` file at the repository root. Each downloader reads its required settings from this file; credentials and environment-specific directory paths must not be hardcoded in source code.

Copy the tracked `.env.example` template to `.env` and fill in the required values locally. For example:

```bash
cp .env.example .env
```

On Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

The real `.env` file must never be committed or uploaded to GitHub. `.gitignore` excludes local environment files while allowing `.env.example` to be tracked. The example file must contain only placeholders and non-sensitive example paths. Add new configuration variables to the template as downloaders are introduced.

## Data provider credentials

External providers may require API credentials and impose usage, licensing, rate-limit, and redistribution restrictions. Credentials must not be committed to the repository. Users are responsible for complying with each provider's terms and applicable market data agreements.

## Contributing

Suggestions, bug reports, and design discussions are welcome through [GitHub Issues](https://github.com/GaryChengld/MarketFetch/issues). As the implementation develops, contribution and development instructions will be documented here.

## License

No license has been selected yet. Until a license is added, the repository's contents are **not automatically licensed for reuse or redistribution**.
