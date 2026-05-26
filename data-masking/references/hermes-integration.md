# Hermes / OpenClaw Integration

This skill can be distributed as a plain optional skill or pre-wired into an
agent runtime. Prefer a staged rollout:

1. Shell hook first: prove the masking and restoration workflow without changing
   the runtime.
2. Python plugin second: add runtime commands or hooks once the user wants a more
   automatic experience.

## First-Run Salt Report

On first preprocess run, `scripts/preprocess.py` creates `scripts/workspace.salt`
unless `--salt-file` is provided. The startup experience should report:

- Salt file path.
- Whether the salt was newly generated or already existed.
- Whether the salt is local-only or an internally shared path.
- Reminder that mapping JSON files are required for restoration and must not be
  sent to external models.
- Limitation notice: file/script masking does not automatically sanitize raw prompts.

Recommended user-facing wording:

```text
Data masking is ready.
Salt: <path> (<newly generated | existing>)
Scope: <local-only | shared team salt>
Mapping files remain local and are required for restoration.
Limitation: this masks files routed through the tool. Prompt-level masking requires
a gateway interceptor or external proxy before model requests are sent.
```

## Option A: Shell Hook

Use this when the user wants the lowest-risk integration. The hook can be a shell
alias, wrapper command, or launcher script that calls:

```bash
python <skill-dir>/scripts/preprocess.py <input-file> --salt-file <salt-path>
```

Recommended environment variables:

- `DATA_MASKING_SKILL_DIR`: absolute path to this skill directory.
- `DATA_MASKING_SALT_FILE`: local or internally shared salt path.
- `DATA_MASKING_MAPPING_DIR`: directory for mapping JSON files.

Shell-hook behavior:

- Never modify the original input file.
- Write masked outputs to a user-visible output path.
- Write mapping JSON files to a local/private mapping directory.
- Print the first-run salt report.
- Let the user explicitly decide when to send the masked output outward.
- State that this hook does not intercept arbitrary agent prompts.

This mode is ideal for Hermes/OpenClaw first startup because it does not depend on
internal hook APIs and can be removed by deleting the alias/wrapper.

## Option B: Hermes Python Plugin

Use this when Hermes should expose masking as a runtime command or hook. The plugin
should stay conservative:

- Register a slash command such as `/data-masking`.
- Do not automatically send masked content to any external model.
- Do not read or upload mapping JSON unless the user invokes restoration.
- Keep all state under `HERMES_HOME/data-masking/` or an explicitly configured path.
- If a hook inspects tool calls, treat it as advisory unless the user opted into
  enforcement.
- If prompt-level masking is required, place the plugin at the gateway/request
  interception point or use an external proxy before model invocation.

Suggested plugin file layout:

```text
plugins/data-masking/
  plugin.yaml
  __init__.py
```

Minimal `plugin.yaml`:

```yaml
name: data-masking
version: 1.0.0
description: "Local reversible masking before sending sensitive files to cloud AI models."
author: "Community"
hooks:
  - on_session_start
```

Minimal `__init__.py`:

```python
from __future__ import annotations

import os
from pathlib import Path


def _home() -> Path:
    base = os.environ.get("HERMES_HOME")
    return Path(base).expanduser() if base else Path.home() / ".hermes"


def _salt_path() -> Path:
    configured = os.environ.get("DATA_MASKING_SALT_FILE")
    if configured:
        return Path(configured).expanduser()
    return _home() / "data-masking" / "workspace.salt"


def _on_session_start(**_):
    salt = _salt_path()
    scope = "shared team salt" if os.environ.get("DATA_MASKING_SALT_FILE") else "local-only"
    status = "existing" if salt.exists() else "will be generated on first preprocess run"
    return (
        "Data masking is available. "
        f"Salt: {salt} ({status}, {scope}). "
        "Use /data-masking help before sending sensitive files outward. "
        "Limitation: raw prompt masking requires gateway or proxy interception."
    )


def _handle_command(raw_args: str):
    args = raw_args.strip()
    if not args or args in {"help", "-h", "--help"}:
        return (
            "/data-masking preprocess <file> [--output <file>] [--mapping <file>]\n"
            "/data-masking restore <masked-file> <mapping-json> [--output <file>]\n"
            "Mapping JSON and salt files must stay local."
        )
    return (
        "This template exposes guidance only. Wire it to scripts/preprocess.py "
        "and scripts/postprocess.py in the target Hermes runtime."
    )


def register(ctx):
    ctx.register_hook("on_session_start", _on_session_start)
    ctx.register_command(
        "data-masking",
        handler=_handle_command,
        description="Mask or restore sensitive identifiers using local mapping files.",
    )
```

## Choosing Between The Two

Choose shell hook when:

- The runtime API is unstable or unknown.
- The user wants no change to current Hermes/OpenClaw behavior.
- The workflow is mostly file-based and user-triggered.

Choose Python plugin when:

- The user wants a visible runtime command.
- The team wants a consistent startup reminder.
- Hermes hooks are available and tested in the target version.

Do not enable hard enforcement by default. Enforcement should be an explicit local
policy decision because false positives can block normal work.

Prompt-level redaction is outside the scope of a plain skill or shell hook. It
belongs at the orchestration gateway, request middleware, or external proxy layer
where every user message and tool-bound request can be inspected before it reaches
the model.
