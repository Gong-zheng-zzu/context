# One-click test script for the new features.
#
# Usage (run from the project root):
#   powershell -ExecutionPolicy Bypass -File .\scripts\test-new-features.ps1
#
# Steps: build -> unit tests -> end-to-end demo.
#
# Note: this script is intentionally written in English only. PowerShell 5.1
# decodes BOM-less UTF-8 files as the system ANSI codepage, which corrupts
# non-ASCII characters and breaks quoting. Keep it ASCII to stay portable.
#
# Not covered: internal/services (needs CGO for an existing onnxruntime
# dependency; unavailable on this machine).

$ErrorActionPreference = "Continue"
$env:CGO_ENABLED = "0"

Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  ContextKeeper new features test" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

# ---------- 1. Build ----------
Write-Host ""
Write-Host "[1/3] Building..." -ForegroundColor Yellow
go build ./cmd/playground/ ./cmd/tiered-demo/ ./internal/security/ ./internal/memory/tiered/ ./internal/multimodal/... ./internal/storage/asdffile/ ./internal/engines/memory_subgraph/ ./internal/engines/multi_dimensional_retrieval/ 2>&1 | Out-Host
if ($LASTEXITCODE -ne 0) {
    Write-Host "Build FAILED - see errors above." -ForegroundColor Red
    exit 1
}
Write-Host "Build OK." -ForegroundColor Green

# ---------- 2. Unit tests ----------
Write-Host ""
Write-Host "[2/3] Running unit tests..." -ForegroundColor Yellow
go test -count=1 ./internal/security/ ./internal/memory/tiered/ ./internal/engines/memory_subgraph/ ./internal/engines/multi_dimensional_retrieval/ ./internal/multimodal/vision/ ./internal/multimodal/audio/ ./internal/storage/asdffile/ 2>&1 | Out-Host
$testExit = $LASTEXITCODE
if ($testExit -ne 0) {
    Write-Host "Some tests FAILED - see output above." -ForegroundColor Red
} else {
    Write-Host "All tests PASSED." -ForegroundColor Green
}

# ---------- 3. End-to-end demo ----------
Write-Host ""
Write-Host "[3/3] End-to-end demo: tiered lifecycle + ASDF archive" -ForegroundColor Yellow
go run ./cmd/tiered-demo 2>&1 | Out-Host

Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  Interactive playground:" -ForegroundColor Cyan
Write-Host "    go run ./cmd/playground" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

if ($testExit -ne 0) { exit 1 }
