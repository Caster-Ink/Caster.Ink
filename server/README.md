# server/: running caster.ink on your own server

Scripts for a server you run yourself: a fresh Ubuntu 24.04 machine (Ubuntu 22.04 and Debian 12 also work) with root
over SSH and ports 80 and 443 open to the internet. SSH runs over Tailscale; port 22 only needs to be reachable for
the first setup. What to ask the server's owner for: `docs/server-request.md`; the full spec: `docs/server-setup.md`.

| File | Runs on | What it does |
|---|---|---|
| `install.ps1` | your PC | copies this folder to the server and runs `setup.sh` there, once |
| `setup.sh` | the server, as root | nginx, HTTPS certificate, firewall, Tailscale, country lookup, automatic security updates, the deploy user, `/srv/caster` |
| `close-public-ssh.ps1` | your PC | closes public port 22, leaving SSH only over Tailscale (refuses unless run through Tailscale) |
| `nginx/` | the server | the nginx config `setup.sh` installs |
| `bin/caster-activate` | the server | switches the live site to an uploaded release; rollback; list |
| `bin/caster-close-public-ssh` | the server | the server side of `close-public-ssh.ps1` |
| `deploy.ps1` | your PC | packs `site\dist`, uploads it, switches the live site to it |
| `upload-download.ps1` | your PC | puts an install file (and its `.sha256`) on `/downloads/` |
| `check.ps1` | your PC | checks the live site: redirects, headers, types, cache rules, `/geo.json`, the region rule |
| `test/` | your PC + Docker | runs the server side in a throwaway Ubuntu container (see Tested) |

## Before you start (Tailscale SSH: no SSH keys, port 22 never open)

1. **Tailscale on your PC,** signed in to the tailnet the server will join.
2. **Tailscale on the server, from its console** (Proxmox or similar), logged in as your Ubuntu user:

   ```
   curl -fsSL https://tailscale.com/install.sh | sh
   sudo tailscale up --ssh --hostname=caster-ink
   ```
   The second command prints a login link: open it and sign in with your Tailscale account, so the server is
   yours in the tailnet. In Tailscale's admin console, consider switching off key expiry for this machine, or the
   connection needs a new login when the key expires.
3. **Check from your PC:** `ssh root@caster-ink hostname` prints the server's name. If the tailnet's policy uses
   "check" mode, the first connection prints a link to confirm in your browser.
4. **DNS:** A (and AAAA, if there's IPv6) records for `caster.ink` and `www.caster.ink` pointing at the server's
   public address, and ports 80 and 443 forwarded to it. The certificate step fails until both are in place.
5. **MaxMind:** your GeoLite Account ID and licence key, for the country lookup. Without them, every visitor counts
   as "unknown", so the demo's files, the Home stills, the docs screenshots and the downloads are refused for
   everyone.

Then setup is one command over Tailscale SSH, with `-TailscaleSsh` and `-Server caster-ink` (no `-DeployKeyFile`, no
`-TailscaleAuthKey`), and step 3 of the order below (closing port 22) isn't needed: port 22 is never opened.

```powershell
powershell -File server\install.ps1 -Server caster-ink -TailscaleSsh -CertEmail <your email> -MaxMindAccountId <id> -MaxMindLicenseKey <key>
```

## The other way: plain SSH with a key, then Tailscale

Each step is a separate command. When one has finished, run the next yourself. None of them starts on its own.
This needs an SSH key (`ssh-keygen -t ed25519 -f $HOME\.ssh\caster_deploy`, plus a `Host caster-ink` entry with
`User caster-deploy` and `IdentityFile ~/.ssh/caster_deploy` in `$HOME\.ssh\config`) and a one-time Tailscale auth
key.

1. **Set up the server, once,** over its public address (port 22). Logs in as `root` (or `-AdminUser` with sudo).
   Running it with a certificate means agreeing to Let's Encrypt's Subscriber Agreement. It joins the server to your
   tailnet as `caster-ink`.

   ```powershell
   powershell -File server\install.ps1 -Server <public address> -DeployKeyFile $HOME\.ssh\caster_deploy.pub -CertEmail <your email> -MaxMindAccountId <id> -MaxMindLicenseKey <key> -TailscaleAuthKey <auth key>
   ```
2. **Check that SSH works over Tailscale.** It should print the server's name:

   ```powershell
   ssh root@caster-ink hostname
   ```
3. **Close public port 22.** It refuses, and changes nothing, unless this session came through Tailscale:

   ```powershell
   powershell -File server\close-public-ssh.ps1 -Server caster-ink
   ```
4. **Deploy the site** (builds it first with `-Build`):

   ```powershell
   powershell -File server\deploy.ps1 -Server caster-ink -Build
   ```
5. **Check it** (needs PowerShell 7, `pwsh`). This goes over the public site, not Tailscale:

   ```powershell
   pwsh -File server\check.ps1 -Base https://caster.ink
   ```

Later, as needed:

```powershell
powershell -File server\deploy.ps1 -Server caster-ink -Rollback
```

```powershell
powershell -File server\upload-download.ps1 -Server caster-ink -File dist\windows\CasterInk-Setup-0.1.0.exe
```

```powershell
powershell -File server\upload-download.ps1 -Server caster-ink -List
```

The names file: `scp supporters.json caster-ink:/srv/caster/data/supporters.json` (format
`{"supporters":[{"name":"..."}]}`, newest first).

**If Tailscale ever stops working,** SSH is closed to the internet, so it takes the server's console (the server's
owner, or a console the owner gives you). Undo there: `ufw allow OpenSSH && rm /etc/caster/ssh-public-closed`.

