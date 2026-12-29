# MarketFetch Agent Instructions

## Project Purpose

MarketFetch is a collection of independent command-line tools for acquiring and storing financial market data. Data analysis, indicator calculation, strategy development, backtesting, and trading are outside its scope.

## Development Principles

- Keep implementations simple and maintainable. Avoid premature abstraction and introduce shared components only when necessary.
- Each tool may define its own implementation, CLI, configuration requirements, data schema, and storage structure. A unified CLI, common schema, and generic provider framework are optional.
- Run tools locally from the command line. No web application, application server, or deployment infrastructure is required.
- Store all API keys, secrets, and configurable local directory paths in the repository-root `.env` file. Never commit `.env`, credentials, or downloaded market data. Maintain `.env.example` and `.gitignore`.
- Preserve the original meaning and values of acquired data.
- Document each tool's requirements and usage separately.

## Agent Workflow

At the beginning of each session:

1. Read `AGENTS.md` and `MEMORY.md`.
2. Inspect the current repository state.
3. Read the documentation relevant to the assigned task.
4. Continue the assigned work.

Work independently within the assigned scope and avoid unnecessary approval cycles. Ask the Owner only when a significant decision or unresolved requirement needs clarification. Do not commit or push without Owner authorization.

At the end of each task:

1. Test and verify the changes before reporting completion.
2. Update the relevant documentation.
3. Update `MEMORY.md` with the current project status and remaining work.
4. Report results, limitations, and unresolved issues to the Owner.

## Memory Maintenance

- Keep both files concise and avoid duplicating the README. Record only verified progress.
- Keep provider requirements, schemas, field definitions, storage layouts, and API specifications in separate tool documentation. Do not impose common structures on independent tools.
- Keep credentials and other sensitive information out of project memory.
- Update existing entries, replace the handoff, and remove obsolete information. Keep the workflow simple and avoid session transcripts, formal approval gates, and decision registers.
