# Runs server/setup.sh on the server, from this PC. Copies the server/ folder over SSH, runs it as root (or with
# sudo), and removes the copy afterwards. The MaxMind licence key and the Tailscale auth key travel in a settings file
# (mode 600, deleted after the run), not on a command line.
#
#   powershell -File server\install.ps1 -Server 203.0.113.10 -DeployKeyFile $HOME\.ssh\caster_deploy.pub `
#       -CertEmail you@example.com -MaxMindAccountId 123456 -MaxMindLicenseKey xxxx
#
# Needs Windows' own OpenSSH client (ssh, scp) and an SSH login to the server as -AdminUser.
param(
    [Parameter(Mandatory)][string]$Server,
    [string]$AdminUser = "root",
    [string]$DeployKeyFile = "",   # the PUBLIC key (.pub) for deploys; leave out with Tailscale SSH (-TailscaleSsh)
    [switch]$TailscaleSsh,         # SSH only through Tailscale SSH: no keys, port 22 never opened
    [string]$Domain = "caster.ink",
    [switch]$NoWww,
    [string]$CertEmail = "",
    [string]$MaxMindAccountId = "",
    [string]$MaxMindLicenseKey = "",
    [string]$TailscaleAuthKey = "",          # one-time auth key from Tailscale's admin page (Settings, Keys)
    [string]$TailscaleHostname = "caster-ink"
)
$ErrorActionPreference = "Stop"
function Need($ok, $message) { if (-not $ok) { throw $message } }

Need ($DeployKeyFile -or $TailscaleSsh) "give -DeployKeyFile, or use -TailscaleSsh"
$key = ""
if ($DeployKeyFile) {
    $key = (Get-Content -Raw $DeployKeyFile).Trim()
    Need ($key -match '^(ssh-|ecdsa-)') "$DeployKeyFile doesn't look like a public key (it should start with ssh-ed25519 or similar)"
    Need ($key -notmatch 'PRIVATE KEY') "$DeployKeyFile is a private key: pass the .pub file"
}
Need (($MaxMindAccountId -eq "") -eq ($MaxMindLicenseKey -eq "")) "give both -MaxMindAccountId and -MaxMindLicenseKey, or neither"

function Quote([string]$s) { "'" + ($s -replace "'", "'\''") + "'" }   # for the sh settings file
$lines = @(
    "DEPLOY_KEY=$(Quote $key)",
    "DOMAIN=$(Quote $Domain)",
    "WITH_WWW=$(if ($NoWww) { '0' } else { '1' })",
    "CERT_EMAIL=$(Quote $CertEmail)",
    "MAXMIND_ACCOUNT_ID=$(Quote $MaxMindAccountId)",
    "MAXMIND_LICENSE_KEY=$(Quote $MaxMindLicenseKey)",
    "TAILSCALE_AUTHKEY=$(Quote $TailscaleAuthKey)",
    "TAILSCALE_HOSTNAME=$(Quote $TailscaleHostname)",
    "TAILSCALE_SSH=$(if ($TailscaleSsh) { '1' } else { '0' })"
)
$envFile = Join-Path $env:TEMP "caster-setup-$PID.env"
[IO.File]::WriteAllText($envFile, ($lines -join "`n") + "`n")   # LF line endings: it's read by sh on the server
try {
    $target = "$AdminUser@$Server"
    $remote = "/tmp/caster-server-$PID"
    Write-Host "Copying server/ to $target`:$remote"
    & ssh $target "mkdir -m 700 $remote"
    Need ($LASTEXITCODE -eq 0) "ssh to $target failed"
    & scp -q -r "$PSScriptRoot\nginx" "$PSScriptRoot\bin" "$PSScriptRoot\setup.sh" "${target}:$remote/"
    Need ($LASTEXITCODE -eq 0) "copying the files failed"
    & scp -q $envFile "${target}:$remote/setup.env"
    Need ($LASTEXITCODE -eq 0) "copying the settings failed"
    $sudo = if ($AdminUser -eq "root") { "" } else { "sudo " }
    Write-Host "Running setup.sh on $Server"
    & ssh -t $target "chmod 600 $remote/setup.env && ${sudo}bash -c 'set -a; . $remote/setup.env; set +a; bash $remote/setup.sh'; status=`$?; ${sudo}rm -rf $remote; exit `$status"
    Need ($LASTEXITCODE -eq 0) "setup.sh failed (exit $LASTEXITCODE); its output is above. The copy on the server was removed."
} finally {
    Remove-Item -Force $envFile -ErrorAction SilentlyContinue
}
