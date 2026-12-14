param([string]$NodeVersion = '24.22.3')
$ErrorActionPreference = 'Stop'
$benchRoot = Split-Path -Parent $PSScriptRoot
$runtimeRoot = Join-Path $benchRoot '.runtime/node'
$runtimeNode = Join-Path $runtimeRoot 'node_modules/node/bin/node.exe'
$npmShim = (Get-Command npm.cmd -ErrorAction Stop).Source
$npmCli = Join-Path (Split-Path -Parent $npmShim) 'node_modules/npm/bin/npm-cli.js'

if (-not (Test-Path -LiteralPath $runtimeNode)) {
    & $npmShim install --prefix $runtimeRoot --save-exact "node@$NodeVersion" --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw 'Portable Node installation failed' }
}
$actualVersion = & $runtimeNode --version
if ($actualVersion -ne "v$NodeVersion") { throw "Expected Node $NodeVersion; found $actualVersion" }

$savedPath = $env:Path
Push-Location (Join-Path $benchRoot 'tools/dsh')
try {
    $env:Path = "$(Split-Path -Parent $runtimeNode);$savedPath"
    & $runtimeNode $npmCli ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw 'Pinned DSH dependency installation failed' }
    & $runtimeNode 'node_modules/@deepseek-ai/dsh/lib/bin.js' --version
    if ($LASTEXITCODE -ne 0) { throw 'DSH version check failed' }
} finally {
    $env:Path = $savedPath
    Pop-Location
}
