---
name: mosona-manager
description: >-
  Operate Mosona Manager Hub via its Automation API (/api/v1/automation) using a
  zero-dependency Python 3 CLI. Use this skill when the user wants to list,
  inspect, create, update, or delete Mosona servers, query server monitoring
  metrics/charts/realtime status, list team categories, or manage server and
  team-default alert rules.
---

# Mosona Manager Automation Skill

Use the bundled CLI [mosona_cli.py](./scripts/mosona_cli.py) to interact with a Mosona Manager Hub's Automation API (`/api/v1/automation`). All commands output structured JSON to `stdout` on success and structured JSON errors to `stderr` with a non-zero exit code on failure.

For complete endpoint details, field constraints, alert item ranges, and response schemas, see [api-reference.md](./references/api-reference.md).

## Prerequisites & Configuration

The CLI requires Python 3.9+ (standard library only, no third-party packages) and reads connection settings from environment variables or global flags:

| Setting | Environment Variable | Global Flag | Notes |
| --- | --- | --- | --- |
| Hub URL | `MOSONA_URL` (or `MOSONA_BASE_URL`) | `--url` | Main Hub URL, e.g. `https://mosona.example.com` |
| API Key | `MOSONA_API_KEY` | `--api-key` | Created in Web UI under **Security → API Keys** (`msk_...`) |
| Timeout | — | `--timeout` | Seconds (default `30`) |
| TLS | — | `--insecure` | Skip TLS verification (self-signed dev only) |
| Format | — | `--compact` | Single-line JSON output |

Verify Hub connectivity first (no API key required):

```bash
python3 scripts/mosona_cli.py ping
```

## Command Cheatsheet

Run `python3 scripts/mosona_cli.py <resource> <action> --help` for full flags.

### Servers

- **List servers** (`server:read`):
  ```bash
  python3 scripts/mosona_cli.py server list
  python3 scripts/mosona_cli.py server list --cursor 42
  python3 scripts/mosona_cli.py server list --all
  ```
- **Get server details** (`server:read`):
  ```bash
  python3 scripts/mosona_cli.py server get 42
  ```
- **Create server** (`server:create`) — `mode` accepts `0`/`ssh`, `1`/`active`, or `2`/`passive`:
  ```bash
  # Passive Agent (returns enroll_token & hub)
  python3 scripts/mosona_cli.py server create \
    --name "Edge JP" --category-id 1 --mode passive --allow-monitor

  # Active Agent (returns agent_uid & base64 public_key)
  python3 scripts/mosona_cli.py server create \
    --name "Worker EU" --category-id 1 --mode active \
    --address 10.0.1.20 --port 9000 --allow-monitor

  # SSH (prefer --password-env over --password, or use --key-id)
  python3 scripts/mosona_cli.py server create \
    --name "DB Primary" --category-id 1 --mode ssh \
    --address 10.0.1.10 --port 22 --username root --key-id 3 --allow-monitor
  ```
- **Update server metadata** (`server:update`) — omitted fields retain current values:
  ```bash
  python3 scripts/mosona_cli.py server update 42 \
    --name "Production EU" --allow-monitor --weight 10 --note "Primary node"
  ```
- **Delete server** (`server:delete`):
  ```bash
  python3 scripts/mosona_cli.py server delete 42
  ```

### Monitoring (`monitor:read`)

- **List monitored servers & latest status**:
  ```bash
  python3 scripts/mosona_cli.py monitor list
  ```
- **Get monitored server info & staleness**:
  ```bash
  python3 scripts/mosona_cli.py monitor get 42
  ```
- **Get historical chart data** (`--time-frame`: `1h`, `12h`, `24h`, `7d`, `30d`, `180d`, `365d`):
  ```bash
  python3 scripts/mosona_cli.py monitor chart 42 --time-frame 24h
  ```
- **Get latest real-time status**:
  ```bash
  python3 scripts/mosona_cli.py monitor realtime 42
  ```

### Categories (`category:read`)

- **List team categories** (useful for finding `category_id` before creating/updating servers):
  ```bash
  python3 scripts/mosona_cli.py category list
  ```

### Alerts

- **List alerts, team defaults, and item configs** (`alert:read`):
  ```bash
  python3 scripts/mosona_cli.py alert list
  ```
- **Upsert server alert or team default** (`alert:write`):
  ```bash
  # Specific server
  python3 scripts/mosona_cli.py alert set \
    --server-id 42 --item cpu_usage --threshold 85 --for-duration 10

  # Team default (add --override to also update existing server rules)
  python3 scripts/mosona_cli.py alert set \
    --team-default --item memory_usage --threshold 90 --for-duration 5 --override
  ```
- **Delete server alert or team default** (`alert:write`):
  ```bash
  python3 scripts/mosona_cli.py alert delete --server-id 42 --item cpu_usage
  python3 scripts/mosona_cli.py alert delete --team-default --item memory_usage --override
  ```

## Operational Guidelines & Safety

1. **Never expose secrets**: Never echo or print `MOSONA_API_KEY`, SSH passwords, or `enroll_token` values unnecessarily. Use `--password-env` instead of `--password` when creating SSH servers.
2. **Confirm destructive operations**: Before running `server delete`, `alert delete`, or `alert set/delete --team-default --override`, confirm the target ID/scope with the user unless they explicitly instructed the exact deletion/override.
3. **SSH host key confirmation (HTTP 409)**: Creating an SSH server (`mode=0`) without `--host-key` returns HTTP `409` with `code: "ssh_host_key_confirmation_required"`, `fingerprint`, and `host_key`. Present the fingerprint to the user to verify against the target server, then re-run `server create` with `--host-key "<host_key>"`. Do not blindly auto-trust an unverified or changed host key.
4. **Discover IDs first**: Before creating a server or updating its category, run `category list` to obtain valid `category_id` values for the API key's bound team. Before setting alerts, run `alert list` if you need to check valid `item_configs` ranges.
5. **Handle permission & IP errors clearly**:
   - HTTP `401` (`invalid_api_key`): Key is missing, invalid, expired, or revoked.
   - HTTP `403` (`forbidden` / `ip_not_allowed`): Key lacks the required scope, the owner's team role was downgraded (write scopes require team admin role), or the caller's source IP is not in the key's IP allowlist.
   - HTTP `503` (`init_required`): Hub has not completed initial setup.
