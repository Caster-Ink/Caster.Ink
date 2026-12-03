# Closes the server's public port 22, leaving SSH only over Tailscale. Connect with the server's TAILSCALE name: the
# server-side script refuses unless this session really came through Tailscale, so a mistake can't lock you out.
#
#   powershell -File server\close-public-ssh.ps1 -Server caster-ink
#
# Run it only after setup.sh joined the server to your tailnet and `ssh root@caster-ink` works from this PC.
param(
    [Parameter(Mandatory)][string]$Server,    # the Tailscale name, not caster.ink
    [string]$AdminUser = "root"
)
$ErrorActionPreference = "Stop"
$target = "$AdminUser@$Server"
# sudo drops SSH_CONNECTION, so it is passed on explicitly when the admin user isn't root.
$cmd = if ($AdminUser -eq "root") { "caster-close-public-ssh" } else { 'sudo SSH_CONNECTION="$SSH_CONNECTION" /usr/local/sbin/caster-close-public-ssh' }
& ssh -t $target $cmd
if ($LASTEXITCODE -ne 0) { throw "closing public SSH failed (exit $LASTEXITCODE); its message is above. Nothing was changed if it refused." }
