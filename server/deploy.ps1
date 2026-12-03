# Puts the built site on the server: packs site\dist, uploads it as caster-deploy, and runs caster-activate there,
# which unpacks it into a new release folder and switches the live site to it in one step.
#
#   powershell -File server\deploy.ps1 -Server caster.ink -Build     # build first (npm run build), then deploy
#   powershell -File server\deploy.ps1 -Server caster.ink            # deploy what's in site\dist now
#   powershell -File server\deploy.ps1 -Server caster.ink -Rollback  # switch back to the previous release
param(
    [Parameter(Mandatory)][string]$Server,
    [string]$User = "caster-deploy",
    [switch]$Build,
    [switch]$Rollback
)
$ErrorActionPreference = "Stop"
function Need($ok, $message) { if (-not $ok) { throw $message } }
$target = "$User@$Server"

if ($Rollback) {
    & ssh $target "caster-activate --rollback"
    Need ($LASTEXITCODE -eq 0) "rollback failed"
    return
}

$site = (Resolve-Path (Join-Path $PSScriptRoot "..\site")).Path
if ($Build) {
    Push-Location $site
    try { & npm run build; Need ($LASTEXITCODE -eq 0) "npm run build failed" } finally { Pop-Location }
}
$dist = Join-Path $site "dist"
foreach ($f in "index.html", "demo\sw.js", "docs\index.html", "docs-img") {
    Need (Test-Path (Join-Path $dist $f)) "site\dist has no ${f}: build the site first (-Build)"
}
$size = (Get-ChildItem $dist -Recurse -File | Measure-Object Length -Sum).Sum
Write-Host ("site\dist: {0:N0} MB" -f ($size / 1MB))

$tar = Join-Path $env:SystemRoot "System32\tar.exe"   # Windows' own tar, not another one on PATH
$tgz = Join-Path $env:TEMP "caster-site-$PID.tgz"
try {
    & $tar -czf $tgz -C $dist .
    Need ($LASTEXITCODE -eq 0) "packing site\dist failed"
    Write-Host ("Uploading {0:N0} MB to $target" -f ((Get-Item $tgz).Length / 1MB))
    & scp -q $tgz "${target}:/srv/caster/site/incoming.tgz"
    Need ($LASTEXITCODE -eq 0) "upload failed"
    & ssh $target "caster-activate /srv/caster/site/incoming.tgz"
    Need ($LASTEXITCODE -eq 0) "caster-activate failed on the server; the live site is unchanged"
} finally {
    Remove-Item -Force $tgz -ErrorAction SilentlyContinue
}
