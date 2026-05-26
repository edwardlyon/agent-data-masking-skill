# agent-data-masking-skill

Local reversible data masking for AI-agent workflows.

`agent-data-masking-skill` helps you prepare sensitive files before sending them to
cloud AI models. It replaces identifiers such as organization names, personal
names, contract numbers, phone numbers, emails, identity numbers, passport numbers,
and bank card numbers with stable placeholders, while keeping the restoration
mapping on your local machine.

This project is designed for agent ecosystems such as Hermes, OpenClaw, Codex-style
skills, and other local AI workbenches that need a practical privacy boundary before
content leaves the local environment.

## What It Does

- Masks sensitive identifiers in `.txt`, `.csv`, `.xlsx`, `.docx`, and `.json`.
- Generates a local mapping table for later restoration.
- Restores masked model outputs back to the original identifiers.
- Creates deterministic placeholders using a local salt file.
- Supports local-only use, team-shared salts, shell-hook integration, and Hermes
  Python plugin integration.
- Keeps source files untouched by default.

Example:

```text
Before:
Example Logistics Ltd. signed contract AB-20240526 with Zhang San.
Phone 13812345678, email demo@example.com.

After:
ENT_39f505df_d0ca87c0 signed contract CNT_62294f4e_ca2008cb with PER_35f8fc67_3a41d0e4.
Phone TEL_8563a8b4_..., email EML_64ea8d98_...
```

## What It Is Not

This is **reversible pseudonymization**, not strong encryption.

It is intended to reduce accidental exposure when working with cloud AI models, but
it is not a substitute for legal, security, or compliance review. Do not use it as
the sole control for highly regulated data without additional safeguards.

Important limitation:

This skill masks files and command inputs that are explicitly routed through its
scripts. It does **not** automatically sanitize every raw prompt a user types into
an agent. If you need prompt-level masking, implement interception at the
orchestration gateway, request middleware, or external proxy layer before model
requests are sent.

## Repository Layout

```text
agent-data-masking-skill/
  README.md
  data-masking/
    SKILL.md
    agents/
      openai.yaml
    references/
      hermes-integration.md
    scripts/
      preprocess.py
      postprocess.py
      custom_entities.txt
    templates/
      shell-hook/
      hermes-python-plugin/
  data-masking-public-release.skill
```

## Installation

Clone the repository:

```bash
git clone https://github.com/<your-org-or-user>/agent-data-masking-skill.git
cd agent-data-masking-skill
```

Install optional Python dependencies depending on the file formats you need:

```bash
pip install openpyxl python-docx
```

No dependency is needed for plain `.txt`, `.csv`, and `.json` files beyond the
Python standard library.

## Quick Start

Mask a file:

```bash
python data-masking/scripts/preprocess.py input.txt \
  --output input_masked.txt \
  --mapping mapping_input.json
```

Send only `input_masked.txt` to the external model.

Restore the model output:

```bash
python data-masking/scripts/postprocess.py model_output_masked.txt mapping_input.json \
  --output model_output_restored.txt
```

Preview detection without writing masked output:

```bash
python data-masking/scripts/preprocess.py input.txt --dry-run
```

## Entity Types

Default entity types:

```text
company,person,contract,idcard,passport,bankcard,phone,email
```

You can override them:

```bash
python data-masking/scripts/preprocess.py input.docx \
  --entities company,person,phone,email
```

Supported placeholders:

| Entity | Placeholder | Notes |
|---|---|---|
| Company or organization | `ENT_...` | Heuristic matching for organization suffixes |
| Person | `PER_...` | Chinese-name heuristic matching |
| Contract/reference number | `CNT_...` | Letter-number patterns |
| Project label | `PRJ_...` | Requires `project` in `--entities` |
| Chinese ID card | `IDC_...` | Uses checksum validation |
| Passport | `PSP_...` | China passport plus contextual foreign passport patterns |
| Bank card | `BNK_...` | Uses Luhn validation |
| Phone | `TEL_...` | Mainland China mobile patterns |
| Email | `EML_...` | Standard email pattern |

## Salt And Mapping Files

The salt controls deterministic placeholder generation:

- Same source value + same salt = same placeholder.
- Different salt = different placeholder.
- Salt is not enough to restore values.
- The mapping JSON is required for restoration.

First run behavior:

- The public package does not include a real `workspace.salt`.
- If no `--salt-file` is provided, the first preprocess run creates
  `data-masking/scripts/workspace.salt`.
- If you provide `--salt-file`, that file is used or created instead.

Local-only use:

```bash
python data-masking/scripts/preprocess.py input.xlsx
```

Team-shared placeholders:

```bash
python data-masking/scripts/preprocess.py input.xlsx \
  --salt-file /secure/team/data-masking/workspace.salt
```

