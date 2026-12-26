# Recebe PRESENCA_DATABASE_URL no ambiente. O diretório requer ACL privada.
param([string]$BackupRoot = "backups")

$ErrorActionPreference = "Stop"
& python (Join-Path $PSScriptRoot "postgres_transfer.py") backup $BackupRoot
if ($LASTEXITCODE -ne 0) { throw "Backup interrompido." }
Write-Output "Proteja o dump, a chave e os comprovantes em cópias separadas."
