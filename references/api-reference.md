# Mosona Manager Automation API Reference

All Automation API endpoints are served under `/api/v1/automation` on the main Mosona Manager Hub URL and authenticated with `Authorization: Bearer <MOSONA_API_KEY>`.

## Authentication & Scopes

API keys are created in the Web UI (**Security → API Keys**) and bound to a single team. Keys inherit the creator's current team role; write scopes require team admin privileges (`role == 0`).

| Scope | Type | Endpoints |
| --- | --- | --- |
| `server:read` | Read | `GET /server`, `GET /server/:id` |
| `monitor:read` | Read | `GET /server/monitor`, `GET /server/monitor/:id`, `GET /server/monitor/:id/chart`, `GET /server/monitor/:id/realtime` |
| `category:read` | Read | `GET /category` |
| `alert:read` | Read | `GET /alert` |
| `alert:write` | Write | `PUT /alert/:id`, `DELETE /alert/:item/:id` |
| `server:create` | Write | `POST /server` |
| `server:update` | Write | `PATCH /server/:id` |
| `server:delete` | Write | `DELETE /server/:id` |

Note: Session-only endpoints (web terminal WebSockets, monitor SSE streams, API key management, category writes, connection credential edits) are intentionally excluded from `/api/v1/automation`.

---

## Endpoints

### 1. Servers

#### `GET /api/v1/automation/server` (`server:read`)
Lists servers in the team (including servers with monitoring disabled), ordered by `id DESC`, up to 50 per page.
- **Query params**:
  - `cursor` (optional, positive int64): Pass `data.next_cursor` from the previous page.
- **Response**:
  ```json
  {
    "code": "ok",
    "data": {
      "servers": [
        { "id": 42, "name": "Prod EU", "type": 2, "category": 1, "allow_monitor": true }
      ],
      "next_cursor": "12"
    }
  }
  ```

#### `GET /api/v1/automation/server/:id` (`server:read`)
Returns detailed metadata for server `:id`.

