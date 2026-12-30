"""Typer CLI entrypoint for zero-intrusion agent observability."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated

import typer

from agent_obs import __version__
from agent_obs.buffer import (
    flush_pending_spans,
    handle_lifecycle_hook,
    prune_stale_records,
)
from agent_obs.config import ConfigError, ObservabilityConfig
from agent_obs.ingestion import IngestionError, ingest_hook_event
from agent_obs.installer import (
    InstallerError,
    install_gemini_hooks,
    resolve_gemini_settings_path,
)
from agent_obs.telemetry import export_merged_event

app = typer.Typer(
    name="agent-obs",
    help="Zero-intrusion observability CLI for local Gemini CLI and agent sessions.",
    no_args_is_help=True,
)


def _emit_paths() -> None:
    try:
        config = ObservabilityConfig.from_env()
    except ConfigError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    lines = (
        f"Config file:      {config.config_file}",
        f"SQLite buffer DB: {config.sqlite_path}",
        f"Phoenix data dir: {config.phoenix_data_dir}",
        f"Cache dir:        {config.cache_dir}",
        f"Phoenix endpoint: {config.phoenix_endpoint}",
    )
    typer.echo("\n".join(lines))


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"agent-obs {__version__}")
        raise typer.Exit()


def _show_paths_callback(value: bool) -> None:
    if value:
        _emit_paths()
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            help="Show package version and exit.",
            callback=_version_callback,
            is_eager=True,
        ),
    ] = False,
    show_paths: Annotated[
        bool,
        typer.Option(
            "--show-paths",
            help="Print resolved XDG paths and target Phoenix endpoint, then exit.",
            callback=_show_paths_callback,
            is_eager=True,
        ),
    ] = False,
) -> None:
    """Agent observability CLI root command."""


@app.command("paths")
def paths() -> None:
    """Print resolved XDG paths and target Phoenix OTLP endpoint."""
    _emit_paths()


@app.command("ingest")
def ingest(
    offset: Annotated[
        int,
        typer.Option("--offset", help="Starting byte offset in transcript_full.jsonl."),
    ] = 0,
    export: Annotated[
        bool,
        typer.Option("--export/--no-export", help="Export OpenInference spans via OTLP/HTTP."),
    ] = False,
) -> None:
    """Read a lifecycle hook JSON payload from stdin and emit merged turn/tool JSON."""
    try:
        config = ObservabilityConfig.from_env()
        raw_payload = sys.stdin.read()
        result = ingest_hook_event(raw_payload, config=config, byte_offset=offset)
        if export:
            export_merged_event(result.event, config=config)
    except (ConfigError, IngestionError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(json.dumps(result.to_dict()))


@app.command("hook")
def hook() -> None:
    """Process one ephemeral lifecycle hook subprocess using SQLite state & buffer."""
    try:
        config = ObservabilityConfig.from_env()
        raw_payload = sys.stdin.read()
        outcome = handle_lifecycle_hook(raw_payload, config=config)
    except (ConfigError, IngestionError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(json.dumps(outcome.to_dict()))


@app.command("flush")
def flush() -> None:
    """Flush queued offline spans from buffer.db to Arize Phoenix."""
    try:
        config = ObservabilityConfig.from_env()
        flushed = flush_pending_spans(config=config)
    except ConfigError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(json.dumps({"flushed_spans": flushed}))


@app.command("prune")
def prune(
    days: Annotated[
        int,
        typer.Option("--days", help="Prune buffered records older than N days."),
    ] = 7,
) -> None:
    """Prune stale buffered spans and inactive session cursors from buffer.db."""
    try:
        config = ObservabilityConfig.from_env()
        pruned = prune_stale_records(config=config, days=days)
    except (ConfigError, ValueError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(json.dumps({"pruned_records": pruned, "days": days}))


@app.command("install")
def install(
    settings_path: Annotated[
        Path | None,
        typer.Option("--settings-path", help="Override target Gemini CLI settings.json path."),
    ] = None,
) -> None:
    """Idempotently register agent-obs lifecycle hooks in Gemini CLI settings.json."""
    try:
        ObservabilityConfig.from_env()
        target_path = settings_path if settings_path is not None else resolve_gemini_settings_path()
        changed = install_gemini_hooks(target_path)
    except (ConfigError, InstallerError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(json.dumps({"settings_path": str(target_path), "updated": changed}))