## On the server

| Path | What |
|---|---|
| `/srv/caster/site/current` | the live site: a link to one of `releases/<time>/` (the newest 3 are kept) |
| `/srv/caster/downloads/` | install files, served at `/downloads/` |
| `/srv/caster/incoming/` | uploads land here before they're checked and moved |
| `/srv/caster/data/supporters.json` | the names file |
| `/etc/nginx/sites-enabled/caster.conf` | the site config (from `nginx/caster-site.conf`) |
| `/etc/nginx/conf.d/caster-geo.conf`, `/etc/nginx/snippets/caster-*.conf` | country lookup, region rule, headers |
| `/etc/GeoIP.conf`, `/etc/cron.d/caster-geoipupdate` | MaxMind settings and the weekly database update |
| `/etc/caster/ssh-public-closed` | present once public SSH is closed; `setup.sh` then keeps it closed |

Certificates renew by themselves (certbot's own timer); nginx reloads after each renewal. Security updates install
by themselves (unattended-upgrades). nginx keeps its access logs as Debian/Ubuntu ship it (from memory: rotated daily,
kept 14 days; check `/etc/logrotate.d/nginx` on the server).

## Not here yet

- The payment service: `/service/` is already proxied to `127.0.0.1:8080` and answers 502 until the service runs.
- Umami (visitor counts): optional, not set up.
- Backups of `/srv/caster/data/` (the names file now, the payment service's database later).
- The Download page's links to `/downloads/`: the install files go public at launch.

## Tested

`server\test\run.ps1` runs `setup.sh`, the nginx config, `caster-activate` and the refusals of
`caster-close-public-ssh` in a throwaway container with the real built site, and checks every rule with real requests
(`test\test.sh`, 100+ checks). Needs Docker Desktop:

```powershell
powershell -File server\test\run.ps1 -Image ubuntu:24.04
```

Passed on 2026-12-03:
- Ubuntu 24.04 (nginx 1.24.0) and Ubuntu 22.04 (nginx 1.18.0): setup and a second setup run, deploys, rollback,
  keeping 3 releases, refusing an incomplete archive, redirects, headers, content types, cache rules, `/geo.json`, the
  region rule for US, DE, GB, KR, Cloudflare's `XX` and no country, downloads (attachment, resume, no gzip), and the
  GeoIP2 module against MaxMind's test database.
- Ubuntu 24.04, after Tailscale was added: all of the above again, plus Tailscale 1.106.3 installed from Tailscale's
  signed repository, and the close step refusing (changing nothing) when run outside SSH and from a non-Tailscale
  address. Then the Tailscale SSH mode: setup without a deploy key, no key file written, port 22 remembered as
  closed, the site still live after the rerun, and setup refusing when given neither a key nor Tailscale SSH.
  Ubuntu 22.04 wasn't rerun after these changes.

What a container can't show, so not tested: joining a tailnet, closing port 22 for real, the firewall, a real Let's
Encrypt certificate (a self-signed one stands in), systemd (reloads, certbot's renewal timer), a real MaxMind licence
key and `geoipupdate`, Debian 12, and the five PowerShell scripts against a real server (they parse; none has run).
