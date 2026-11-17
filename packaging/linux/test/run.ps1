# Step 4 of the AppImage plan: checks the built AppImage in a plain Ubuntu 22.04, no GPU.
#
#   powershell -File packaging\linux\test\run.ps1 [-AppImage dist\Caster.Ink-0.1.0-x86_64.AppImage]
#
# Phase 1, in a bare ubuntu:22.04: which libraries the AppImage expects the computer to provide (libs.sh).
# Phase 2, in ubuntu:22.04 plus a desktop's Qt/OpenGL libraries (test\Dockerfile), as an ordinary user with an
# empty home: imports, a --fake start, the first-run screen's download start/pause/resume, the window in both
# modes, and what was written in the home folder (check_appimage.py). The model hosts are pointed at 192.0.2.1, an
# address reserved for documentation that nobody answers, so nothing is downloaded.
# The project and the AppImage are mounted read-only; results go to dist\linux-check\. Containers capped at 6 GB.
param([string]$AppImage = "")
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$root = (Resolve-Path (Join-Path $here "..\..\..")).Path
$dist = Join-Path $root "dist"
$out = Join-Path $dist "linux-check"

function Need($ok, $message) { if (-not $ok) { throw $message } }

# Same as in packaging\linux\build.ps1: retry only docker's "settings file in use by another process" start error.
function Invoke-Docker([string[]]$DockerArgs) {
    $ErrorActionPreference = "Continue"
    for ($try = 1; $try -le 3; $try++) {
        $lines = [System.Collections.Generic.List[string]]::new()
        & docker @DockerArgs 2>&1 | ForEach-Object { $s = "$_"; $lines.Add($s); Write-Host $s }
        $code = $LASTEXITCODE
        if ($code -eq 0 -or -not ($lines -match "being used by another process")) { return $code }
        if ($try -lt 3) { Write-Host "docker couldn't open its settings file: trying again in 10 s ($try of 3)"; Start-Sleep -Seconds 10 }
    }
    return $code
}

if (-not $AppImage) {
    $found = Get-ChildItem $dist -Filter "Caster.Ink-*-x86_64.AppImage" | Sort-Object LastWriteTime | Select-Object -Last 1
    Need $found "no Caster.Ink-*-x86_64.AppImage in $dist : build it first (packaging\linux\build.ps1)"
    $AppImage = $found.FullName
}
# A separate variable: $AppImage is declared as text, so a file object assigned to it would turn back into text.
$file = Get-Item (Resolve-Path $AppImage)
$name = $file.Name
$folder = $file.DirectoryName
Write-Host ("AppImage: {0}  {1:N2} GB" -f $file.FullName, ($file.Length / 1GB))
$freeGb = (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB
"Free memory: {0:N1} GB" -f $freeGb
Need ($freeGb -ge 8) "less than 8 GB of memory free: not starting."
New-Item -ItemType Directory -Force $out | Out-Null

Write-Host "`n##### phase 1: libraries the AppImage expects from the computer (bare ubuntu:22.04)"
$code = Invoke-Docker @("run", "--rm", "--name", "caster-appimage-libs", "--memory", "6g", "--memory-swap", "6g",
    "-v", "${folder}:/appimage:ro", "-v", "${here}:/test:ro", "ubuntu:22.04",
    "sh", "/test/libs.sh", "/appimage/$name")
Need ($code -eq 0) "phase 1 failed (exit code $code)"

Write-Host "`n##### phase 2: the checks (ubuntu:22.04 + desktop libraries, user 'caster', empty home)"
$code = Invoke-Docker @("build", "-t", "caster-appimage-test", $here)
Need ($code -eq 0) "docker build failed"
$inner = "cd /opt/appimage && /appimage/$name --appimage-extract > /dev/null && " +
         "/opt/appimage/squashfs-root/AppRun --caster-python /src/packaging/linux/test/check_appimage.py " +
         "/opt/appimage/squashfs-root/AppRun /out/report.json"
$code = Invoke-Docker @("run", "--rm", "--name", "caster-appimage-check", "--memory", "6g", "--memory-swap", "6g",
    "--pids-limit", "2048", "--add-host", "huggingface.co:192.0.2.1", "--add-host", "github.com:192.0.2.1",
    "-v", "${folder}:/appimage:ro", "-v", "${root}:/src:ro", "-v", "${out}:/out",
    "caster-appimage-test", "sh", "-c", $inner)
"phase 2 exit code: $code. Report: $(Join-Path $out 'report.json')"
exit $code
