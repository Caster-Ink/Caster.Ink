# Build the Windows setup program: dist\CasterInk-Setup-<version>.exe
#
#   powershell -File installer\build.ps1 -Vendor <folder with Hunyuan3D-2GP> -SitePackages <...\.venv\Lib\site-packages>
#
# It collects everything into dist\stage (the layout of an installed copy, see installer\README.md) and runs
# Inno Setup on installer\caster.iss. Nothing outside dist\ is written. Needs, on this computer:
#   - Inno Setup 6 (ISCC.exe)
#   - uv, and a standalone Python 3.10 that uv manages ("uv python install 3.10")
#   - dist\downloads\vc_redist.x64.exe (Microsoft's Visual C++ runtime installer; see installer\README.md)
#   - a working environment whose site-packages has the two compiled Hunyuan3D modules (-SitePackages)
#   - the Hunyuan3D-2GP submodule checked out (-Vendor; default vendor\Hunyuan3D-2GP)
param(
    [string]$Vendor = "",
    [string]$SitePackages = "",
    [string]$Python = "",   # the folder of a standalone Python 3.10 (default: the one uv manages)
    [string]$Uv = "",       # uv.exe (default: the one on PATH)
    [string]$Iscc = ""      # ISCC.exe (default: looked up in the usual places)
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$dist = Join-Path $root "dist"
$stage = Join-Path $dist "stage"

function Need($ok, $message) { if (-not $ok) { throw $message } }

if (-not $Vendor) { $Vendor = Join-Path $root "vendor\Hunyuan3D-2GP" }
if (-not $SitePackages) { $SitePackages = Join-Path $root ".venv\Lib\site-packages" }
if (-not $Uv) { $Uv = (Get-Command uv -ErrorAction SilentlyContinue).Source }
Need $Uv "uv.exe not found: pass -Uv"
if (-not $Python) {
    $managed = & $Uv python dir
    $found = Get-ChildItem $managed -Directory -Filter "cpython-3.10*-windows-x86_64-none" | Sort-Object Name | Select-Object -Last 1
    Need $found "no standalone Python 3.10 in $managed : run 'uv python install 3.10', or pass -Python"
    $Python = $found.FullName
}
if (-not $Iscc) {
    $Iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
              "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
}
$redist = Join-Path $dist "downloads\vc_redist.x64.exe"
Need (Test-Path (Join-Path $Vendor "hy3dgen")) "no hy3dgen in $Vendor : pass -Vendor (the Hunyuan3D-2GP submodule folder)"
Need (Test-Path (Join-Path $Python "python.exe")) "no python.exe in $Python"
Need ($Iscc -and (Test-Path $Iscc)) "Inno Setup's ISCC.exe not found: pass -Iscc"
Need (Test-Path $redist) "missing $redist (see installer\README.md)"
$signature = Get-AuthenticodeSignature $redist
Need ($signature.Status -eq "Valid" -and $signature.SignerCertificate.Subject -match "Microsoft Corporation") "vc_redist.x64.exe is not signed by Microsoft"

$version = (Select-String -Path (Join-Path $root "caster\__init__.py") -Pattern '__version__\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
$commit = (& git -C $root rev-parse --short HEAD).Trim()
$dirty = [bool](& git -C $root status --porcelain)
if ($dirty) { $commit = "$commit+changes"; Write-Host "note: the working tree has uncommitted changes" }
Write-Host "Caster.Ink $version (commit $commit)"

if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
$code = Join-Path $stage "versions\$version"
New-Item -ItemType Directory -Force $code | Out-Null

# Files that git tracks, so nothing local (caches, logs, models, build leftovers) gets in.
function Copy-Tracked($repo, $paths, $dest) {
    $files = & git -C $repo ls-files -- @paths
    Need ($files.Count -gt 0) "git lists no files for $paths in $repo"
    foreach ($f in $files) {
        $target = Join-Path $dest $f
        New-Item -ItemType Directory -Force (Split-Path -Parent $target) | Out-Null
        Copy-Item (Join-Path $repo $f) $target
    }
    return $files.Count
}
$n = Copy-Tracked $root @("caster", "branding/logo/caster.ico", "LICENSE", "LICENSE-EXCEPTION.md", "README.md") $code
Write-Host "  app: $n files"
$n = Copy-Tracked $Vendor @("hy3dgen", "LICENSE", "NOTICE") (Join-Path $code "vendor\Hunyuan3D-2GP")
Write-Host "  Hunyuan3D-2GP: $n files (commit $((& git -C $Vendor rev-parse --short HEAD).Trim()))"

Set-Content -Path (Join-Path $code "VERSION") -Value "version=$version", "commit=$commit" -Encoding utf8
Copy-Item (Join-Path $PSScriptRoot "requirements.lock") $code
& (Join-Path $Python "python.exe") (Join-Path $PSScriptRoot "make_module_wheels.py") $SitePackages (Join-Path $code "wheels")
Need ($LASTEXITCODE -eq 0) "packing the module wheels failed"

# The private Python (without caches) and uv.
Write-Host "  python: $Python"
& robocopy $Python (Join-Path $stage "python") /E /XD __pycache__ /NFL /NDL /NJH /NJS /NP | Out-Null
Need ($LASTEXITCODE -lt 8) "copying Python failed (robocopy $LASTEXITCODE)"
New-Item -ItemType Directory -Force (Join-Path $stage "uv") | Out-Null
Copy-Item $Uv (Join-Path $stage "uv\uv.exe")
Write-Host "  uv: $((& $Uv --version))"

Copy-Item (Join-Path $PSScriptRoot "launch.pyw"), (Join-Path $PSScriptRoot "install_packages.py") $stage
Set-Content -Path (Join-Path $stage "current.txt") -Value $version -Encoding ascii -NoNewline
New-Item -ItemType Directory -Force (Join-Path $stage "redist") | Out-Null
Copy-Item $redist (Join-Path $stage "redist")

$size = (Get-ChildItem $stage -Recurse -File | Measure-Object Length -Sum).Sum
Write-Host ("  staged: {0:N1} MB in {1}" -f ($size / 1MB), $stage)

& $Iscc /Qp "/DAppVersion=$version" "/DStage=$stage" "/DOut=$dist" (Join-Path $PSScriptRoot "caster.iss")
Need ($LASTEXITCODE -eq 0) "Inno Setup failed (exit code $LASTEXITCODE)"
$setup = Get-Item (Join-Path $dist "CasterInk-Setup-$version.exe")
Write-Host ("built {0}  {1:N1} MB  sha256 {2}" -f $setup.FullName, ($setup.Length / 1MB), (Get-FileHash $setup.FullName -Algorithm SHA256).Hash)
