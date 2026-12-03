# Tests server/setup.sh, the nginx config and caster-activate in a throwaway Ubuntu container, with the real built
# site (site\dist). Needs Docker Desktop running. Downloads the Ubuntu image if it isn't here, and inside the container
# nginx, certbot and friends from Ubuntu's archive, plus MaxMind's small test database from GitHub.
#
#   powershell -File server\test\run.ps1                       # ubuntu:24.04
#   powershell -File server\test\run.ps1 -Image ubuntu:22.04
#
# The container is limited to 2 GB of memory and removed at the end, whatever happens.
param([string]$Image = "ubuntu:24.04")
$ErrorActionPreference = "Stop"
function Need($ok, $message) { if (-not $ok) { throw $message } }

$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$dist = Join-Path $root "site\dist"
Need (Test-Path (Join-Path $dist "demo\sw.js")) "site\dist is missing or has no demo: build the site first (cd site; npm run build)"

$tar = Join-Path $env:SystemRoot "System32\tar.exe"
$tgz = Join-Path $env:TEMP "caster-server-test-site-$PID.tgz"
$name = "caster-server-test-$PID"
& $tar -czf $tgz -C $dist .
Need ($LASTEXITCODE -eq 0) "packing site\dist failed"
try {
    & docker run -d --name $name --memory 2g $Image sleep infinity | Out-Null
    Need ($LASTEXITCODE -eq 0) "docker run failed (is Docker Desktop running?)"
    & docker exec $name mkdir -p /root/server
    foreach ($item in "setup.sh", "nginx", "bin", "test") {
        & docker cp (Join-Path $root "server\$item") "${name}:/root/server/"
        Need ($LASTEXITCODE -eq 0) "docker cp $item failed"
    }
    & docker cp $tgz "${name}:/root/site.tgz"
    Need ($LASTEXITCODE -eq 0) "docker cp of the site failed"
    & docker exec $name bash /root/server/test/test.sh
    $status = $LASTEXITCODE
} finally {
    & docker rm -f $name 2>$null | Out-Null
    Remove-Item -Force $tgz -ErrorAction SilentlyContinue
}
exit $status
