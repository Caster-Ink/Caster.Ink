# Checks the live site from this PC: HTTPS redirect, security headers, content types, cache headers, /geo.json and
# the region rule (as seen from this PC's country). Prints PASS or FAIL per check; exit code 1 if any failed.
#
#   pwsh -File server\check.ps1 -Base https://caster.ink
#
# Needs PowerShell 7 (pwsh) for -SkipHttpErrorCheck.
param([string]$Base = "https://caster.ink")
$ErrorActionPreference = "Stop"
$Base = $Base.TrimEnd("/")
$script:failed = 0
function Get-Url($path, [int]$redirects = 5) {
    Invoke-WebRequest -Uri "$Base$path" -Method Get -SkipHttpErrorCheck -MaximumRedirection $redirects -UseBasicParsing `
        -ErrorAction SilentlyContinue
}
function Check($name, $ok, $detail = "") {
    if ($ok) { Write-Host "PASS  $name" } else { Write-Host "FAIL  $name  $detail"; $script:failed++ }
}
function H($r, $name) { [string]($r.Headers[$name] | Select-Object -First 1) }

# http -> https
$plain = $Base -replace '^https:', 'http:'
$r = Invoke-WebRequest -Uri "$plain/" -MaximumRedirection 0 -SkipHttpErrorCheck -UseBasicParsing -ErrorAction SilentlyContinue
Check "http redirects to https" ($r.StatusCode -eq 301 -and (H $r "Location") -like "https://*") "got $($r.StatusCode) $(H $r 'Location')"

$front = Get-Url "/"   # not $home: that's PowerShell's own $HOME
Check "home page 200" ($front.StatusCode -eq 200) "got $($front.StatusCode)"
Check "HSTS header" ((H $front "Strict-Transport-Security") -match "max-age=") (H $front "Strict-Transport-Security")
Check "nosniff header" ((H $front "X-Content-Type-Options") -eq "nosniff") (H $front "X-Content-Type-Options")
Check "HTML no-cache" ((H $front "Cache-Control") -match "no-cache") (H $front "Cache-Control")

$r = Get-Url "/docs" 0
Check "/docs redirects to /docs/" ($r.StatusCode -in 301, 308 -and (H $r "Location") -match "/docs/$") "got $($r.StatusCode) $(H $r 'Location')"

$r = Get-Url "/demo/sw.js"
Check "sw.js is JavaScript" ((H $r "Content-Type") -match "javascript") (H $r "Content-Type")
Check "sw.js no-cache" ((H $r "Cache-Control") -match "no-cache") (H $r "Cache-Control")

$asset = [regex]::Match($front.Content, '/_astro/[^"'' )]+').Value
if ($asset) {
    $r = Get-Url $asset
    Check "/_astro/ immutable" ((H $r "Cache-Control") -match "immutable") "$asset : $(H $r 'Cache-Control')"
} else { Check "/_astro/ asset found on the home page" $false }

$r = Get-Url "/geo.json"
$geo = $null; try { $geo = $r.Content | ConvertFrom-Json } catch {}
Check "/geo.json is JSON" ($r.StatusCode -eq 200 -and (H $r "Content-Type") -match "json" -and $null -ne $geo) "got $($r.StatusCode) $(H $r 'Content-Type')"
Check "/geo.json no-store" ((H $r "Cache-Control") -match "no-store") (H $r "Cache-Control")
$cc = if ($geo) { [string]$geo.country } else { "" }
$restricted = (Get-Content -Raw (Join-Path $PSScriptRoot "..\site\src\data\region.json") | ConvertFrom-Json).restricted
$allowed = $cc -match '^[A-Z]{2}$' -and $cc -notin $restricted
Write-Host "      this PC's country as the server sees it: '$cc' -> $(if ($allowed) { 'allowed' } else { 'restricted or unknown' })"

$want = if ($allowed) { 200 } else { 403 }
foreach ($p in "/docs-img/setup.png", "/img/still-barrel.png", "/demo/tapes/index.json") {
    $r = Get-Url $p
    Check "$p answers $want" ($r.StatusCode -eq $want) "got $($r.StatusCode)"
    if ($r.StatusCode -eq 200) { Check "$p is private" ((H $r "Cache-Control") -match "private") (H $r "Cache-Control") }
}
if ($allowed) {
    $r = Get-Url "/docs-img/setup.png"
    Check "PNG type" ((H $r "Content-Type") -eq "image/png") (H $r "Content-Type")
}

$r = Get-Url "/supporters.json"
Check "/supporters.json answers 200" ($r.StatusCode -eq 200) "got $($r.StatusCode)"

Write-Host ""
if ($script:failed) { Write-Host "$script:failed check(s) failed"; exit 1 } else { Write-Host "All checks passed" }
