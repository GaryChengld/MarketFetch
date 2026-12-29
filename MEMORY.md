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

- Consolidated 2,190 legacy coverage files into six verified annual files and removed the obsolete sidecars. All 1,506 market data paths and checksums matched before and after migration.
- All 34 automated tests and the temporary migration fixtures passed. The production migration made no external API requests.
