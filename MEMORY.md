# MarketFetch Project Memory

## Project Overview

MarketFetch acquires financial market data and stores it for downstream use. Its scope ends at data acquisition and storage.

## Project-Level Decisions

- Tools run independently from the local command line and preserve the original data values and meaning.
- Local credentials and configurable directory paths belong in the root `.env`. Track the example configuration and keep credentials and downloaded data out of Git.

## Current Status

The first standalone historical market data downloader has completed a verified run on the configured data share. Production coverage consolidation is complete. Usage is documented in the dedicated README. The root `CLAUDE.md` imports `AGENTS.md` for Claude Code.

## Pending Tasks

- No pending implementation tasks.

## Open Issues

- The README records that a repository license has yet to be selected.
- The workspace sandbox cannot see the configured data share. The authorized run and verification used access outside the sandbox.

## Latest Session Handoff

- Added home directory expansion for DATA_ROOT_DIR and regression coverage. 34 tests passed and one Windows-only test was skipped.
