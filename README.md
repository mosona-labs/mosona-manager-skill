# mosona-manager-skill

An AI Agent Skill and zero-dependency Python 3 CLI for operating [Mosona Manager](https://github.com/mosona-labs/mosona-manager) via its Automation API (`/api/v1/automation`).

## Structure

- [SKILL.md](./SKILL.md) — Agent skill instructions and command cheatsheet.
- [scripts/mosona_cli.py](./scripts/mosona_cli.py) — Standalone Python 3 CLI covering every Automation API endpoint.
- [references/api-reference.md](./references/api-reference.md) — Full endpoint, scope, parameter, and alert configuration reference.
- [tests/test_mosona_cli.py](./tests/test_mosona_cli.py) — Unit tests for all CLI subcommands and API contracts.

## Install Skill

```
npx skills add mosona-labs/mosona-manager-skill
```

## Quick Start

```bash
export MOSONA_URL="https://mosona.example.com"
export MOSONA_API_KEY="msk_your_api_key_here"

# Check Hub connectivity
python3 scripts/mosona_cli.py ping

# List all servers (auto-paginating)
python3 scripts/mosona_cli.py server list --all

# Inspect monitoring metrics
python3 scripts/mosona_cli.py monitor list
python3 scripts/mosona_cli.py monitor chart 42 --time-frame 24h

# List categories and alerts
python3 scripts/mosona_cli.py category list
python3 scripts/mosona_cli.py alert list
```

## Run Tests

```bash
python3 -m unittest discover -s tests -v
```
