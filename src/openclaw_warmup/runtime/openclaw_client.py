from __future__ import annotations

import json
import re
import subprocess
from uuid import uuid4
from dataclasses import dataclass
from typing import Any
from urllib import error, parse, request


@dataclass
class OpenClawClientConfig:
    base_url: str = "http://127.0.0.1:18789"
    gateway_token: str | None = None
    timeout_sec: float = 10.0
    send_path: str = "/v1/chat/completions"
    health_path: str = "/health"
    extra_health_paths: tuple[str, ...] = ("/healthz", "/api/health", "/__openclaw__/health")
    transport: str = "http"
    openclaw_bin: str = "openclaw"


class OpenClawClient:
    DEFAULT_CHAT_SEND_PATH = "/v1/chat/completions"
    DEFAULT_RPC_SEND_PATH = "/api/v1/rpc"
    MISSING_HTTP_ENDPOINT_HINT = (
        "Both gateway HTTP send endpoints returned 404. "
        "Enable gateway.http.endpoints.chatCompletions.enabled=true in openclaw.json and restart `openclaw gateway`."
    )
    UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

    def __init__(self, config: OpenClawClientConfig, mode: str = "offline") -> None:
        self.config = config
        self.mode = mode

    def _full_url(self, path: str) -> str:
        base = self.config.base_url.rstrip("/")
        p = path if path.startswith("/") else f"/{path}"
        return f"{base}{p}"

    def _add_auth_header(self, req: request.Request) -> None:
        if self.config.gateway_token:
            req.add_header("Authorization", f"Bearer {self.config.gateway_token}")

    def _http_json_post(self, *, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = self._full_url(path)
        body = json.dumps(payload).encode("utf-8")
        req = request.Request(url, data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        self._add_auth_header(req)

        try:
            with request.urlopen(req, timeout=self.config.timeout_sec) as resp:
                text = resp.read().decode("utf-8", errors="replace")
            parsed = None
            if text.strip():
                try:
                    parsed = json.loads(text)
                except json.JSONDecodeError:
                    parsed = None
            return {"ok": True, "status": resp.status, "response_text": text, "response_json": parsed}
        except error.HTTPError as exc:
            text = exc.read().decode("utf-8", errors="replace")
            parsed = None
            if text.strip():
                try:
                    parsed = json.loads(text)
                except json.JSONDecodeError:
                    parsed = None
            return {"ok": False, "status": exc.code, "error": text, "response_json": parsed}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _rpc_call(self, *, method: str, params: dict[str, Any], path: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
            "id": str(uuid4()),
        }
        result = self._http_json_post(path=path or self.config.send_path, payload=payload)
        if not result.get("ok"):
            return result

        if result.get("status") == 201 and not (result.get("response_text") or "").strip():
            return {"ok": True, "status": result.get("status"), "result": None}

        envelope = result.get("response_json")
        if not isinstance(envelope, dict):
            return {
                "ok": False,
                "status": result.get("status"),
                "error": "rpc response is not valid json",
                "response_text": result.get("response_text"),
            }

        rpc_error = envelope.get("error")
        if rpc_error:
            return {"ok": False, "status": result.get("status"), "error": rpc_error}

        return {
            "ok": True,
            "status": result.get("status"),
            "result": envelope.get("result"),
            "response_text": result.get("response_text"),
        }

    @staticmethod
    def _resolve_session_key(agent_id: str, session_key: str | None) -> str:
        if session_key and session_key.strip():
            return session_key.strip()
        return f"agent:{agent_id}:main"

    @staticmethod
    def _resolve_agent_id_from_session_key(agent_id: str, session_key: str) -> str:
        parts = [p for p in session_key.split(":") if p]
        if len(parts) >= 3 and parts[0] == "agent":
            return parts[1]
        return agent_id

    @classmethod
    def _is_uuid(cls, value: str | None) -> bool:
        if not value:
            return False
        return bool(cls.UUID_RE.match(value.strip()))

    @classmethod
    def _normalize_openclaw_session_id(cls, value: str | None) -> str | None:
        if not value:
            return None
        normalized = value.strip()
        if not normalized:
            return None
        return normalized if cls._is_uuid(normalized) else None

    @classmethod
    def _extract_openclaw_session_id(cls, payload: Any) -> str | None:
        if isinstance(payload, str):
            return payload.strip() if cls._is_uuid(payload) else None
        if isinstance(payload, dict):
            for key in ("sessionId", "session_id", "sessionID", "conversationId", "conversation_id"):
                value = payload.get(key)
                if isinstance(value, str) and cls._is_uuid(value):
                    return value.strip()

            # Only inspect known session containers. `sessions.send` responses
            # include turn-level UUIDs such as runId; those must not be treated
            # as transcript session ids.
            for key in ("session", "entry", "conversation", "result"):
                nested = cls._extract_openclaw_session_id(payload.get(key))
                if nested:
                    return nested
        if isinstance(payload, list):
            for item in payload:
                nested = cls._extract_openclaw_session_id(item)
                if nested:
                    return nested
        return None

    @classmethod
    def _extract_run_id(cls, payload: Any) -> str | None:
        if isinstance(payload, dict):
            for key in ("runId", "run_id", "runID"):
                value = payload.get(key)
                if isinstance(value, str) and cls._is_uuid(value):
                    return value.strip()
            for key in ("run", "result"):
                nested = cls._extract_run_id(payload.get(key))
                if nested:
                    return nested
        if isinstance(payload, list):
            for item in payload:
                nested = cls._extract_run_id(item)
                if nested:
                    return nested
        return None

    @classmethod
    def _extract_message_text(cls, payload: Any) -> str | None:
        if isinstance(payload, str):
            text = payload.strip()
            return text or None
        if isinstance(payload, dict):
            result = payload.get("result")
            if isinstance(result, dict):
                payloads = result.get("payloads")
                if isinstance(payloads, list):
                    nested = cls._extract_message_text(payloads)
                    if nested:
                        return nested

            for key in ("text", "content", "message", "output", "final", "reply"):
                value = payload.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
                nested = cls._extract_message_text(value)
                if nested:
                    return nested
            choices = payload.get("choices")
            if isinstance(choices, list):
                nested = cls._extract_message_text(choices)
                if nested:
                    return nested
            for value in payload.values():
                if isinstance(value, (dict, list)):
                    nested = cls._extract_message_text(value)
                    if nested:
                        return nested
        if isinstance(payload, list):
            parts: list[str] = []
            for item in payload:
                nested = cls._extract_message_text(item)
                if nested:
                    parts.append(nested)
            if parts:
                return "\n".join(parts).strip()
        return None

    @classmethod
    def _payload_status(cls, payload: Any) -> str | None:
        if isinstance(payload, dict):
            value = payload.get("status")
            if isinstance(value, str) and value.strip():
                return value.strip().lower()
            result = payload.get("result")
            if isinstance(result, (dict, list)):
                nested = cls._payload_status(result)
                if nested:
                    return nested
        if isinstance(payload, list):
            for item in payload:
                nested = cls._payload_status(item)
                if nested:
                    return nested
        return None

    @classmethod
    def _is_started_run_ack(cls, payload: Any) -> bool:
        return cls._payload_status(payload) == "started" and cls._extract_run_id(payload) is not None

    @classmethod
    def _extract_assistant_text_from_message(cls, payload: Any) -> str | None:
        if not isinstance(payload, dict):
            return None
        message = payload.get("message") if isinstance(payload.get("message"), dict) else payload
        role = str(message.get("role", "")).strip().lower()
        if role != "assistant":
            return None
        return cls._extract_message_text(message.get("content")) or cls._extract_message_text(message)

    @classmethod
    def _extract_latest_assistant_text_from_history(cls, payload: Any) -> str | None:
        if isinstance(payload, dict):
            messages = payload.get("messages")
            if isinstance(messages, list):
                for item in reversed(messages):
                    text = cls._extract_assistant_text_from_message(item)
                    if text:
                        return text

            for key in ("history", "result", "conversation", "session"):
                nested = cls._extract_latest_assistant_text_from_history(payload.get(key))
                if nested:
                    return nested

        if isinstance(payload, list):
            for item in reversed(payload):
                text = cls._extract_assistant_text_from_message(item)
                if text:
                    return text
            for item in reversed(payload):
                nested = cls._extract_latest_assistant_text_from_history(item)
                if nested:
                    return nested
        return None

    def _wait_for_started_rpc_turn(
        self,
        *,
        run_id: str,
        session_key: str,
        rpc_path: str,
    ) -> dict[str, Any]:
        timeout_ms = int(self.config.timeout_sec * 1000)
        wait_result = self._rpc_call(
            method="agent.wait",
            params={"runId": run_id, "timeoutMs": timeout_ms},
            path=rpc_path,
        )
        if not wait_result.get("ok"):
            return {
                "ok": False,
                "stage": "agent.wait",
                "session_key": session_key,
                "run_id": run_id,
                "error": wait_result.get("error"),
                "status": wait_result.get("status"),
                "wait_response": wait_result.get("result"),
            }

        wait_payload = wait_result.get("result")
        wait_status = self._payload_status(wait_payload)
        if wait_status in {"timeout", "timed_out", "error", "failed", "cancelled", "canceled"}:
            return {
                "ok": False,
                "stage": "agent.wait",
                "session_key": session_key,
                "run_id": run_id,
                "error": f"run did not finish successfully: {wait_status}",
                "wait_response": wait_payload,
            }

        history_result = self._rpc_call(
            method="chat.history",
            params={"sessionKey": session_key, "limit": 50},
            path=rpc_path,
        )
        if not history_result.get("ok"):
            return {
                "ok": False,
                "stage": "chat.history",
                "session_key": session_key,
                "run_id": run_id,
                "error": history_result.get("error"),
                "status": history_result.get("status"),
                "wait_response": wait_payload,
                "history_response": history_result.get("result"),
            }

        history_payload = history_result.get("result")
        message_text = self._extract_latest_assistant_text_from_history(history_payload)
        if not message_text:
            return {
                "ok": False,
                "stage": "chat.history",
                "session_key": session_key,
                "run_id": run_id,
                "error": "assistant final text not found in chat history",
                "wait_response": wait_payload,
                "history_response": history_payload,
            }

        return {
            "ok": True,
            "stage": "rpc.final",
            "session_key": session_key,
            "run_id": run_id,
            "message_text": message_text,
            "response": {"message_text": message_text, "run": wait_payload},
            "wait_response": wait_payload,
            "history_response": history_payload,
        }

    def _wait_for_started_gateway_turn(
        self,
        *,
        run_id: str,
        session_key: str,
        created_session_id: str | None,
        requested_session_id: str | None,
        created_session: Any,
        send_response: Any,
        stdout: str,
        stderr: str,
    ) -> dict[str, Any]:
        timeout_ms = int(self.config.timeout_sec * 1000)
        wait_result = self._gateway_cli_call(
            "agent.wait",
            {"runId": run_id, "timeoutMs": timeout_ms},
            expect_final=False,
        )
        if not wait_result.get("ok"):
            return {
                "ok": False,
                "stage": "websocket.agent.wait",
                "session_key": session_key,
                "openclaw_session_id": created_session_id,
                "requested_openclaw_session_id": requested_session_id,
                "run_id": run_id,
                "error": wait_result.get("error"),
                "returncode": wait_result.get("returncode"),
                "stdout": wait_result.get("stdout"),
                "stderr": wait_result.get("stderr"),
                "response": wait_result.get("parsed"),
                "send_response": send_response,
                "created_session": created_session,
            }

        wait_payload = wait_result.get("parsed")
        wait_status = self._payload_status(wait_payload)
        if wait_status in {"timeout", "timed_out", "error", "failed", "cancelled", "canceled"}:
            return {
                "ok": False,
                "stage": "websocket.agent.wait",
                "session_key": session_key,
                "openclaw_session_id": created_session_id,
                "requested_openclaw_session_id": requested_session_id,
                "run_id": run_id,
                "error": f"run did not finish successfully: {wait_status}",
                "response": wait_payload,
                "send_response": send_response,
                "created_session": created_session,
                "stdout": stdout,
                "stderr": stderr,
            }

        history_result = self._gateway_cli_call(
            "chat.history",
            {"sessionKey": session_key, "limit": 50},
            expect_final=False,
        )
        if not history_result.get("ok"):
            return {
                "ok": False,
                "stage": "websocket.chat.history",
                "session_key": session_key,
                "openclaw_session_id": created_session_id,
                "requested_openclaw_session_id": requested_session_id,
                "run_id": run_id,
                "error": history_result.get("error"),
                "returncode": history_result.get("returncode"),
                "stdout": history_result.get("stdout"),
                "stderr": history_result.get("stderr"),
                "response": history_result.get("parsed"),
                "wait_response": wait_payload,
                "send_response": send_response,
                "created_session": created_session,
            }

        history_payload = history_result.get("parsed")
        message_text = self._extract_latest_assistant_text_from_history(history_payload)
        if not message_text:
            return {
                "ok": False,
                "stage": "websocket.chat.history",
                "session_key": session_key,
                "openclaw_session_id": created_session_id,
                "requested_openclaw_session_id": requested_session_id,
                "run_id": run_id,
                "error": "assistant final text not found in chat history",
                "response": history_payload,
                "wait_response": wait_payload,
                "send_response": send_response,
                "created_session": created_session,
                "stdout": stdout,
                "stderr": stderr,
            }

        return {
            "ok": True,
            "stage": "websocket.cli",
            "session_key": session_key,
            "openclaw_session_id": created_session_id,
            "requested_openclaw_session_id": requested_session_id,
            "run_id": run_id,
            "message_text": message_text,
            "response": {"message_text": message_text, "run": wait_payload},
            "created_session": created_session,
            "send_response": send_response,
            "wait_response": wait_payload,
            "history_response": history_payload,
            "stdout": stdout,
            "stderr": stderr,
        }

    def _send_via_chat_completions(
        self,
        *,
        agent_id: str,
        message: str,
        session_key: str | None = None,
        path: str | None = None,
    ) -> dict[str, Any]:
        resolved_session_key = self._resolve_session_key(agent_id, session_key)
        response = self._http_json_post(
            path=path or self.config.send_path,
            payload={
                "model": f"openclaw/{agent_id}",
                "messages": [
                    {
                        "role": "user",
                        "content": message,
                    }
                ],
                "stream": False,
                # Keep turn continuity stable across warmup sends.
                "user": resolved_session_key,
            },
        )
        if not response.get("ok"):
            return {
                "ok": False,
                "stage": "chat.completions",
                "session_key": resolved_session_key,
                "error": response.get("error"),
                "status": response.get("status"),
            }

        payload = response.get("response_json")
        if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
            return {
                "ok": False,
                "stage": "chat.completions",
                "session_key": resolved_session_key,
                "error": payload.get("error"),
                "status": response.get("status"),
            }

        return {
            "ok": True,
            "status": response.get("status"),
            "session_key": resolved_session_key,
            "message_text": self._extract_message_text(payload),
            "response": payload,
            "response_text": response.get("response_text"),
        }

    def _send_via_rpc(
        self,
        *,
        agent_id: str,
        message: str,
        session_key: str | None = None,
        path: str | None = None,
    ) -> dict[str, Any]:
        rpc_path = path or self.config.send_path
        resolved_session_key = self._resolve_session_key(agent_id, session_key)
        resolved_agent_id = self._resolve_agent_id_from_session_key(agent_id, resolved_session_key)

        create_result = self._rpc_call(
            method="sessions.create",
            params={
                "key": resolved_session_key,
                "agentId": resolved_agent_id,
            },
            path=rpc_path,
        )
        if not create_result.get("ok"):
            return {
                "ok": False,
                "stage": "sessions.create",
                "session_key": resolved_session_key,
                "error": create_result.get("error"),
                "status": create_result.get("status"),
            }

        send_result = self._rpc_call(
            method="sessions.send",
            params={
                "key": resolved_session_key,
                "message": message,
                "timeoutMs": int(self.config.timeout_sec * 1000),
            },
            path=rpc_path,
        )
        if not send_result.get("ok"):
            return {
                "ok": False,
                "stage": "sessions.send",
                "session_key": resolved_session_key,
                "error": send_result.get("error"),
                "status": send_result.get("status"),
            }

        send_payload = send_result.get("result")
        run_id = self._extract_run_id(send_payload)
        if run_id and self._is_started_run_ack(send_payload):
            final_result = self._wait_for_started_rpc_turn(
                run_id=run_id,
                session_key=resolved_session_key,
                rpc_path=rpc_path,
            )
            final_result["send_response"] = send_payload
            return final_result

        return {
            "ok": True,
            "status": send_result.get("status"),
            "session_key": resolved_session_key,
            "run_id": run_id,
            "message_text": self._extract_message_text(send_payload),
            "response": send_payload,
        }

    def _send_via_websocket_cli(
        self,
        *,
        agent_id: str,
        message: str,
        session_key: str | None = None,
        openclaw_session_id: str | None = None,
    ) -> dict[str, Any]:
        """Send through OpenClaw's Gateway-backed CLI.

        OpenClaw 2026.4.x exposes the agent turn path through its WebSocket
        Gateway. Use `gateway call sessions.create/sessions.send` instead of
        `agent --session-id`: OpenClaw treats session ids as existing transcript
        ids, while session keys are the stable routing buckets that create fresh
        transcript ids when needed.
        """
        resolved_session_key = self._resolve_session_key(agent_id, session_key)
        normalized_session_id = self._normalize_openclaw_session_id(openclaw_session_id)

        create_result = self._gateway_cli_call(
            "sessions.create",
            {
                "key": resolved_session_key,
                "agentId": agent_id,
            },
            expect_final=False,
        )
        if not create_result.get("ok"):
            return {
                "ok": False,
                "stage": "websocket.sessions.create",
                "session_key": resolved_session_key,
                "requested_openclaw_session_id": normalized_session_id,
                "error": create_result.get("error"),
                "returncode": create_result.get("returncode"),
                "stdout": create_result.get("stdout"),
                "stderr": create_result.get("stderr"),
                "response": create_result.get("parsed"),
            }

        created = create_result.get("parsed")
        created_session_id = self._extract_openclaw_session_id(created)
        send_result = self._gateway_cli_call(
            "sessions.send",
            {
                "key": resolved_session_key,
                "message": message,
                "timeoutMs": int(self.config.timeout_sec * 1000),
            },
            expect_final=True,
        )
        if not send_result.get("ok"):
            return {
                "ok": False,
                "stage": "websocket.sessions.send",
                "session_key": resolved_session_key,
                "openclaw_session_id": created_session_id,
                "requested_openclaw_session_id": normalized_session_id,
                "error": send_result.get("error"),
                "returncode": send_result.get("returncode"),
                "stdout": send_result.get("stdout"),
                "stderr": send_result.get("stderr"),
                "response": send_result.get("parsed"),
                "created_session": created,
            }

        stdout = str(send_result.get("stdout", ""))
        stderr = str(send_result.get("stderr", ""))
        parsed = send_result.get("parsed")
        run_id = self._extract_run_id(parsed)
        if run_id and self._is_started_run_ack(parsed):
            return self._wait_for_started_gateway_turn(
                run_id=run_id,
                session_key=resolved_session_key,
                created_session_id=created_session_id,
                requested_session_id=normalized_session_id,
                created_session=created,
                send_response=parsed,
                stdout=stdout,
                stderr=stderr,
            )

        message_text = self._extract_message_text(parsed) if parsed is not None else stdout

        return {
            "ok": True,
            "stage": "websocket.cli",
            "session_key": resolved_session_key,
            "openclaw_session_id": created_session_id,
            "run_id": run_id,
            "message_text": message_text,
            "response": parsed if parsed is not None else stdout,
            "created_session": created,
            "stdout": stdout,
            "stderr": stderr,
        }

    def _gateway_cli_call(self, method: str, params: dict[str, Any], *, expect_final: bool) -> dict[str, Any]:
        timeout_ms = max(1, int(self.config.timeout_sec * 1000))
        cmd = [
            self.config.openclaw_bin,
            "gateway",
            "call",
            method,
            "--params",
            json.dumps(params, ensure_ascii=False),
            "--json",
            "--timeout",
            str(timeout_ms),
        ]
        if expect_final:
            cmd.append("--expect-final")
        ws_url = self._gateway_ws_url()
        if ws_url:
            cmd.extend(["--url", ws_url])
        if self.config.gateway_token and self.config.gateway_token.strip():
            cmd.extend(["--token", self.config.gateway_token.strip()])

        try:
            proc = subprocess.run(
                cmd,
                check=False,
                capture_output=True,
                text=True,
                timeout=self.config.timeout_sec + 15,
            )
        except FileNotFoundError as exc:
            return {
                "ok": False,
                "terminal_error": True,
                "cmd": cmd,
                "error": f"openclaw executable not found: {exc}",
            }
        except subprocess.TimeoutExpired as exc:
            return {
                "ok": False,
                "terminal_error": True,
                "cmd": cmd,
                "error": f"openclaw gateway call timed out after {exc.timeout}s",
                "stdout": exc.stdout,
                "stderr": exc.stderr,
            }

        stdout = (proc.stdout or "").strip()
        stderr = (proc.stderr or "").strip()
        parsed = None
        if stdout:
            try:
                parsed = json.loads(stdout)
            except json.JSONDecodeError:
                parsed = None

        rpc_error = parsed.get("error") if isinstance(parsed, dict) else None
        explicit_false = isinstance(parsed, dict) and parsed.get("ok") is False
        ok = proc.returncode == 0 and not rpc_error and not explicit_false
        return {
            "ok": ok,
            "cmd": cmd,
            "returncode": proc.returncode,
            "stdout": stdout,
            "stderr": stderr,
            "parsed": parsed,
            "error": rpc_error or stderr or (stdout if not ok else None) or "openclaw gateway call failed",
        }

    def _gateway_ws_url(self) -> str | None:
        raw = (self.config.base_url or "").strip()
        if not raw:
            return None
        parsed = parse.urlsplit(raw)
        if parsed.scheme == "http":
            return parse.urlunsplit(("ws", parsed.netloc, parsed.path if parsed.path not in {"", "/"} else "", "", ""))
        if parsed.scheme == "https":
            return parse.urlunsplit(("wss", parsed.netloc, parsed.path if parsed.path not in {"", "/"} else "", "", ""))
        if parsed.scheme in {"ws", "wss"}:
            return raw
        return None

    def healthcheck(self) -> dict[str, Any]:
        if self.mode == "offline":
            return {"ok": True, "mode": "offline"}

        candidate_paths: list[str] = []
        for p in (self.config.health_path, *self.config.extra_health_paths):
            if p and p not in candidate_paths:
                candidate_paths.append(p)

        errors: list[dict[str, str]] = []
        for path in candidate_paths:
            url = self._full_url(path)
            req = request.Request(url, method="GET")
            self._add_auth_header(req)
            try:
                with request.urlopen(req, timeout=self.config.timeout_sec) as resp:
                    payload = resp.read().decode("utf-8", errors="replace")
                return {"ok": True, "status": resp.status, "health_path": path, "payload": payload}
            except error.HTTPError as exc:
                errors.append({"path": path, "error": f"HTTP {exc.code}"})
            except Exception as exc:
                errors.append({"path": path, "error": str(exc)})

        return {"ok": False, "error": "healthcheck failed", "tried_paths": candidate_paths, "details": errors}

    def send_message(
        self,
        *,
        agent_id: str,
        message: str,
        session_key: str | None = None,
        openclaw_session_id: str | None = None,
    ) -> dict[str, Any]:
        if self.mode == "offline":
            return {
                "ok": True,
                "mode": "offline",
                "agent_id": agent_id,
                "session_key": session_key,
                "echo": message,
            }

        if self.config.transport.strip().lower() in {"websocket", "ws", "gateway-cli", "cli"}:
            return self._send_via_websocket_cli(
                agent_id=agent_id,
                message=message,
                session_key=session_key,
                openclaw_session_id=openclaw_session_id,
            )

        normalized_send_path = self.config.send_path.rstrip("/")

        # OpenAI-compatible chat endpoint (default for current OpenClaw gateway HTTP server).
        if normalized_send_path.endswith("/chat/completions"):
            chat_result = self._send_via_chat_completions(
                agent_id=agent_id,
                message=message,
                session_key=session_key,
                path=self.config.send_path,
            )
            if chat_result.get("ok"):
                return chat_result
            if chat_result.get("status") == 404:
                rpc_result = self._send_via_rpc(
                    agent_id=agent_id,
                    message=message,
                    session_key=session_key,
                    path=self.DEFAULT_RPC_SEND_PATH,
                )
                if rpc_result.get("status") == 404:
                    return {
                        "ok": False,
                        "stage": "transport.discovery",
                        "status": 404,
                        "error": self.MISSING_HTTP_ENDPOINT_HINT,
                    }
                return rpc_result
            return chat_result

        # JSON-RPC compatibility path for gateways exposing /api/v1/rpc.
        if normalized_send_path.endswith("/rpc"):
            rpc_result = self._send_via_rpc(
                agent_id=agent_id,
                message=message,
                session_key=session_key,
                path=self.config.send_path,
            )
            if rpc_result.get("ok"):
                return rpc_result
            # Some gateway builds expose only OpenAI-compatible HTTP endpoints.
            if rpc_result.get("status") == 404:
                chat_result = self._send_via_chat_completions(
                    agent_id=agent_id,
                    message=message,
                    session_key=session_key,
                    path=self.DEFAULT_CHAT_SEND_PATH,
                )
                if chat_result.get("status") == 404:
                    return {
                        "ok": False,
                        "stage": "transport.discovery",
                        "status": 404,
                        "error": self.MISSING_HTTP_ENDPOINT_HINT,
                    }
                return chat_result
            return rpc_result

        # Legacy fallback for older HTTP bridge implementations.
        url = self._full_url(self.config.send_path)
        payload = {
            "agentId": agent_id,
            "sessionKey": session_key,
            "message": message,
        }
        body = json.dumps(payload).encode("utf-8")
        req = request.Request(url, data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        self._add_auth_header(req)

        try:
            with request.urlopen(req, timeout=self.config.timeout_sec) as resp:
                text = resp.read().decode("utf-8", errors="replace")
            return {"ok": True, "status": resp.status, "response_text": text}
        except error.HTTPError as exc:
            return {"ok": False, "status": exc.code, "error": exc.read().decode("utf-8", errors="replace")}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
