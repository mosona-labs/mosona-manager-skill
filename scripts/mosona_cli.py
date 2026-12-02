#!/usr/bin/env python3
"""CLI for the Mosona Manager Automation API (/api/v1/automation).

Zero-dependency Python 3 tool designed for AI agents and scripts.
Outputs structured JSON to stdout on success and JSON errors to stderr on failure.
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

AUTOMATION_PREFIX = "/api/v1/automation"

MODE_ALIASES = {
    "0": "0",
    "ssh": "0",
    "1": "1",
    "active": "1",
    "active-agent": "1",
    "active_agent": "1",
    "2": "2",
    "passive": "2",
    "passive-agent": "2",
    "passive_agent": "2",
}

VALID_TIME_FRAMES = ("1h", "12h", "24h", "7d", "30d", "180d", "365d")

VALID_ALERT_ITEMS = (
    "status",
    "cpu_usage",
    "memory_usage",
    "disk_usage",
    "read_iops",
    "write_iops",
    "bandwidth",
    "expiry_reminder",
    "ssh_login",
)

EXIT_OK = 0
EXIT_API_ERROR = 1
EXIT_USAGE_ERROR = 2
EXIT_NETWORK_ERROR = 3


class CLIError(Exception):
    def __init__(
        self,
        message: str,
        *,
        exit_code: int = EXIT_USAGE_ERROR,
        status: int | None = None,
        response: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code
        self.status = status
        self.response = response


class MosonaClient:
    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        timeout: float = 30.0,
        insecure: bool = False,
    ) -> None:
        cleaned = base_url.strip().rstrip("/")
        if not cleaned:
            raise CLIError(
                "Missing Hub URL. Set MOSONA_URL (or MOSONA_BASE_URL) or pass --url."
            )
        if not cleaned.startswith(("http://", "https://")):
            raise CLIError(
                f"Invalid Hub URL {cleaned!r}: must start with http:// or https://"
            )
        self.base_url = cleaned
        self.api_key = (api_key or "").strip()
        self.timeout = timeout
        self.ssl_context: ssl.SSLContext | None = None
        if insecure:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            self.ssl_context = ctx

    def _require_api_key(self) -> str:
        if not self.api_key:
            raise CLIError(
                "Missing API key. Set MOSONA_API_KEY or pass --api-key."
            )
        return self.api_key

    def request(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, str] | None = None,
        form: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        auth: bool = True,
        expect_json: bool = True,
    ) -> Any:
        url = f"{self.base_url}{path}"
        if query:
            url = f"{url}?{urllib.parse.urlencode(query)}"

        headers: dict[str, str] = {
            "Accept": "application/json" if expect_json else "*/*",
            "User-Agent": "mosona-cli/1.0",
        }
        if auth:
            headers["Authorization"] = f"Bearer {self._require_api_key()}"

        data: bytes | None = None
        if form is not None and json_body is not None:
            raise ValueError("Cannot specify both form and json_body")
        if form is not None:
            data = urllib.parse.urlencode(form).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(
                req, timeout=self.timeout, context=self.ssl_context
            ) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                if not expect_json:
                    return {"status": resp.status, "body": raw}
                return _parse_json_or_raw(raw)
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read().decode("utf-8", errors="replace")
            finally:
                exc.close()
            parsed = _parse_json_or_raw(raw)
            msg = f"HTTP {exc.code} {exc.reason}"
            if isinstance(parsed, dict) and parsed.get("msg"):
                msg = f"{msg}: {parsed['msg']}"
            raise CLIError(
                msg,
                exit_code=EXIT_API_ERROR,
                status=exc.code,
                response=parsed,
            ) from exc
        except urllib.error.URLError as exc:
            raise CLIError(
                f"Network error contacting {url}: {exc.reason}",
                exit_code=EXIT_NETWORK_ERROR,
            ) from exc
        except TimeoutError as exc:
            raise CLIError(
                f"Request timed out after {self.timeout}s: {url}",
                exit_code=EXIT_NETWORK_ERROR,
            ) from exc


def _parse_json_or_raw(raw: str) -> Any:
    if not raw.strip():
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _parse_positive_int(value: str, label: str = "ID") -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise CLIError(f"Invalid {label} {value!r}: must be an integer") from exc
    if parsed <= 0:
        raise CLIError(f"Invalid {label} {value!r}: must be a positive integer")
    return parsed


def _resolve_alert_target(args: argparse.Namespace) -> int:
    if args.team_default:
        return -1
    if args.server_id is not None:
        return _parse_positive_int(str(args.server_id), "server ID")
    raise CLIError("Specify either --server-id <id> or --team-default")


def _cmd_ping(client: MosonaClient, _args: argparse.Namespace) -> Any:
    res = client.request("GET", "/api/ping", auth=False, expect_json=False)
    return {"code": "ok", "msg": res["body"], "http_status": res["status"]}


def _cmd_server_list(client: MosonaClient, args: argparse.Namespace) -> Any:
    if not args.all:
        query: dict[str, str] = {}
        if args.cursor is not None:
            query["cursor"] = str(_parse_positive_int(str(args.cursor), "cursor"))
        return client.request("GET", f"{AUTOMATION_PREFIX}/server", query=query or None)

    all_servers: list[Any] = []
    seen_cursors: set[str] = set()
    cursor: str | None = (
        str(_parse_positive_int(str(args.cursor), "cursor"))
        if args.cursor is not None
        else None
    )
    pages = 0
    while True:
        query = {"cursor": cursor} if cursor else None
        resp = client.request("GET", f"{AUTOMATION_PREFIX}/server", query=query)
        pages += 1
        data = resp.get("data", {}) if isinstance(resp, dict) else {}
        servers = data.get("servers") or []
        all_servers.extend(servers)
        next_cursor = data.get("next_cursor") or ""
        if not next_cursor or next_cursor in seen_cursors:
            break
        seen_cursors.add(next_cursor)
        cursor = str(next_cursor)
    return {
        "code": "ok",
        "data": {
            "servers": all_servers,
            "next_cursor": "",
            "pages_fetched": pages,
            "total": len(all_servers),
        },
    }


def _cmd_server_get(client: MosonaClient, args: argparse.Namespace) -> Any:
    server_id = _parse_positive_int(args.id, "server ID")
    return client.request("GET", f"{AUTOMATION_PREFIX}/server/{server_id}")


def _cmd_server_create(client: MosonaClient, args: argparse.Namespace) -> Any:
    mode_key = args.mode.strip().lower()
    if mode_key not in MODE_ALIASES:
        raise CLIError(
            f"Invalid mode {args.mode!r}: use 0/ssh, 1/active, or 2/passive"
        )
    mode = MODE_ALIASES[mode_key]
    category_id = _parse_positive_int(str(args.category_id), "category_id")

    form: dict[str, str] = {
        "name": args.name,
        "category_id": str(category_id),
        "mode": mode,
    }

    if args.allow_monitor is not None:
        form["allow_monitor"] = "true" if args.allow_monitor else "false"
    if args.allow_terminal is not None:
        form["allow_terminal"] = "true" if args.allow_terminal else "false"
    if args.public_visible is not None:
        form["public_visible"] = "true" if args.public_visible else "false"
    if args.weight is not None:
        form["weight"] = str(args.weight)
    if args.note is not None:
        form["note"] = args.note
    if args.note_public is not None:
        form["note_public"] = args.note_public
    if args.provider is not None:
        form["provider"] = args.provider
    if args.cycle is not None:
        form["cycle"] = str(args.cycle)
    if args.start_time is not None:
        form["start_time"] = args.start_time
    if args.end_time is not None:
        form["end_time"] = args.end_time
    if args.amount is not None:
        form["amount"] = args.amount
    if args.auto_renew is not None:
        form["auto_renew"] = "true" if args.auto_renew else "false"
    if args.bandwidth is not None:
        form["bandwidth"] = args.bandwidth
    if args.traffic is not None:
        form["traffic"] = args.traffic
    if args.traffic_type is not None:
        form["traffic_type"] = str(args.traffic_type)

    # Connection fields
    if args.address is not None:
        form["address"] = args.address
    if args.port is not None:
        form["port"] = str(args.port)
    if args.username is not None:
        form["username"] = args.username

    password = args.password
    if args.password_env:
        env_val = os.environ.get(args.password_env)
        if env_val is None:
            raise CLIError(
                f"Environment variable {args.password_env!r} is not set"
            )
        password = env_val
    if password is not None:
        form["password"] = password

    if args.key_id is not None:
        form["key_id"] = str(_parse_positive_int(str(args.key_id), "key_id"))
    if args.host_key is not None:
        form["host_key"] = args.host_key

    if mode == "0":
        missing = [
            f"--{field}"
            for field in ("address", "port", "username")
            if not form.get(field)
        ]
        if missing:
            raise CLIError(
                f"SSH mode (0) requires: {', '.join(missing)}"
            )

    return client.request("POST", f"{AUTOMATION_PREFIX}/server", form=form)


def _cmd_server_update(client: MosonaClient, args: argparse.Namespace) -> Any:
    server_id = _parse_positive_int(args.id, "server ID")
    patch: dict[str, Any] = {}
    if args.name is not None:
        patch["name"] = args.name
    if args.category is not None:
        patch["category"] = _parse_positive_int(str(args.category), "category")
    if args.weight is not None:
        patch["weight"] = args.weight
    if args.note is not None:
        patch["note"] = args.note
    if args.allow_monitor is not None:
        patch["allow_monitor"] = args.allow_monitor

    if not patch:
        raise CLIError(
            "No changes supplied. Provide at least one of: "
            "--name, --category, --weight, --note, --allow-monitor / --no-allow-monitor"
        )
    return client.request(
        "PATCH", f"{AUTOMATION_PREFIX}/server/{server_id}", json_body=patch
    )


def _cmd_server_delete(client: MosonaClient, args: argparse.Namespace) -> Any:
    server_id = _parse_positive_int(args.id, "server ID")
    return client.request("DELETE", f"{AUTOMATION_PREFIX}/server/{server_id}")


def _cmd_monitor_list(client: MosonaClient, _args: argparse.Namespace) -> Any:
    return client.request("GET", f"{AUTOMATION_PREFIX}/server/monitor")


def _cmd_monitor_get(client: MosonaClient, args: argparse.Namespace) -> Any:
    server_id = _parse_positive_int(args.id, "server ID")
    return client.request("GET", f"{AUTOMATION_PREFIX}/server/monitor/{server_id}")


def _cmd_monitor_chart(client: MosonaClient, args: argparse.Namespace) -> Any:
    server_id = _parse_positive_int(args.id, "server ID")
    return client.request(
        "GET",
        f"{AUTOMATION_PREFIX}/server/monitor/{server_id}/chart",
        query={"time_frame": args.time_frame},
    )


def _cmd_monitor_realtime(client: MosonaClient, args: argparse.Namespace) -> Any:
    server_id = _parse_positive_int(args.id, "server ID")
    return client.request(
        "GET", f"{AUTOMATION_PREFIX}/server/monitor/{server_id}/realtime"
    )


def _cmd_category_list(client: MosonaClient, _args: argparse.Namespace) -> Any:
    return client.request("GET", f"{AUTOMATION_PREFIX}/category")


def _cmd_alert_list(client: MosonaClient, _args: argparse.Namespace) -> Any:
    return client.request("GET", f"{AUTOMATION_PREFIX}/alert")


def _cmd_alert_set(client: MosonaClient, args: argparse.Namespace) -> Any:
    target_id = _resolve_alert_target(args)
    form: dict[str, str] = {"item": args.item}
    if args.threshold is not None:
        form["threshold"] = str(args.threshold)
    if args.for_duration is not None:
        form["for_duration"] = str(args.for_duration)
    if args.override:
        if target_id > 0:
            raise CLIError("--override is only valid with --team-default")
        form["override"] = "true"
    return client.request(
        "PUT", f"{AUTOMATION_PREFIX}/alert/{target_id}", form=form
    )


def _cmd_alert_delete(client: MosonaClient, args: argparse.Namespace) -> Any:
    target_id = _resolve_alert_target(args)
    query: dict[str, str] | None = None
    if args.override:
        if target_id > 0:
            raise CLIError("--override is only valid with --team-default")
        query = {"override": "true"}
    item = urllib.parse.quote(args.item, safe="")
    return client.request(
        "DELETE", f"{AUTOMATION_PREFIX}/alert/{item}/{target_id}", query=query
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mosona_cli.py",
        description="CLI for the Mosona Manager Automation API (/api/v1/automation).",
    )
    parser.add_argument(
        "--url",
        default=None,
        help="Mosona Hub base URL (default: $MOSONA_URL or $MOSONA_BASE_URL)",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help="Mosona API key (default: $MOSONA_API_KEY)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="HTTP request timeout in seconds (default: 30)",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="Skip TLS certificate verification (use only for self-signed dev instances)",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        help="Output compact single-line JSON instead of pretty-printed JSON",
    )

    subparsers = parser.add_subparsers(dest="resource", required=True)

    # ping
    p_ping = subparsers.add_parser("ping", help="Check Hub reachability (GET /api/ping)")
    p_ping.set_defaults(handler=_cmd_ping)

    # server
    p_server = subparsers.add_parser("server", help="Manage servers")
    sp_server = p_server.add_subparsers(dest="action", required=True)

    p_srv_list = sp_server.add_parser(
        "list", help="List servers (GET /api/v1/automation/server) [scope: server:read]"
    )
    p_srv_list.add_argument("--cursor", help="Pagination cursor (positive integer ID)")
    p_srv_list.add_argument(
        "--all",
        action="store_true",
        help="Automatically fetch all pages using next_cursor",
    )
    p_srv_list.set_defaults(handler=_cmd_server_list)

    p_srv_get = sp_server.add_parser(
        "get", help="Get server details (GET /api/v1/automation/server/:id) [scope: server:read]"
    )
    p_srv_get.add_argument("id", help="Server ID")
    p_srv_get.set_defaults(handler=_cmd_server_get)

    p_srv_create = sp_server.add_parser(
        "create",
        help="Create a server (POST /api/v1/automation/server) [scope: server:create]",
    )
    p_srv_create.add_argument("--name", required=True, help="Server display name")
    p_srv_create.add_argument(
        "--category-id", required=True, type=int, help="Team category ID"
    )
    p_srv_create.add_argument(
        "--mode",
        required=True,
        help="Connection mode: 0/ssh, 1/active, or 2/passive",
    )
    p_srv_create.add_argument(
        "--allow-monitor",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable or disable monitoring",
    )
    p_srv_create.add_argument(
        "--allow-terminal",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable or disable web terminal",
    )
    p_srv_create.add_argument(
        "--public-visible",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Show on public status page (defaults to false in automation API)",
    )
    p_srv_create.add_argument("--weight", type=int, help="Display sort weight")
    p_srv_create.add_argument("--note", help="Private note")
    p_srv_create.add_argument("--note-public", help="Public note")
    p_srv_create.add_argument("--provider", help="Billing provider")
    p_srv_create.add_argument("--cycle", type=int, help="Billing cycle")
    p_srv_create.add_argument("--start-time", help="Billing start time (RFC3339)")
    p_srv_create.add_argument("--end-time", help="Billing end time (RFC3339)")
    p_srv_create.add_argument("--amount", help="Billing amount")
    p_srv_create.add_argument(
        "--auto-renew",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable or disable billing auto-renew",
    )
    p_srv_create.add_argument("--bandwidth", help="Network bandwidth metadata")
    p_srv_create.add_argument("--traffic", help="Network traffic quota metadata")
    p_srv_create.add_argument("--traffic-type", type=int, help="Traffic type enum")
    # Connection options
    p_srv_create.add_argument("--address", help="Server host/IP (mode 0 SSH or mode 1 active agent)")
    p_srv_create.add_argument("--port", type=int, help="Connection port (mode 0 SSH or mode 1 active agent)")
    p_srv_create.add_argument("--username", help="SSH username (mode 0)")
    p_srv_create.add_argument("--password", help="SSH password (mode 0)")
    p_srv_create.add_argument(
        "--password-env",
        help="Read SSH password from this environment variable (mode 0)",
    )
    p_srv_create.add_argument("--key-id", type=int, help="Team SSH key ID (mode 0)")
    p_srv_create.add_argument(
        "--host-key",
        help="Confirmed SSH host key returned after HTTP 409 confirmation prompt (mode 0)",
    )
    p_srv_create.set_defaults(handler=_cmd_server_create)

    p_srv_update = sp_server.add_parser(
        "update",
        help="Patch server metadata (PATCH /api/v1/automation/server/:id) [scope: server:update]",
    )
    p_srv_update.add_argument("id", help="Server ID")
    p_srv_update.add_argument("--name", help="New server name")
    p_srv_update.add_argument("--category", type=int, help="New category ID")
    p_srv_update.add_argument("--weight", type=int, help="New display weight")
    p_srv_update.add_argument("--note", help="New private note")
    p_srv_update.add_argument(
        "--allow-monitor",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable (--allow-monitor) or disable (--no-allow-monitor) monitoring",
    )
    p_srv_update.set_defaults(handler=_cmd_server_update)

    p_srv_delete = sp_server.add_parser(
        "delete",
        help="Delete a server (DELETE /api/v1/automation/server/:id) [scope: server:delete]",
    )
    p_srv_delete.add_argument("id", help="Server ID")
    p_srv_delete.set_defaults(handler=_cmd_server_delete)

    # monitor
    p_monitor = subparsers.add_parser("monitor", help="Read server monitoring metrics")
    sp_monitor = p_monitor.add_subparsers(dest="action", required=True)

    p_mon_list = sp_monitor.add_parser(
        "list",
        help="List monitored servers & latest status (GET /api/v1/automation/server/monitor) [scope: monitor:read]",
    )
    p_mon_list.set_defaults(handler=_cmd_monitor_list)

    p_mon_get = sp_monitor.add_parser(
        "get",
        help="Get monitored server info & staleness (GET /api/v1/automation/server/monitor/:id) [scope: monitor:read]",
    )
    p_mon_get.add_argument("id", help="Server ID")
    p_mon_get.set_defaults(handler=_cmd_monitor_get)

    p_mon_chart = sp_monitor.add_parser(
        "chart",
        help="Get historical metrics chart (GET /api/v1/automation/server/monitor/:id/chart) [scope: monitor:read]",
    )
    p_mon_chart.add_argument("id", help="Server ID")
    p_mon_chart.add_argument(
        "--time-frame",
        choices=VALID_TIME_FRAMES,
        default="1h",
        help="Chart window (default: 1h)",
    )
    p_mon_chart.set_defaults(handler=_cmd_monitor_chart)

    p_mon_rt = sp_monitor.add_parser(
        "realtime",
        help="Get latest real-time status (GET /api/v1/automation/server/monitor/:id/realtime) [scope: monitor:read]",
    )
    p_mon_rt.add_argument("id", help="Server ID")
    p_mon_rt.set_defaults(handler=_cmd_monitor_realtime)

    # category
    p_cat = subparsers.add_parser("category", help="Read server categories")
    sp_cat = p_cat.add_subparsers(dest="action", required=True)

    p_cat_list = sp_cat.add_parser(
        "list",
        help="List team categories (GET /api/v1/automation/category) [scope: category:read]",
    )
    p_cat_list.set_defaults(handler=_cmd_category_list)

    # alert
    p_alert = subparsers.add_parser("alert", help="Manage alert rules")
    sp_alert = p_alert.add_subparsers(dest="action", required=True)

    p_alert_list = sp_alert.add_parser(
        "list",
        help="List server alerts, team defaults, and item configs (GET /api/v1/automation/alert) [scope: alert:read]",
    )
    p_alert_list.set_defaults(handler=_cmd_alert_list)

    p_alert_set = sp_alert.add_parser(
        "set",
        help="Upsert server or team-default alert rule (PUT /api/v1/automation/alert/:id) [scope: alert:write]",
    )
    target_set = p_alert_set.add_mutually_exclusive_group(required=True)
    target_set.add_argument("--server-id", type=int, help="Target server ID")
    target_set.add_argument(
        "--team-default",
        action="store_true",
        help="Target team default rules (ID -1)",
    )
    p_alert_set.add_argument(
        "--item",
        required=True,
        choices=VALID_ALERT_ITEMS,
        help="Alert item name",
    )
    p_alert_set.add_argument("--threshold", type=int, help="Alert threshold value")
    p_alert_set.add_argument(
        "--for-duration", type=int, help="Duration window in minutes"
    )
    p_alert_set.add_argument(
        "--override",
        action="store_true",
        help="Apply team default change to existing server rules (only with --team-default)",
    )
    p_alert_set.set_defaults(handler=_cmd_alert_set)

    p_alert_del = sp_alert.add_parser(
        "delete",
        help="Delete server or team-default alert rule (DELETE /api/v1/automation/alert/:item/:id) [scope: alert:write]",
    )
    target_del = p_alert_del.add_mutually_exclusive_group(required=True)
    target_del.add_argument("--server-id", type=int, help="Target server ID")
    target_del.add_argument(
        "--team-default",
        action="store_true",
        help="Target team default rules (ID -1)",
    )
    p_alert_del.add_argument(
        "--item",
        required=True,
        choices=VALID_ALERT_ITEMS,
        help="Alert item name",
    )
    p_alert_del.add_argument(
        "--override",
        action="store_true",
        help="Also delete matching server rules (only with --team-default)",
    )
    p_alert_del.set_defaults(handler=_cmd_alert_delete)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    base_url = (
        args.url
        or os.environ.get("MOSONA_URL")
        or os.environ.get("MOSONA_BASE_URL")
        or ""
    )
    api_key = args.api_key or os.environ.get("MOSONA_API_KEY") or ""

    try:
        client = MosonaClient(
            base_url=base_url,
            api_key=api_key,
            timeout=args.timeout,
            insecure=args.insecure,
        )
        result = args.handler(client, args)
    except CLIError as exc:
        err_payload: dict[str, Any] = {"ok": False, "error": exc.message}
        if exc.status is not None:
            err_payload["http_status"] = exc.status
        if exc.response is not None:
            err_payload["response"] = exc.response
        indent = None if args.compact else 2
        print(json.dumps(err_payload, ensure_ascii=False, indent=indent), file=sys.stderr)
        return exc.exit_code

    indent = None if args.compact else 2
    print(json.dumps(result, ensure_ascii=False, indent=indent))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
