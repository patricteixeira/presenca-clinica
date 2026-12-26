# Prefira PRESENCA_RESTORE_URL injetada no processo para evitar segredos no histórico.
param(
    [Parameter(Mandatory = $true)][string]$BackupPath,
    [string]$TargetDatabaseUrl = $env:PRESENCA_RESTORE_URL,
    [switch]$CreateTarget
)

$ErrorActionPreference = "Stop"
$previousUrl = $env:PRESENCA_RESTORE_URL
$parameters = @("restore", $BackupPath)
if ($CreateTarget) { $parameters += "--create-target" }
try {
    $env:PRESENCA_RESTORE_URL = $TargetDatabaseUrl
    & python (Join-Path $PSScriptRoot "postgres_transfer.py") @parameters
    if ($LASTEXITCODE -ne 0) { throw "Restauração interrompida." }
}
finally {
    $env:PRESENCA_RESTORE_URL = $previousUrl
}
