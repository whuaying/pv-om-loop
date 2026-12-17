# 一键复核脚本：主站后端、主站前端、仿真包单测，可选生产构建与浏览器审计。
# 用法：
#   pwsh -File .\verify-all.ps1
#   pwsh -File .\verify-all.ps1 -SimPython "C:\path\to\python.exe" -SimDepsPath "C:\path\to\site-packages"
#   pwsh -File .\verify-all.ps1 -Build -Audit
param(
    [string]$Python = "python",
    [string]$SimPython = "",
    [string]$SimDepsPath = "",
    [switch]$Build,
    [switch]$Audit
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
if (-not $SimPython) { $SimPython = $Python }
$failures = @()

function Invoke-Step([string]$name, [scriptblock]$body) {
    Write-Host "==> $name" -ForegroundColor Cyan
    & $body
    if ($LASTEXITCODE -ne 0) {
        $script:failures += $name
        Write-Host "FAILED: $name" -ForegroundColor Red
    }
}

if (Test-Path -LiteralPath (Join-Path $root ".git")) {
    Invoke-Step "git diff --check" { git diff --check }
}

Invoke-Step "后端单元测试 (backend)" {
    & $Python -B -m unittest discover -s backend
}

Invoke-Step "前端逻辑测试 (web)" {
    Push-Location web
    npm test
    $code = $LASTEXITCODE
    Pop-Location
    $global:LASTEXITCODE = $code
}

Invoke-Step "仿真包单元测试 (pv_inspection_sim)" {
    if ($SimDepsPath) { $env:PYTHONPATH = "$SimDepsPath;$root" }
    & $SimPython -B -m unittest discover -s pv_inspection_sim -t .
}

if ($Build) {
    Invoke-Step "重建 007 指挥台与板面核对记录" { node command/build.cjs }
    Invoke-Step "前端生产构建 (web)" {
        Push-Location web
        npm run build
        $code = $LASTEXITCODE
        Pop-Location
        $global:LASTEXITCODE = $code
    }
}

if ($Audit) {
    Invoke-Step "V4.9 跨页航迹与气象暂缓" { node audit/browser/v49.cjs }
    $auditOut = Join-Path $env:TEMP "pvom-real-station-audit"
    Invoke-Step "浏览器审计 (真实电站 3D 工作台)" {
        Push-Location audit/browser
        node audit_real_station.cjs ../../deliverables/007_kubuqi_real_station_layout $auditOut
        $code = $LASTEXITCODE
        Pop-Location
        $global:LASTEXITCODE = $code
    }
}

if ($failures.Count -gt 0) {
    Write-Host ("FAILED: " + ($failures -join "; ")) -ForegroundColor Red
    exit 1
}
Write-Host "ALL CHECKS PASSED" -ForegroundColor Green
