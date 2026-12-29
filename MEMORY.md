# MarketFetch Project Memory

## Project Overview

MarketFetch acquires financial market data and stores it for downstream use. Its scope ends at data acquisition and storage.

## Project-Level Decisions

- Tools run independently from the local command line and preserve the original data values and meaning.
- Local credentials and configurable directory paths belong in the root `.env`. Track the example configuration and keep credentials and downloaded data out of Git.

## Current Status

The repository contains a README, `.env.example`, `.gitignore`, and project memory. The root `CLAUDE.md` imports `AGENTS.md` for Claude Code. No acquisition tools are implemented.

## Pending Tasks

- Identify the first dataset and define the corresponding download command when assigned.
- Implement, document, and verify the first downloader in a subsequent task.

## Open Issues

- The first dataset has yet to be selected.
- The README records that a repository license has yet to be selected.

## Latest Session Handoff

- Added the Claude Code project instructions file with an import of `AGENTS.md`.
- Verified the import syntax against the Claude Code documentation and confirmed the target exists in the repository root.
- Acquisition work remains pending. On the next assignment, confirm the first dataset and CLI requirements.