Use a shared salt only through an approved internal secret or document-control
channel. Never publish a real salt, mapping JSON, checkpoint, restore log, or source
file containing sensitive data.

## Mapping Table

The mapping JSON is local and reversible:

```json
{
  "session_id": "mask_20260526_153350",
  "created_at": "2026-05-26T15:33:50",
  "source_file": "input.txt",
  "entity_count": 3,
  "status": "completed",
  "mappings": {
    "ENT_39f505df_d0ca87c0": "Example Logistics Ltd.",
    "CNT_62294f4e_ca2008cb": "AB-20240526",
    "TEL_8563a8b4_...": "13812345678"
  }
}
```

Treat this file as sensitive. Anyone with the mapping can restore the masked
identifiers.

## Custom Entities

Add terms that must always be masked to:

```text
data-masking/scripts/custom_entities.txt
```

One term per line:

```text
Example Logistics Ltd.
Example Project Alpha
Zhang San
```

Keep real project-specific names in your private working copy, not in a public fork
or package.

## Hermes And OpenClaw Integration

The skill includes two integration templates.

### Option A: Shell Hook

Use this for the safest first rollout. It does not patch the runtime.

Template:

```text
data-masking/templates/shell-hook/data-masking-hook.ps1
```

Example:

```powershell
$env:DATA_MASKING_SKILL_DIR="C:\path\to\agent-data-masking-skill\data-masking"
$env:DATA_MASKING_SALT_FILE="C:\secure\data-masking\workspace.salt"
$env:DATA_MASKING_MAPPING_DIR="C:\secure\data-masking\mappings"

.\data-masking\templates\shell-hook\data-masking-hook.ps1 status
.\data-masking\templates\shell-hook\data-masking-hook.ps1 preprocess .\input.docx --output .\input_masked.docx
```

### Option B: Hermes Python Plugin

Use this when you want Hermes to expose a `/data-masking` command and startup
status message.

Template:

```text
data-masking/templates/hermes-python-plugin/
```

The template registers:

- `on_session_start` startup status.
- `/data-masking status`
- `/data-masking preprocess <file>`
- `/data-masking restore <masked-file> <mapping-json>`

This template is intentionally conservative. It routes explicit files through the
masking scripts. It does not automatically intercept every user prompt.

For prompt-level masking, place redaction at the gateway, request middleware, or
external proxy layer so every message can be inspected before it reaches a model.

See:

```text
data-masking/references/hermes-integration.md
```

## Publishing The `.skill` Package

The release package is:

```text
data-masking-public-release.skill
```

It should contain:

- `SKILL.md`
- `agents/openai.yaml`
- `references/hermes-integration.md`
- `scripts/preprocess.py`
- `scripts/postprocess.py`
- `scripts/custom_entities.txt`
- `templates/shell-hook/`
- `templates/hermes-python-plugin/`

It should not contain:

- `workspace.salt`
- Mapping JSON files
- Restore logs
- Checkpoint files
- `__pycache__`
- `.pyc`
- Real business samples

## Security Checklist Before Release

Before publishing a new release, check:

```bash
# No generated salt
find data-masking -name "workspace.salt"

# No Python cache
find data-masking -name "__pycache__" -o -name "*.pyc"

# No mapping or restore artifacts
find data-masking -name "mapping_*.json" -o -name "*.restore_log.json" -o -name "*.checkpoint.json"
```

On Windows PowerShell:

```powershell
Get-ChildItem data-masking -Recurse -Force |
  Where-Object {
    $_.Name -eq "workspace.salt" -or
    $_.Name -eq "__pycache__" -or
    $_.Extension -eq ".pyc" -or
    $_.Name -like "mapping_*.json" -or
    $_.Name -like "*.restore_log.json" -or
    $_.Name -like "*.checkpoint.json"
  }
```

## Known Limitations

- Heuristic entity detection can miss identifiers or create false positives.
- `.docx` identifiers split across multiple Word runs may require manual review.
- This tool preserves ordinary business numbers by default; it only masks numbers
  detected as sensitive identifiers.
- Mapping files must be retained to restore values.
- Prompt-level redaction requires gateway or proxy integration outside this skill.

## Suggested `.gitignore`

```gitignore
# Local data-masking state
data-masking/scripts/workspace.salt
*.restore_log.json
*.checkpoint.json
mapping_*.json
mappings/

# Python cache
__pycache__/
*.pyc

# Local sensitive samples
samples/private/
tmp/
```

## License

MIT. See [LICENSE](LICENSE).

## Disclaimer

This project is provided as a workflow aid for local masking and restoration. You
are responsible for deciding whether it satisfies your legal, contractual, and
security requirements.
