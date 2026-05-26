---
name: data-masking
description: >
  Local data masking and restoration skill for preparing sensitive files before
  sending them to cloud AI models. Use when the user asks to redact, pseudonymize,
  mask, encode, or restore identifiers in xlsx, csv, docx, txt, or json files.
  Supports reversible local mapping tables for organizations, people, contracts,
  projects, ID numbers, passports, bank cards, phone numbers, and email addresses.
---

# Data Masking

Use this skill to create a local privacy boundary before sending files or text to an
external model. It replaces sensitive identifiers with stable placeholders such as
`ENT_4f2a91c0_b83d5e12`, keeps the mapping table local, and can later restore the
real values from that mapping table.

This is **reversible pseudonymization**, not strong encryption. It is designed for
auditable workflow control, not for publishing protected data.

## When To Use

Use this skill when a task involves:

- Sending sensitive documents, spreadsheets, transcripts, diligence files, or case
  materials to a cloud AI model.
- Replacing company names, people, contract numbers, project names, identity
  numbers, passports, bank cards, phone numbers, or email addresses.
- Restoring a model-generated result back to real names using a local mapping table.
- Creating an audit trail for what was masked and when.

Do not use it when the content has no real identifiers, when the user only wants a
generic template, or when irreversible anonymization is required.

## Workflow

1. Run `preprocess.py` on the source file.
2. Review the masked output and the local mapping JSON.
3. Send only the masked file/content to the external model.
4. Run `postprocess.py` on the model output with the same mapping JSON to restore
   identifiers.
5. Keep mapping files and salt files local and access-controlled.

## First Startup Choices

For Hermes or OpenClaw distributions, offer the user one of two startup modes:

| Mode | Best for | Behavior |
|---|---|---|
| Shell hook | First trial, conservative rollout, no runtime patching | Adds a command/wrapper that runs local masking before the user sends files outward |
| Python plugin | Deeper Hermes integration | Registers runtime hooks or commands so masking guidance can appear inside the agent workflow |

Start with the shell hook unless the user explicitly wants automatic runtime
integration. Move to the Python plugin path only after confirming the local masking
workflow and salt storage location.

Initialization must include a limitation notice: this skill masks files and command
inputs that are explicitly routed through its scripts. It does **not** automatically
mask every prompt the user types into an agent. Prompt-level masking requires an
orchestration-layer gateway interceptor or an external proxy in front of the model
request path.

See `references/hermes-integration.md` for implementation notes and the included
templates:

- `templates/shell-hook/data-masking-hook.ps1`
- `templates/hermes-python-plugin/`

## Preprocess

```bash
python scripts/preprocess.py <input-file> [options]
```

Common options:

- `--output <path>`: masked output file. Defaults to `<name>_masked.<ext>`.
- `--mapping <path>`: local mapping table. Defaults to `mapping_<session>.json`.
- `--session <name>`: audit session name.
- `--entities <list>`: comma-separated entity types. Defaults to
  `company,person,contract,idcard,passport,bankcard,phone,email`.
- `--salt-file <path>`: explicit salt file for deterministic placeholders across
  a team or workspace.
- `--dry-run`: preview detected entities without writing masked output.
- `--resume`: resume from a checkpoint created during an interrupted run.

Supported entity types:

| Type | Meaning | Placeholder |
|---|---|---|
| `company` | Organizations and company names | `ENT_...` |
| `person` | Chinese personal names by heuristic surname matching | `PER_...` |
| `contract` | Contract or reference numbers | `CNT_...` |
| `project` | Project labels after project keywords | `PRJ_...` |
| `idcard` | Chinese resident identity numbers with checksum validation | `IDC_...` |
| `passport` | Passport numbers | `PSP_...` |
| `bankcard` | Bank card numbers with Luhn validation | `BNK_...` |
| `phone` | Mainland China mobile numbers | `TEL_...` |
| `email` | Email addresses | `EML_...` |

## Postprocess

```bash
python scripts/postprocess.py <masked-output-file> <mapping-json> [options]
```

Common options:

- `--output <path>`: restored output file. Defaults to `<name>_restored.<ext>`.
- `--partial`: allow unknown placeholders to remain unchanged instead of failing.

Postprocess does not need the salt file. It restores from the mapping JSON generated
during preprocess.

## Salt And Mapping Security

The salt controls deterministic placeholder generation. It is sensitive operational
metadata, but it is not enough by itself to restore masked documents. The mapping
JSON is more sensitive because it directly contains `placeholder -> real value`
pairs.

First run behavior:

- This public skill does **not** ship with `scripts/workspace.salt`.
- On first preprocess run, the script creates `scripts/workspace.salt` locally.
- The same source value plus the same salt always produces the same placeholder.
- If the salt file changes, future placeholders will change, but old files can still
  be restored with their original mapping JSON.

Internal sharing:

- For one person's local workflow, keep the generated `workspace.salt` private.
- For a team that needs consistent placeholders across multiple machines, create
  one shared salt file and pass it with `--salt-file <path>`.
- Share salt files only through an approved internal secret or document-control
  channel.
- Never publish a real workspace salt, mapping JSON, masked source plus mapping,
  or audit logs.
- If a salt is exposed, rotate it for future work. Existing restored workflows remain
  dependent on their already-created mapping JSON files.

Recommended storage:

- Keep mapping files outside folders that sync to public repositories.
- Restrict access to the mapping JSON to people allowed to see the original data.
- Treat `*.restore_log.json`, `*.checkpoint.json`, mapping JSON, and salt files as
  internal artifacts.

## Custom Entities

Add forced replacements to `scripts/custom_entities.txt`, one value per line.
Custom entities are applied before automatic detection and are useful for domain
terms or names that the heuristic detector misses.

Use generic examples in public distributions. Put real organization or person names
only in local working copies.

## File Support

| Format | Scope | Notes |
|---|---|---|
| `.txt` | Whole text | UTF-8 input recommended |
| `.csv` | All cell text | Numeric business values are preserved unless detected as sensitive identifiers |
| `.xlsx` | String cells across all sheets | Formulas and ordinary numeric values are preserved |
| `.docx` | Paragraph and table runs | Some identifiers split across Word runs may require manual review |
| `.json` | All string values | Keys and structure are preserved |

## Review Checklist

Before sending masked content externally:

- Run `--dry-run` for unfamiliar files.
- Open the masked file and check for obvious missed identifiers.
- Confirm the mapping JSON and salt file stayed local.
- Do not send the mapping JSON, salt file, checkpoint, or restore log to the model.

After restoring:

- Review unknown placeholders if `--partial` was used.
- Store the restored output according to the original data classification.
- Delete temporary masked files if they are no longer needed.
