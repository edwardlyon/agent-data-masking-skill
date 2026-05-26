from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def _home() -> Path:
    base = os.environ.get("HERMES_HOME")
    return Path(base).expanduser() if base else Path.home() / ".hermes"


def _skill_dir() -> Path:
    configured = os.environ.get("DATA_MASKING_SKILL_DIR")
    if configured:
        return Path(configured).expanduser()
    return Path(__file__).resolve().parent


def _salt_path() -> Path:
    configured = os.environ.get("DATA_MASKING_SALT_FILE")
    if configured:
        return Path(configured).expanduser()
    return _home() / "data-masking" / "workspace.salt"


def _mapping_dir() -> Path:
    configured = os.environ.get("DATA_MASKING_MAPPING_DIR")
    if configured:
        return Path(configured).expanduser()
    return _home() / "data-masking" / "mappings"


def _first_run_report() -> str:
    salt = _salt_path()
    scope = "shared team salt" if os.environ.get("DATA_MASKING_SALT_FILE") else "local-only"
    status = "existing" if salt.exists() else "will be generated on first preprocess run"
    return (
        "Data masking is available. "
        f"Salt: {salt} ({status}, {scope}). "
        f"Mapping directory: {_mapping_dir()}. "
        "Keep salt and mapping files local. "
        "Limitation: this plugin masks files routed through /data-masking; "
        "prompt-level masking requires gateway or external proxy interception."
    )


def _run_script(script_name: str, argv: list[str]) -> str:
    script = _skill_dir() / "scripts" / script_name
    if not script.exists():
        return f"Data masking script not found: {script}"
    _mapping_dir().mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(script), *argv]
    proc = subprocess.run(cmd, text=True, capture_output=True, check=False)
    output = "\n".join(part for part in [proc.stdout, proc.stderr] if part)
    if proc.returncode:
        return f"Command failed with exit code {proc.returncode}:\n{output}"
    return output or "Done."


def _on_session_start(**_):
    return _first_run_report()


def _handle_command(raw_args: str):
    args = raw_args.strip().split()
    if not args or args[0] in {"help", "-h", "--help"}:
        return (
            "/data-masking status\n"
            "/data-masking preprocess <file> [extra preprocess args]\n"
            "/data-masking restore <masked-file> <mapping-json> [extra restore args]\n"
            "Mapping JSON and salt files must stay local. "
            "Raw prompt masking requires gateway or external proxy interception."
        )

    sub = args[0]
    rest = args[1:]

    if sub == "status":
        return _first_run_report()

    if sub == "preprocess":
        if not rest:
            return "Usage: /data-masking preprocess <file> [extra preprocess args]"
        if "--salt-file" not in rest:
            rest = [*rest, "--salt-file", str(_salt_path())]
        return _run_script("preprocess.py", rest)

    if sub in {"restore", "postprocess"}:
        if len(rest) < 2:
            return "Usage: /data-masking restore <masked-file> <mapping-json> [extra restore args]"
        return _run_script("postprocess.py", rest)

    return "Unknown subcommand. Use /data-masking help."


def register(ctx):
    ctx.register_hook("on_session_start", _on_session_start)
    ctx.register_command(
        "data-masking",
        handler=_handle_command,
        description="Mask or restore sensitive identifiers using local mapping files.",
    )
