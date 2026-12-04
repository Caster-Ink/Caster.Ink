# Puts an install file on the server's /downloads/ (served at https://caster.ink/downloads/<name>), with a
# <name>.sha256 file next to it ("<hash>  <name>", the format sha256sum -c reads).
#
#   powershell -File server\upload-download.ps1 -Server caster.ink -File dist\windows\CasterInk-Setup-0.1.0.exe
#   powershell -File server\upload-download.ps1 -Server caster.ink -List
#   powershell -File server\upload-download.ps1 -Server caster.ink -Remove CasterInk-Setup-0.1.0.exe
param(
    [Parameter(Mandatory)][string]$Server,
    [string]$User = "caster-deploy",
    [string]$File = "",
    [switch]$List,
    [string]$Remove = "",
    [string]$Site = "caster.ink"   # only for the "Live at" line; -Server may be a Tailscale address
)
$ErrorActionPreference = "Stop"
function Need($ok, $message) { if (-not $ok) { throw $message } }
$target = "$User@$Server"
$dir = "/srv/caster/downloads"

if ($List) { & ssh $target "ls -l $dir"; return }
if ($Remove) {
    Need ($Remove -match '^[A-Za-z0-9._-]+$') "only a plain file name: $Remove"
    & ssh $target "rm -v -- '$dir/$Remove' '$dir/$Remove.sha256'"
    return
}
Need ($File -and (Test-Path $File)) "pass -File with an existing file"
$item = Get-Item $File
Need ($item.Name -match '^[A-Za-z0-9._-]+$') "the file name may only hold letters, digits, dot, dash and underscore"
$hash = (Get-FileHash $item.FullName -Algorithm SHA256).Hash.ToLower()
$sumFile = Join-Path $env:TEMP "$($item.Name).sha256"
[IO.File]::WriteAllText($sumFile, "$hash  $($item.Name)`n")
try {
    Write-Host ("Uploading {0} ({1:N1} MB), sha256 {2}" -f $item.Name, ($item.Length / 1MB), $hash)
    # Upload into /srv/caster/incoming (not served), check it there, then move both files into /downloads/ (same
    # disk, so each move is a rename): a visitor never gets a half-uploaded file.
    $in = "/srv/caster/incoming"
    & scp -q $item.FullName $sumFile "${target}:$in/"
    Need ($LASTEXITCODE -eq 0) "upload failed"
    & ssh $target "cd $in && sha256sum -c --quiet '$($item.Name).sha256' && chmod 644 '$($item.Name)' '$($item.Name).sha256' && mv -f '$($item.Name)' '$($item.Name).sha256' $dir/"
    Need ($LASTEXITCODE -eq 0) "the uploaded file's checksum didn't match; it wasn't published (it's still in $in)"
    Write-Host "Live at https://$Site/downloads/$($item.Name)"
} finally {
    Remove-Item -Force $sumFile -ErrorAction SilentlyContinue
}
