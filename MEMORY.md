# MarketFetch Project Memory

## Project Overview

MarketFetch acquires financial market data and stores it for downstream use. Its scope ends at data acquisition and storage.

## Project-Level Decisions

- Tools run independently from the local command line and preserve the original data values and meaning.
- Local credentials and configurable directory paths belong in the root `.env`. Track the example configuration and keep credentials and downloaded data out of Git.

## Current Status

The first standalone historical market data downloader is implemented, has passed 21 automated tests, and completed a verified run on the configured data share. Usage is documented in its dedicated README. The root `CLAUDE.md` imports `AGENTS.md` for Claude Code.

## Pending Tasks

- No pending implementation tasks.

## Open Issues

- The README records that a repository license has yet to be selected.
- The workspace sandbox cannot see the configured data share. The authorized run and verification used access outside the sandbox.

## Latest Session Handoff

- Completed the requested five-day historical download. Read-back validation confirmed 10,695 bars in 12 files and three symbol-dates with no returned bars.
- Re-ran the full suite before committing the downloader. All 21 tests passed.
