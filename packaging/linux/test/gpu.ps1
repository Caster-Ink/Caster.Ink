# Step 5 of the AppImage plan: the AppImage with the GPU passed in (a few seconds of GPU work, no models).
#
#   powershell -File packaging\linux\test\gpu.ps1
#
# Uses the image from packaging\linux\test\run.ps1 (caster-appimage-test) with "--gpus all". Prints what is using the
# GPU before and after. Result: dist\linux-check\gpu.json. Container capped at 6 GB.
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$root = (Resolve-Path (Join-Path $here "..\..\..")).Path
$dist = Join-Path $root "dist"
$out = Join-Path $dist "linux-check"
$found = Get-ChildItem $dist -Filter "Caster.Ink-*-x86_64.AppImage" | Sort-Object LastWriteTime | Select-Object -Last 1
if (-not $found) { throw "no Caster.Ink-*-x86_64.AppImage in $dist" }
$name = $found.Name
New-Item -ItemType Directory -Force $out | Out-Null

Write-Host "GPU before:"
& nvidia-smi --query-gpu=name,memory.used,memory.total,utilization.gpu --format=csv
$inner = "cd /opt/appimage && /appimage/$name --appimage-extract > /dev/null && " +
         "/opt/appimage/squashfs-root/AppRun --caster-python /src/packaging/linux/test/gpu_check.py /out/gpu.json"
& docker run --rm --name caster-appimage-gpu --gpus all --memory 6g --memory-swap 6g --network none `
    -v "${dist}:/appimage:ro" -v "${root}:/src:ro" -v "${out}:/out" caster-appimage-test sh -c $inner
$code = $LASTEXITCODE
Write-Host "GPU after:"
& nvidia-smi --query-gpu=name,memory.used,memory.total,utilization.gpu --format=csv
"exit code: $code. Result: $(Join-Path $out 'gpu.json')"
exit $code
