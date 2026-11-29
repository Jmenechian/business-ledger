# Fingerprint of what actualizar.ps1 installs, to detect a pending update.
$script:LedgerStamp = Join-Path (Get-Location) '.venv\ledger-actualizacion.txt'

function Get-LedgerDependencyFingerprint {
    $files = @('backend\requirements.txt', 'frontend\package-lock.json')
    ($files | ForEach-Object { (Get-FileHash -LiteralPath $_ -Algorithm SHA256).Hash }) -join ' '
}

function Save-LedgerDependencyStamp {
    Set-Content -LiteralPath $script:LedgerStamp -Value (Get-LedgerDependencyFingerprint) -Encoding ascii
}

function Test-LedgerInstalled {
    (Test-Path -LiteralPath (Join-Path (Get-Location) '.venv\Scripts\python.exe')) -and
        (Test-Path -LiteralPath (Join-Path (Get-Location) 'frontend\dist\index.html'))
}

function Test-LedgerUpdatePending {
    if (-not (Test-Path -LiteralPath $script:LedgerStamp)) { return $true }
    (Get-Content -LiteralPath $script:LedgerStamp -Raw).Trim() -ne (Get-LedgerDependencyFingerprint)
}
