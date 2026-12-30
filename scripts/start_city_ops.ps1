#Requires -Version 5.1
param(
    [int]$Year = 2026,
    [int]$Days = 90,
    [switch]$CachedData,
    [ValidateSet('hash_fallback','fastembed')]
    [string]$Embedding = 'fastembed'
)

$ErrorActionPreference = 'Stop'
$previousProvider = $env:EMBEDDING_PROVIDER
Push-Location (Split-Path -Parent $PSScriptRoot)

function Invoke-CityOpsStep {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Program failed with exit code $LASTEXITCODE"
    }
}

try {
    $python = '.\.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        Invoke-CityOpsStep 'python' @('-m', 'venv', '.venv')
    }
    Invoke-CityOpsStep $python @('-m', 'pip', 'install', '-e', '.[dev]')
    if (-not (Test-Path -LiteralPath '.env')) {
        Copy-Item -LiteralPath '.env.example' -Destination '.env'
    }
    $env:EMBEDDING_PROVIDER = $Embedding
    $fetch = @('scripts/fetch_and_clean_data.py', '--year', "$Year", '--days', "$Days")
    if ($CachedData) {
        $fetch += '--offline'
    }
    Invoke-CityOpsStep $python $fetch
    if (-not (Test-Path -LiteralPath 'config/hermes/config.yaml')) {
        Invoke-CityOpsStep $python @('scripts/hermes_live.py', '--render-config', '--mode', 'docker')
    }
    Invoke-CityOpsStep 'docker' @('compose', '--profile', 'full', 'build')
    Invoke-CityOpsStep 'docker' @('compose', 'up', '-d', '--wait', 'postgres')
    Invoke-CityOpsStep 'docker' @('compose', '--profile', 'full', 'run', '--rm', '--no-deps',
        'mcp-server', 'python', 'scripts/bootstrap_ops_memory.py', '--reindex')
    Invoke-CityOpsStep 'docker' @('compose', '--profile', 'full', 'run', '--rm', '--no-deps',
        'mcp-server', 'python', 'scripts/bootstrap_ops_memory.py')
    Invoke-CityOpsStep 'docker' @('compose', '--profile', 'full', 'up', '-d', '--wait')
    Write-Host "Command center: http://127.0.0.1:8501"
}
finally {
    $env:EMBEDDING_PROVIDER = $previousProvider
    Pop-Location
}
