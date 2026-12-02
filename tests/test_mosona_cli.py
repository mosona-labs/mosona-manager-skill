#!/usr/bin/env python3
"""Unit tests for scripts/mosona_cli.py (mocks urllib.request.urlopen, no sockets needed)."""

from __future__ import annotations

import contextlib
import email.message
import io
import json
import os
import sys
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import mosona_cli  # noqa: E402


class _FakeResponse:
    def __init__(self, status: int, body: str) -> None:
        self.status = status
        self._body = body.encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *_exc) -> None:
        return None


class MosonaCLITest(unittest.TestCase):
    base_url = "https://mosona.example.com"

    def setUp(self) -> None:
        self.requests_log: list[dict] = []
        self.responder = self._default_responder

    @staticmethod
    def _default_responder(req: dict):
        if req["path"] == "/api/ping":
            return 200, "text/plain", "pong!"
        return 200, "application/json", json.dumps({"code": "ok", "msg": "Success", "data": {}})

    def _fake_urlopen(self, request, timeout=None, context=None):  # noqa: ARG002
        parsed = urllib.parse.urlsplit(request.full_url)
        body = request.data.decode("utf-8") if request.data else ""
        record = {
            "method": request.get_method(),
            "path": parsed.path,
            "query": urllib.parse.parse_qs(parsed.query),
            "raw_query": parsed.query,
            "headers": {k.lower(): v for k, v in request.header_items()},
            "body": body,
        }
        self.requests_log.append(record)
        status, content_type, payload = self.responder(record)
        if status >= 400:
            hdrs = email.message.Message()
            hdrs["Content-Type"] = content_type
            raise urllib.error.HTTPError(
                request.full_url,
                status,
                "Error",
                hdrs=hdrs,
                fp=io.BytesIO(payload.encode("utf-8")),
            )
        return _FakeResponse(status, payload)

    def run_cli(self, *args: str, env_override: dict[str, str | None] | None = None):
        stdout = io.StringIO()
        stderr = io.StringIO()
        old_env = os.environ.copy()
        try:
            os.environ["MOSONA_URL"] = self.base_url
            os.environ["MOSONA_API_KEY"] = "msk_test_secret_token"
            if env_override:
                for k, v in env_override.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
            with (
                mock.patch("urllib.request.urlopen", side_effect=self._fake_urlopen),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                code = mosona_cli.main(list(args))
        finally:
            os.environ.clear()
            os.environ.update(old_env)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_ping_requires_no_api_key(self) -> None:
        code, out, err = self.run_cli("ping", env_override={"MOSONA_API_KEY": None})
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["msg"], "pong!")
        self.assertNotIn("authorization", self.requests_log[0]["headers"])

    def test_server_list_with_cursor_and_pagination(self) -> None:
        def responder(req: dict):
            cursor = req["query"].get("cursor", [""])[0]
            if not cursor:
                return 200, "application/json", json.dumps({
                    "code": "ok",
                    "data": {"servers": [{"id": 100}, {"id": 99}], "next_cursor": "99"},
                })
            return 200, "application/json", json.dumps({
                "code": "ok",
                "data": {"servers": [{"id": 50}], "next_cursor": ""},
            })

        self.responder = responder
        code, out, err = self.run_cli("server", "list", "--all")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual([s["id"] for s in data["data"]["servers"]], [100, 99, 50])
        self.assertEqual(data["data"]["pages_fetched"], 2)
        self.assertEqual(self.requests_log[0]["headers"]["authorization"], "Bearer msk_test_secret_token")
        self.assertEqual(self.requests_log[1]["query"], {"cursor": ["99"]})

    def test_server_get_and_delete(self) -> None:
        code, _, err = self.run_cli("server", "get", "42")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.requests_log[0]["method"], "GET")
        self.assertEqual(self.requests_log[0]["path"], "/api/v1/automation/server/42")

        code, _, err = self.run_cli("server", "delete", "42")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.requests_log[1]["method"], "DELETE")
        self.assertEqual(self.requests_log[1]["path"], "/api/v1/automation/server/42")

    def test_server_create_passive_agent_form_encoded(self) -> None:
        code, _, err = self.run_cli(
            "server",
            "create",
            "--name", "Edge JP",
            "--category-id", "3",
            "--mode", "passive",
            "--allow-monitor",
            "--public-visible",
            "--note", "prod node",
        )
        self.assertEqual(code, 0, err)
        req = self.requests_log[0]
        self.assertEqual(req["method"], "POST")
        self.assertEqual(req["path"], "/api/v1/automation/server")
        self.assertEqual(req["raw_query"], "")
        self.assertEqual(req["headers"]["content-type"], "application/x-www-form-urlencoded")
        form = urllib.parse.parse_qs(req["body"])
        self.assertEqual(form["name"], ["Edge JP"])
        self.assertEqual(form["category_id"], ["3"])
        self.assertEqual(form["mode"], ["2"])
        self.assertEqual(form["allow_monitor"], ["true"])
        self.assertEqual(form["public_visible"], ["true"])
        self.assertEqual(form["note"], ["prod node"])

    def test_server_create_ssh_requires_connection_fields(self) -> None:
        code, _, err = self.run_cli(
            "server", "create", "--name", "SSH Node", "--category-id", "1", "--mode", "ssh"
        )
        self.assertEqual(code, mosona_cli.EXIT_USAGE_ERROR)
        err_data = json.loads(err)
        self.assertFalse(err_data["ok"])
        self.assertIn("--address", err_data["error"])

    def test_server_create_ssh_host_key_confirmation_409(self) -> None:
        def responder(_req: dict):
            return 409, "application/json", json.dumps({
                "code": "ssh_host_key_confirmation_required",
                "msg": "Confirm SSH host key",
                "data": {"fingerprint": "SHA256:abc", "host_key": "ssh-ed25519 AAAA"},
            })

        self.responder = responder
        code, out, err = self.run_cli(
            "server", "create",
            "--name", "SSH Node",
            "--category-id", "1",
            "--mode", "0",
            "--address", "10.0.0.5",
            "--port", "22",
            "--username", "root",
            "--password-env", "TEST_SSH_PW",
            env_override={"TEST_SSH_PW": "s3cr3t"},
        )
        self.assertEqual(code, mosona_cli.EXIT_API_ERROR)
        self.assertEqual(out, "")
        err_data = json.loads(err)
        self.assertEqual(err_data["http_status"], 409)
        self.assertEqual(err_data["response"]["code"], "ssh_host_key_confirmation_required")
        form = urllib.parse.parse_qs(self.requests_log[0]["body"])
        self.assertEqual(form["password"], ["s3cr3t"])

    def test_server_update_patch_json(self) -> None:
        code, _, err = self.run_cli(
            "server", "update", "42", "--name", "Prod EU", "--no-allow-monitor", "--weight", "5"
        )
        self.assertEqual(code, 0, err)
        req = self.requests_log[0]
        self.assertEqual(req["method"], "PATCH")
        self.assertEqual(req["path"], "/api/v1/automation/server/42")
        self.assertEqual(req["headers"]["content-type"], "application/json")
        self.assertEqual(
            json.loads(req["body"]),
            {"name": "Prod EU", "allow_monitor": False, "weight": 5},
        )

    def test_server_update_rejects_empty_patch(self) -> None:
        code, _, err = self.run_cli("server", "update", "42")
        self.assertEqual(code, mosona_cli.EXIT_USAGE_ERROR)
        self.assertIn("No changes supplied", json.loads(err)["error"])

    def test_monitor_endpoints(self) -> None:
        self.assertEqual(self.run_cli("monitor", "list")[0], 0)
        self.assertEqual(self.run_cli("monitor", "get", "7")[0], 0)
        self.assertEqual(self.run_cli("monitor", "chart", "7", "--time-frame", "24h")[0], 0)
        self.assertEqual(self.run_cli("monitor", "realtime", "7")[0], 0)

        paths = [(r["method"], r["path"], r["query"]) for r in self.requests_log]
        self.assertEqual(
            paths,
            [
                ("GET", "/api/v1/automation/server/monitor", {}),
                ("GET", "/api/v1/automation/server/monitor/7", {}),
                ("GET", "/api/v1/automation/server/monitor/7/chart", {"time_frame": ["24h"]}),
                ("GET", "/api/v1/automation/server/monitor/7/realtime", {}),
            ],
        )

    def test_category_list(self) -> None:
        code, _, err = self.run_cli("category", "list")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.requests_log[0]["path"], "/api/v1/automation/category")

    def test_alert_endpoints(self) -> None:
        self.assertEqual(self.run_cli("alert", "list")[0], 0)
        self.assertEqual(
            self.run_cli(
                "alert", "set", "--server-id", "42", "--item", "cpu_usage",
                "--threshold", "85", "--for-duration", "10",
            )[0],
            0,
        )
        self.assertEqual(
            self.run_cli(
                "alert", "set", "--team-default", "--item", "memory_usage",
                "--threshold", "90", "--for-duration", "5", "--override",
            )[0],
            0,
        )
        self.assertEqual(
            self.run_cli("alert", "delete", "--server-id", "42", "--item", "cpu_usage")[0],
            0,
        )
        self.assertEqual(
            self.run_cli(
                "alert", "delete", "--team-default", "--item", "memory_usage", "--override"
            )[0],
            0,
        )

        r0, r1, r2, r3, r4 = self.requests_log
        self.assertEqual((r0["method"], r0["path"]), ("GET", "/api/v1/automation/alert"))

        self.assertEqual((r1["method"], r1["path"]), ("PUT", "/api/v1/automation/alert/42"))
        self.assertEqual(
            urllib.parse.parse_qs(r1["body"]),
            {"item": ["cpu_usage"], "threshold": ["85"], "for_duration": ["10"]},
        )

        self.assertEqual((r2["method"], r2["path"]), ("PUT", "/api/v1/automation/alert/-1"))
        self.assertEqual(
            urllib.parse.parse_qs(r2["body"]),
            {"item": ["memory_usage"], "threshold": ["90"], "for_duration": ["5"], "override": ["true"]},
        )

        self.assertEqual((r3["method"], r3["path"], r3["query"]), ("DELETE", "/api/v1/automation/alert/cpu_usage/42", {}))
        self.assertEqual(
            (r4["method"], r4["path"], r4["query"]),
            ("DELETE", "/api/v1/automation/alert/memory_usage/-1", {"override": ["true"]}),
        )

    def test_alert_override_rejected_for_server_id(self) -> None:
        code, _, err = self.run_cli(
            "alert", "delete", "--server-id", "42", "--item", "cpu_usage", "--override"
        )
        self.assertEqual(code, mosona_cli.EXIT_USAGE_ERROR)
        self.assertIn("--team-default", json.loads(err)["error"])


if __name__ == "__main__":
    unittest.main()
