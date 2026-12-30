import json
from pathlib import Path

import pytest
import requests
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from typer.testing import CliRunner

from agent_obs import __version__
from agent_obs.cli import app

runner = CliRunner()


def test_cli_version_flag_outputs_package_version() -> None:
    result = runner.invoke(app, ["--version"])

    assert result.exit_code == 0
    assert __version__ in result.stdout


def test_cli_ingest_reads_stdin_and_emits_merged_json(tmp_path: Path) -> None:
    transcript_dir = tmp_path / "brain"
    session_id = "cli-session-01"
    transcript_file = transcript_dir / session_id / "transcript_full.jsonl"
    transcript_file.parent.mkdir(parents=True, exist_ok=True)
    transcript_file.write_text(
        json.dumps(
            {
                "step_index": 0,
                "type": "PLANNER_RESPONSE",
                "thinking": "Check CLI stdin plumbing.",
                "content": "CLI works.",
                "input_tokens": 50,
                "output_tokens": 10,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    hook_stdin = json.dumps(
        {
            "session_id": session_id,
            "hook_event_name": "AfterAgent",
            "modelName": "gemini-2.5-pro",
            "cwd": "/workspace/cli-test",
        }
    )
    env = {
        "HOME": str(tmp_path / "home"),
        "AGENT_OBS_TRANSCRIPT_DIR": str(transcript_dir),
        "AGENT_OBS_STATE_DIR": str(tmp_path / ".agent-observability"),
    }

    result = runner.invoke(app, ["ingest", "--offset", "0"], input=hook_stdin, env=env)

    assert result.exit_code == 0
    parsed = json.loads(result.stdout)
    assert parsed["next_offset"] == transcript_file.stat().st_size
    assert parsed["event"]["session_id"] == "cli-session-01"
    assert parsed["event"]["model_name"] == "gemini-2.5-pro"
    assert parsed["event"]["workspace"] == "/workspace/cli-test"
    assert parsed["event"]["thinking_traces"] == ["Check CLI stdin plumbing."]


def test_cli_ingest_exits_nonzero_when_env_or_payload_invalid(tmp_path: Path) -> None:
    missing_env_result = runner.invoke(
        app,
        ["ingest"],
        input='{"session_id": "s1", "hook_event_name": "AfterAgent"}',
        env={"HOME": str(tmp_path / "home"), "AGENT_OBS_TRANSCRIPT_DIR": ""},
    )
    assert missing_env_result.exit_code != 0

    bad_payload_result = runner.invoke(
        app,
        ["ingest"],
        input="not-valid-json",
        env={
            "HOME": str(tmp_path / "home"),
            "AGENT_OBS_TRANSCRIPT_DIR": str(tmp_path / "brain"),
            "AGENT_OBS_STATE_DIR": str(tmp_path / ".agent-observability"),
        },
    )
    assert bad_payload_result.exit_code != 0


def test_cli_show_paths_flag_and_subcommand_display_resolved_xdg_paths(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    env = {
        "HOME": str(fake_home),
        "PHOENIX_COLLECTOR_ENDPOINT": "http://localhost:6006/v1/traces",
    }

    for args in (["--show-paths"], ["paths"]):
        result = runner.invoke(app, args, env=env)
        assert result.exit_code == 0
        assert str(fake_home / ".config" / "agent-obs" / ".env") in result.stdout
        assert str(fake_home / ".local" / "state" / "agent-obs" / "buffer.db") in result.stdout
        assert str(fake_home / ".local" / "state" / "agent-obs" / "phoenix") in result.stdout
        assert str(fake_home / ".cache" / "agent-obs") in result.stdout
        assert "http://localhost:6006/v1/traces" in result.stdout


def test_cli_ingest_export_flag_sends_otlp_spans_to_phoenix_endpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_requests: list[requests.PreparedRequest] = []

    def fake_send(
        self: requests.Session,
        request: requests.PreparedRequest,
        **kwargs: object,
    ) -> requests.Response:
        _ = (self, kwargs)
        captured_requests.append(request)
        resp = requests.Response()
        resp.status_code = 200
        resp._content = b""
        resp.request = request
        return resp

    monkeypatch.setattr(requests.Session, "send", fake_send)

    transcript_dir = tmp_path / "brain"
    session_id = "cli-export-01"
    transcript_file = transcript_dir / session_id / "transcript_full.jsonl"
    transcript_file.parent.mkdir(parents=True, exist_ok=True)
    transcript_file.write_text(
        json.dumps(
            {
                "step_index": 0,
                "type": "PLANNER_RESPONSE",
                "thinking": "Verify CLI --export flag.",
                "content": "Exported to Phoenix.",
                "input_tokens": 80,
                "output_tokens": 20,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    hook_stdin = json.dumps(
        {
            "session_id": session_id,
            "hook_event_name": "AfterAgent",
            "modelName": "gemini-2.5-pro",
            "cwd": "/workspace/export-test",
        }
    )
    env = {
        "HOME": str(tmp_path / "home"),
        "AGENT_OBS_TRANSCRIPT_DIR": str(transcript_dir),
        "PHOENIX_COLLECTOR_ENDPOINT": "http://phoenix.local:6006/v1/traces",
        "PHOENIX_PROJECT_NAME": "cli-export-proj",
    }

    result = runner.invoke(app, ["ingest", "--export"], input=hook_stdin, env=env)

    assert result.exit_code == 0
    assert len(captured_requests) == 1
    assert captured_requests[0].url == "http://phoenix.local:6006/v1/traces"
    assert isinstance(captured_requests[0].body, bytes)

    otlp_req = ExportTraceServiceRequest()
    otlp_req.ParseFromString(captured_requests[0].body)
    spans = otlp_req.resource_spans[0].scope_spans[0].spans
    assert len(spans) == 2
