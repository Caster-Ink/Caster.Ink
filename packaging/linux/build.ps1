# Build the Linux AppImage in Docker: dist\Caster.Ink-<version>-x86_64.AppImage
#
#   powershell -File packaging\linux\build.ps1 -Vendor <folder with Hunyuan3D-2GP>
#
# Needs, on this computer: Docker Desktop running (this script does not start it); the Hunyuan3D-2GP submodule
# checked out (-Vendor; default vendor\Hunyuan3D-2GP); packaging\linux\downloads\ with appimagetool-x86_64.AppImage
# 1.9.1 and runtime-x86_64 20251108 (build.sh checks their SHA-256). Packages come from the Docker volume
# caster-appimage-uv-cache (created if missing; the first build fills it, about 3.6 GB).
#
# It collects the app into dist\linux-stage\app (the files git lists, plus new files that aren't ignored; the same
# folders as installer\build.ps1), then runs packaging/linux/build.sh in a container with that folder, the recipe and
# the tools read-only and dist\ writable, with a hard memory cap. Nothing outside dist\ is written on this computer.
param(
    [string]$Vendor = "",
    [int]$MemoryGb = 8      # the container's hard cap (memory and swap)
)
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$root = (Resolve-Path (Join-Path $here "..\..")).Path
$dist = Join-Path $root "dist"
$stage = Join-Path $dist "linux-stage"
$image = "caster-appimage-build"

function Need($ok, $message) { if (-not $ok) { throw $message } }

# Runs docker, showing its output. Seen 2026-11-17 (2 of 3 builds): docker sometimes can't open its own settings
# file at start ("meta.json: The process cannot access the file because it is being used by another process"), and
# the same command works seconds later. Only that error is tried again (3 tries, 10 s apart); any other stops.
function Invoke-Docker([string[]]$DockerArgs) {
    $ErrorActionPreference = "Continue"   # docker writes progress to stderr; that isn't an error here
    for ($try = 1; $try -le 3; $try++) {
        $lines = [System.Collections.Generic.List[string]]::new()
        & docker @DockerArgs 2>&1 | ForEach-Object { $s = "$_"; $lines.Add($s); Write-Host $s }
        $code = $LASTEXITCODE
        if ($code -eq 0 -or -not ($lines -match "being used by another process")) { return $code }
        if ($try -lt 3) {
            Write-Host "docker couldn't open its settings file (in use by another process): trying again in 10 s ($try of 3)"
            Start-Sleep -Seconds 10
        }
    }
    return $code
}

if (-not $Vendor) { $Vendor = Join-Path $root "vendor\Hunyuan3D-2GP" }
Need (Test-Path (Join-Path $Vendor "hy3dgen")) "no hy3dgen in $Vendor : pass -Vendor (the Hunyuan3D-2GP submodule folder)"
foreach ($f in "appimagetool-x86_64.AppImage", "runtime-x86_64") {
    Need (Test-Path (Join-Path $here "downloads\$f")) "missing packaging\linux\downloads\$f (see the README)"
}
$code = Invoke-Docker @("version", "--format", "Docker {{.Server.Version}}")
Need ($code -eq 0) "Docker isn't running: start Docker Desktop, then run this again"

$freeGb = (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB
$drive = Get-PSDrive ((Resolve-Path $root).Drive.Name)
"Free memory: {0:N1} GB. Free disk on {1}: {2:N1} GB." -f $freeGb, $drive.Name, ($drive.Free / 1GB)
Need ($freeGb -ge ($MemoryGb + 2)) "less than $($MemoryGb + 2) GB of memory free: not starting. Close programs and run this again."
Need (($drive.Free / 1GB) -ge 25) "less than 25 GB free on $($drive.Name): not starting."

$version = (Select-String -Path (Join-Path $root "caster\__init__.py") -Pattern '__version__\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
$commit = (& git -C $root rev-parse --short HEAD).Trim()
if (& git -C $root status --porcelain) { $commit = "$commit+changes"; Write-Host "note: the working tree has uncommitted changes" }
Write-Host "Caster.Ink $version (commit $commit)"

if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
$app = Join-Path $stage "app"
New-Item -ItemType Directory -Force $app | Out-Null

function Copy-Listed($repo, $paths, $dest) {
    $files = & git -C $repo ls-files --cached --others --exclude-standard -- @paths
    Need ($files.Count -gt 0) "git lists no files for $paths in $repo"
    foreach ($f in $files) {
        $target = Join-Path $dest $f
        New-Item -ItemType Directory -Force (Split-Path -Parent $target) | Out-Null
        Copy-Item (Join-Path $repo $f) $target
    }
    return $files.Count
}
$n = Copy-Listed $root @("caster", "branding/logo/caster.ico", "branding/logo/caster.png", "LICENSE", "LICENSE-EXCEPTION.md", "README.md") $app
Write-Host "  app: $n files"
$n = Copy-Listed $Vendor @("hy3dgen", "LICENSE", "NOTICE") (Join-Path $app "vendor\Hunyuan3D-2GP")
Write-Host "  Hunyuan3D-2GP: $n files (commit $((& git -C $Vendor rev-parse --short HEAD).Trim()))"
# Line ends: LF, so the file reads the same on Linux.
[IO.File]::WriteAllText((Join-Path $app "VERSION"), "version=$version`ncommit=$commit`n")

$code = Invoke-Docker @("build", "-t", $image, $here)
Need ($code -eq 0) "docker build failed"
$code = Invoke-Docker @("volume", "create", "caster-appimage-uv-cache")
Need ($code -eq 0) "docker volume create failed"

$started = Get-Date
$code = Invoke-Docker @("run", "--rm", "--name", "caster-appimage-build", "--memory", "${MemoryGb}g",
    "--memory-swap", "${MemoryGb}g", "--pids-limit", "4096",
    "-v", "${stage}:/stage:ro", "-v", "${here}:/recipe:ro", "-v", "$(Join-Path $here 'downloads'):/downloads:ro",
    "-v", "${dist}:/dist", "-v", "caster-appimage-uv-cache:/root/.cache/uv", $image, "sh", "/recipe/build.sh", $version)
"build time: {0:N1} minutes" -f ((Get-Date) - $started).TotalMinutes
Need ($code -eq 0) "the build failed (exit code $code)"
$out = Get-Item (Join-Path $dist "Caster.Ink-$version-x86_64.AppImage")
Write-Host ("built {0}  {1:N2} GB" -f $out.FullName, ($out.Length / 1GB))
