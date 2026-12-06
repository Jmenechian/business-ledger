$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
try {
    if (Get-NetTCPConnection -LocalPort 8443 -State Listen -ErrorAction SilentlyContinue) {
        throw 'El servidor esta en ejecucion. Detenelo con Ctrl+C antes de restaurar.'
    }
    $python = Join-Path (Get-Location) '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) { throw 'Primero ejecuta actualizar.bat.' }
    $runtime = Join-Path (Get-Location) 'private\local-test'
    $database = Join-Path $runtime 'ledger.db'
    $backups = Join-Path $runtime 'backups'
    $names = @(Get-ChildItem -LiteralPath $backups -Filter 'ledger-*Z.db' -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending | ForEach-Object Name)
    if (-not $names.Count) { throw 'No hay backups para restaurar.' }
    & $python -m backend.backup listar --db $database --dir $backups
    $choice = Read-Host 'Numero del backup a restaurar (Enter para cancelar)'
    if ($choice -notmatch '^\d+$' -or [int]$choice -lt 1 -or [int]$choice -gt $names.Count) {
        throw 'Restauracion cancelada. No se modifico nada.'
    }
    $name = $names[[int]$choice - 1]
    Write-Host "Se reemplazara la base actual por $name. La base actual se guarda antes en backups."
    $answer = Read-Host 'Confirmar restauracion? [S/N]'
    if ($answer -notmatch '^[sS]$') { throw 'Restauracion cancelada. No se modifico nada.' }
    & $python -m backend.backup restaurar --db $database --dir $backups --archivo $name
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo restaurar el backup.' }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
