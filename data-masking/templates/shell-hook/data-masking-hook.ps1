param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet("preprocess", "restore", "status")]
    [string]$Command,

    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Rest
)

$SkillDir = if ($env:DATA_MASKING_SKILL_DIR) {
    $env:DATA_MASKING_SKILL_DIR
} else {
    Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
}

$SaltFile = if ($env:DATA_MASKING_SALT_FILE) {
    $env:DATA_MASKING_SALT_FILE
} else {
    Join-Path $SkillDir "scripts\workspace.salt"
}

$MappingDir = if ($env:DATA_MASKING_MAPPING_DIR) {
    $env:DATA_MASKING_MAPPING_DIR
} else {
    Join-Path $SkillDir "mappings"
}

New-Item -ItemType Directory -Force -Path $MappingDir | Out-Null

if ($Command -eq "status") {
    $saltStatus = if (Test-Path -LiteralPath $SaltFile) { "existing" } else { "will be generated on first preprocess run" }
    Write-Output "Data masking is ready."
    Write-Output "Salt: $SaltFile ($saltStatus)"
    Write-Output "Mapping directory: $MappingDir"
    Write-Output "Keep salt and mapping files local."
    Write-Output "Limitation: this hook masks files routed through it; prompt-level masking requires gateway or external proxy interception."
    exit 0
}

if ($Command -eq "preprocess") {
    $script = Join-Path $SkillDir "scripts\preprocess.py"
    python $script @Rest --salt-file $SaltFile
    exit $LASTEXITCODE
}

if ($Command -eq "restore") {
    $script = Join-Path $SkillDir "scripts\postprocess.py"
    python $script @Rest
    exit $LASTEXITCODE
}
