"""Typer CLI entrypoint for zero-intrusion agent observability."""

from __future__ import annotations

import json
import sys
from typing import Annotated

import typer

from agent_obs import __version__
from agent_obs.config import ConfigError, ObservabilityConfig
from agent_obs.ingestion import IngestionError, ingest_hook_event

app = typer.Typer(
    name="agent-obs",
    help="Zero-intrusion observability CLI for local Gemini CLI and agent sessions.",
    no_args_is_help=True,
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"agent-obs {__version__}")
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
) -> None:
    """Agent observability CLI root command."""


@app.command("ingest")
def ingest(
    offset: Annotated[
        int,
        typer.Option("--offset", help="Starting byte offset in transcript_full.jsonl."),
    ] = 0,
) -> None:
    """Read a lifecycle hook JSON payload from stdin and emit merged turn/tool JSON."""
    try:
        config = ObservabilityConfig.from_env()
        raw_payload = sys.stdin.read()
        result = ingest_hook_event(raw_payload, config=config, byte_offset=offset)
    except (ConfigError, IngestionError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(json.dumps(result.to_dict()))
