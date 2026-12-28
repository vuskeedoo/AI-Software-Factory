# Run in the operator's own terminal. The enrollment code is a secret.
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $factory = Join-Path $PSScriptRoot '.venv\Scripts\factory.exe'
    if (-not (Test-Path -LiteralPath $factory -PathType Leaf)) {
        throw 'Prepare the local environment using the README first.'
    }
    Write-Host 'Open http://127.0.0.1:8765 and sign in as operator. Keep the code private.'
    Write-Host 'Stop the local console with Ctrl+C.'
    & $factory start --login
    if ($LASTEXITCODE -ne 0) { throw 'The local console stopped unexpectedly.' }
}
finally {
    Pop-Location
}