#### `POST /api/v1/automation/server` (`server:create`)
Creates a new server.
- **Content-Type**: `application/x-www-form-urlencoded` (query string MUST be empty; max body 64 KiB).
- **Required fields**:
  - `name` (string)
  - `category_id` (int64, must belong to the API key's team)
  - `mode`: `0` (SSH), `1` (active Agent), `2` (passive Agent)
- **Optional fields**:
  - `allow_monitor` (`true`/`false`), `allow_terminal` (`true`/`false`), `public_visible` (`true`/`false`, defaults to `false` in automation)
  - `weight` (int), `note` (string), `note_public` (string)
  - Billing: `provider` (string), `cycle` (int), `start_time` (RFC3339), `end_time` (RFC3339), `amount` (string), `auto_renew` (`true`/`false`)
  - Network: `bandwidth` (string), `traffic` (string), `traffic_type` (int)
- **Mode-specific fields & responses**:
  - **Mode `0` (SSH)**: Requires `address`, `port`, `username`, plus `password` and/or `key_id`. On first attempt without `host_key`, Hub probes the server and returns HTTP `409` with `code: "ssh_host_key_confirmation_required"`, `data.fingerprint`, and `data.host_key`. Verify the fingerprint and resubmit with `host_key`. Success returns `{ "id": <serverId> }`.
  - **Mode `1` (Active Agent)**: Accepts `address`, `port`. Returns `{ "id", "host", "port", "agent_uid", "public_key" }` (`public_key` is base64-encoded Ed25519 public key).
  - **Mode `2` (Passive Agent)**: Returns `{ "id", "hub", "enroll_token" }`.

#### `PATCH /api/v1/automation/server/:id` (`server:update`)
Updates server metadata. Omitted fields retain their current values. Connection settings and credentials must be managed in the Web UI.
- **Content-Type**: `application/json`
- **Allowed fields** (at least one required; unknown fields are rejected):
  - `name` (non-empty string)
  - `category` (positive int64 belonging to the same team)
  - `weight` (int)
  - `note` (string)
  - `allow_monitor` (boolean)

#### `DELETE /api/v1/automation/server/:id` (`server:delete`)
Stops monitoring/connections and deletes the server and its status history.

---

### 2. Monitoring (`monitor:read`)

#### `GET /api/v1/automation/server/monitor`
Returns all monitored servers in the team along with their latest status snapshot map (`data.servers`, `data.status`, `data.now`).

#### `GET /api/v1/automation/server/monitor/:id`
Returns monitored server info (`data.info`), server timestamp (`data.now`), and `data.stale` (`true` if latest status is missing or older than 5 seconds).

#### `GET /api/v1/automation/server/monitor/:id/chart?time_frame=<tf>`
Returns time-series metrics (`CPU`, `MemTotalMB`, `MemUsedMB`, `SwapTotalMB`, `SwapUsedMB`, `Disks`, `DiskReadKibS`, `DiskWriteKibS`, `DiskReadIOPS`, `DiskWriteIOPS`, `RxKibS`, `TxKibS`, `RxTotalMB`, `TxTotalMB`, `Time`).
- **Required query param `time_frame`**:
  - `1h` (raw)
  - `12h` (15s avg)
  - `24h` (minute)
  - `7d` (minute)
  - `30d` (hour)
  - `180d` (day)
  - `365d` (day)

#### `GET /api/v1/automation/server/monitor/:id/realtime`
Returns the latest status record for server `:id`.

---

### 3. Categories (`category:read`)

#### `GET /api/v1/automation/category`
Lists all categories for the team.

---

### 4. Alerts

#### `GET /api/v1/automation/alert` (`alert:read`)
Returns:
- `data.alerts`: per-server alert rules
- `data.team_alerts`: team-default alert rules
- `data.item_configs`: supported alert items and valid min/max/default ranges

#### `PUT /api/v1/automation/alert/:id` (`alert:write`)
Creates or updates an alert rule.
- **Path param `:id`**: Positive server ID, or `-1` for team defaults.
- **Content-Type**: `application/x-www-form-urlencoded`
- **Form fields**:
  - `item` (required): Alert item name (see table below)
  - `threshold` (int): Required when enabled for `item`
  - `for_duration` (int): Required when enabled for `item` (minutes)
  - `override` (`true`/`false`): Only for `:id = -1`; when `true`, applies the rule to existing servers as well.

#### `DELETE /api/v1/automation/alert/:item/:id` (`alert:write`)
Deletes an alert rule.
- **Path params**: `:item` (alert item name), `:id` (positive server ID or `-1` for team defaults).
- **Query param**: `override=true` (only for `:id = -1`; also deletes matching server rules).

#### Valid Alert Items & Ranges

| Item | Threshold | For Duration (minutes) |
| --- | --- | --- |
| `status` | disabled | `1..1440` (default `10`) |
| `cpu_usage` | `1..100` % (default `80`) | `1..1440` (default `10`) |
| `memory_usage` | `1..100` % (default `80`) | `1..1440` (default `10`) |
| `disk_usage` | `1..100` % (default `80`) | `1..1440` (default `10`) |
| `read_iops` | `1..1000000` IOPS (default `1000`) | `1..1440` (default `10`) |
| `write_iops` | `1..1000000` IOPS (default `1000`) | `1..1440` (default `10`) |
| `bandwidth` | `1..1000000` Mbps (default `100`) | `1..1440` (default `10`) |
| `expiry_reminder` | `1..7` days (default `3`) | disabled |
| `ssh_login` | disabled | disabled |

---

## Error Codes & CLI Exit Codes

| HTTP Status | Typical `code` | Meaning |
| --- | --- | --- |
| `400` | `invalid`, `error`, `invalid_category` | Malformed input, unknown field, invalid ID/category/time_frame |
| `401` | `invalid_api_key` | Missing, invalid, expired, or revoked API key |
| `403` | `forbidden`, `ip_not_allowed` | Missing scope, insufficient team role, or source IP not in allowlist |
| `404` | `not_found`, `server_not_found` | Target server does not exist in team |
| `409` | `ssh_host_key_confirmation_required` | SSH host key needs user verification before creation |
| `503` | `init_required` | Hub is not initialized yet |

CLI exit codes:
- `0`: Success (JSON printed to `stdout`)
- `1`: HTTP / API error (JSON error printed to `stderr`)
- `2`: Invalid CLI arguments or missing config (`MOSONA_URL` / `MOSONA_API_KEY`)
- `3`: Network or timeout error
