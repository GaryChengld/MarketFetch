# MarketFetch

**A lightweight, provider-agnostic market data acquisition service.**

MarketFetch is an independent project for retrieving and storing raw financial market data from multiple external providers, such as [Alpaca](https://alpaca.markets/). Its responsibility is deliberately narrow: **fetch data and preserve it for downstream consumers**.

> **Project status:** Early development. The capabilities below describe the intended scope, not features that are already implemented.

## Goals

- Connect to multiple market data providers through replaceable provider integrations.
- Download historical market data for selected symbols and time ranges.
- Support incremental retrieval to fetch newly available data without unnecessarily repeating prior downloads.
- Support reliable acquisition with appropriate handling of provider errors, rate limits, retries, and interruptions.
- Store retrieved data so other applications can access it without repeatedly calling external providers.
- Keep provider-specific acquisition logic separate from downstream applications.

Live market data subscriptions may be considered in a future phase.

## Scope

| In scope | Out of scope |
| --- | --- |
| Provider API integrations | Technical indicators and signals |
| Historical data retrieval | Data cleaning, enrichment, or transformation |
| Incremental downloads | Quantitative analysis or strategy evaluation |
| Request scheduling and retry handling | Backtesting and trade execution |
| Raw data persistence | Trading dashboards and reporting |
| Acquisition status and operational logging | Investment recommendations |

**Raw-data principle:** MarketFetch aims to retain provider-delivered market data without applying analytical or business transformations. Any minimal metadata needed to identify the source, retrieval time, symbol, or request may be stored separately.

## Conceptual architecture

```text
   External Market Data Providers
    Alpaca  |  Other Providers
                |
                v
       Provider Integrations
                |
                v
        MarketFetch Service
       - Historical retrieval
       - Incremental fetching
       - Scheduling and retries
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

- [ ] Define the provider interface and acquisition request model.
- [ ] Implement an Alpaca market data integration.
- [ ] Add historical data download support.
- [ ] Add configurable raw data persistence.
- [ ] Implement incremental retrieval and download progress tracking.
- [ ] Add rate-limit handling, retry policies, and operational logging.
- [ ] Introduce additional data providers.
- [ ] Evaluate real-time market data subscription support.

The implementation language, deployment model, supported asset classes, storage formats, and public interfaces are not yet finalized.

## Getting started

MarketFetch is not yet available for installation or execution. Setup instructions, configuration examples, and usage documentation will be added as the implementation takes shape.

## Data provider credentials

External providers may require API credentials and impose usage, licensing, rate-limit, and redistribution restrictions. Credentials must not be committed to the repository. Users are responsible for complying with each provider's terms and applicable market data agreements.

## Contributing

Suggestions, bug reports, and design discussions are welcome through [GitHub Issues](https://github.com/GaryChengld/MarketFetch/issues). As the implementation develops, contribution and development instructions will be documented here.

## License

No license has been selected yet. Until a license is added, the repository's contents are **not automatically licensed for reuse or redistribution**.
