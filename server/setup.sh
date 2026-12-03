#!/usr/bin/env bash
# One-time setup of a fresh Debian 12 or Ubuntu 22.04/24.04 server for caster.ink. Run as root, from the folder this
# file is in (the whole server/ folder copied to the server). Safe to run again: it rewrites its own files only.
#
#   TAILSCALE_SSH=1 CERT_EMAIL="you@example.com" \
#   MAXMIND_ACCOUNT_ID=123456 MAXMIND_LICENSE_KEY=xxxx \
#   bash setup.sh
#
# Settings (environment variables):
#   TAILSCALE_SSH         1: SSH only through Tailscale SSH (your tailnet login, no SSH keys). The server must already
#                         be on the tailnet ("sudo tailscale up --ssh" in the console), or TAILSCALE_AUTHKEY given.
#                         Port 22 is then never opened in the firewall.
#   DEPLOY_KEY            the public SSH key the deploy scripts log in with (user caster-deploy); required unless
#                         TAILSCALE_SSH=1
#   DOMAIN                default caster.ink
#   WITH_WWW              default 1: also serve www.<domain> (redirects to the domain); its DNS record must exist
#   CERT_EMAIL            optional: Let's Encrypt's address for expiry warnings
#   MAXMIND_ACCOUNT_ID    optional, with MAXMIND_LICENSE_KEY: country lookup with GeoLite2 (free MaxMind account).
#   MAXMIND_LICENSE_KEY   Without them every visitor counts as "unknown", so the region-gated content is refused for all.
#   TAILSCALE_AUTHKEY     optional: a one-time Tailscale auth key. The server joins your tailnet, and SSH is allowed over
#                         it. Public port 22 stays open until you run caster-close-public-ssh over Tailscale.
#   TAILSCALE_HOSTNAME    default caster-ink: the server's name in your tailnet
#   SKIP_TLS              default 0; 1 skips fetching the certificate (testing: server/test/ puts a self-signed one)
#   TAILSCALE_INSTALL_ONLY default 0; 1 installs Tailscale without joining (testing only)
#   SKIP_FIREWALL         default 0; 1 skips ufw (testing only: containers have no firewall)
#
# Running it with a certificate means agreeing to Let's Encrypt's Subscriber Agreement (certbot --agree-tos).
# What it does: installs nginx, certbot, ufw, unattended-upgrades (and the GeoIP2 module and geoipupdate); creates the
# user caster-deploy and /srv/caster; installs the nginx config from nginx/ and /usr/local/bin/caster-activate;
# opens ports 22, 80 and 443 in ufw; fetches the certificate; turns on automatic security updates.
set -euo pipefail

DOMAIN="${DOMAIN:-caster.ink}"
WITH_WWW="${WITH_WWW:-1}"
CERT_EMAIL="${CERT_EMAIL:-}"
MAXMIND_ACCOUNT_ID="${MAXMIND_ACCOUNT_ID:-}"
MAXMIND_LICENSE_KEY="${MAXMIND_LICENSE_KEY:-}"
SKIP_TLS="${SKIP_TLS:-0}"
SKIP_FIREWALL="${SKIP_FIREWALL:-0}"
TAILSCALE_AUTHKEY="${TAILSCALE_AUTHKEY:-}"
TAILSCALE_HOSTNAME="${TAILSCALE_HOSTNAME:-caster-ink}"
TAILSCALE_INSTALL_ONLY="${TAILSCALE_INSTALL_ONLY:-0}"
TAILSCALE_SSH="${TAILSCALE_SSH:-0}"
DEPLOY_KEY="${DEPLOY_KEY:-}"
DEPLOY_USER=caster-deploy
HERE="$(cd "$(dirname "$0")" && pwd)"

say() { printf '\n== %s\n' "$*"; }
die() { printf 'setup.sh: %s\n' "$*" >&2; exit 1; }
reload_nginx() {  # systemd on a real server; a container (the tests) has none
  if [ -d /run/systemd/system ]; then systemctl reload nginx
  elif [ -s /run/nginx.pid ]; then nginx -s reload
  else nginx
  fi
}

[ "$(id -u)" = 0 ] || die "run as root"
if [ -n "$DEPLOY_KEY" ]; then
  case "$DEPLOY_KEY" in ssh-*|ecdsa-*) ;; *) die "DEPLOY_KEY doesn't look like a public SSH key" ;; esac
elif [ "$TAILSCALE_SSH" != 1 ]; then
  die "give DEPLOY_KEY (the public key, one line), or use TAILSCALE_SSH=1"
fi
. /etc/os-release
case "${ID:-}" in debian|ubuntu) ;; *) die "tested layout is Debian or Ubuntu, this is ${ID:-unknown}" ;; esac
[ -f "$HERE/nginx/caster-site.conf" ] || die "run it from the server/ folder (nginx/ is missing next to it)"

SERVER_NAMES="$DOMAIN"
[ "$WITH_WWW" = 1 ] && SERVER_NAMES="$DOMAIN www.$DOMAIN"

say "Packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q nginx certbot ufw unattended-upgrades curl ca-certificates adduser
GEO=none
if [ -n "$MAXMIND_ACCOUNT_ID" ] && [ -n "$MAXMIND_LICENSE_KEY" ]; then
  # geoipupdate: Ubuntu 22.04 multiverse, 24.04 universe, Debian 12 contrib (not enabled by default on Debian).
  apt-get install -y -q libnginx-mod-http-geoip2 geoipupdate || die "libnginx-mod-http-geoip2 or geoipupdate isn't available from this system's package sources (on Debian, geoipupdate needs the contrib section)"
  GEO=maxmind
fi

say "User $DEPLOY_USER and /srv/caster"
id "$DEPLOY_USER" >/dev/null 2>&1 || adduser --disabled-password --gecos "" "$DEPLOY_USER"
if [ -n "$DEPLOY_KEY" ]; then   # with Tailscale SSH, logins come from the tailnet: no key file needed
  install -d -m 700 -o "$DEPLOY_USER" -g "$DEPLOY_USER" "/home/$DEPLOY_USER/.ssh"
  printf '%s\n' "$DEPLOY_KEY" > "/home/$DEPLOY_USER/.ssh/authorized_keys"
  chown "$DEPLOY_USER:$DEPLOY_USER" "/home/$DEPLOY_USER/.ssh/authorized_keys"
  chmod 600 "/home/$DEPLOY_USER/.ssh/authorized_keys"
fi
install -d -m 755 -o "$DEPLOY_USER" -g "$DEPLOY_USER" /srv/caster /srv/caster/site /srv/caster/site/releases \
  /srv/caster/downloads /srv/caster/data
install -d -m 700 -o "$DEPLOY_USER" -g "$DEPLOY_USER" /srv/caster/incoming   # uploads land here first (not served)
[ -f /srv/caster/data/supporters.json ] || {
  printf '{"supporters":[]}\n' > /srv/caster/data/supporters.json
  chown "$DEPLOY_USER:$DEPLOY_USER" /srv/caster/data/supporters.json
}
# Until the first deploy, "current" points at a placeholder page.
if [ ! -e /srv/caster/site/current ]; then
  install -d -m 755 -o "$DEPLOY_USER" -g "$DEPLOY_USER" /srv/caster/site/releases/placeholder
  printf '<!doctype html><title>caster.ink</title><p>Coming soon.</p>\n' > /srv/caster/site/releases/placeholder/index.html
  chown -R "$DEPLOY_USER:$DEPLOY_USER" /srv/caster/site/releases/placeholder
  ln -s /srv/caster/site/releases/placeholder /srv/caster/site/current
  chown -h "$DEPLOY_USER:$DEPLOY_USER" /srv/caster/site/current
fi
install -m 755 "$HERE/bin/caster-activate" /usr/local/bin/caster-activate
install -m 755 "$HERE/bin/caster-close-public-ssh" /usr/local/sbin/caster-close-public-ssh

if [ -n "$TAILSCALE_AUTHKEY" ] || [ "$TAILSCALE_SSH" = 1 ]; then
  say "Tailscale"
  if ! command -v tailscale >/dev/null 2>&1; then
    # Tailscale's own package repository, signed with their key (the layout their install docs use).
    curl -fsSL "https://pkgs.tailscale.com/stable/$ID/$VERSION_CODENAME.noarmor.gpg" \
      -o /usr/share/keyrings/tailscale-archive-keyring.gpg
    curl -fsSL "https://pkgs.tailscale.com/stable/$ID/$VERSION_CODENAME.tailscale-keyring.list" \
      -o /etc/apt/sources.list.d/tailscale.list
    apt-get update -q
    apt-get install -y -q tailscale
  fi
  if [ "$TAILSCALE_INSTALL_ONLY" != 1 ]; then
    systemctl enable --now tailscaled
    if tailscale ip -4 >/dev/null 2>&1; then
      echo "Already on a tailnet: leaving its login as it is."
    else
      [ -n "$TAILSCALE_AUTHKEY" ] || die "not on a tailnet yet: run 'sudo tailscale up --ssh' in the console first, or give TAILSCALE_AUTHKEY"
      tailscale up --auth-key="$TAILSCALE_AUTHKEY" --hostname="$TAILSCALE_HOSTNAME"
    fi
    [ "$TAILSCALE_SSH" = 1 ] && tailscale set --ssh
    printf 'Tailscale address: %s\n' "$(tailscale ip -4 | head -1)"
  fi
fi
if [ "$TAILSCALE_SSH" = 1 ]; then   # remembered, so a later run doesn't open port 22 again
  install -d -m 755 /etc/caster
  touch /etc/caster/ssh-public-closed
fi

say "Country lookup: $GEO"
if [ "$GEO" = maxmind ]; then
  cat > /etc/GeoIP.conf <<EOF
AccountID $MAXMIND_ACCOUNT_ID
LicenseKey $MAXMIND_LICENSE_KEY
EditionIDs GeoLite2-Country
DatabaseDirectory /var/lib/GeoIP
EOF
  chmod 600 /etc/GeoIP.conf
  install -d /var/lib/GeoIP
  geoipupdate -v
  # Weekly update, then a reload so nginx reads the new file.
  cat > /etc/cron.d/caster-geoipupdate <<'EOF'
# m h dom mon dow user command
17 4 * * 3 root /usr/bin/geoipupdate && /usr/sbin/nginx -t -q && /bin/systemctl reload nginx
EOF
fi

say "nginx files"
install -d /etc/nginx/snippets /var/www/acme
install -m 644 "$HERE/nginx/caster-security.conf" /etc/nginx/snippets/caster-security.conf
install -m 644 "$HERE/nginx/caster-region.conf" /etc/nginx/snippets/caster-region.conf
install -m 644 "$HERE/nginx/caster-geo-$GEO.conf" /etc/nginx/conf.d/caster-geo.conf
install -m 644 "$HERE/nginx/caster-logs.conf" /etc/nginx/conf.d/caster-logs.conf   # access logs without full IPs
rm -f /etc/nginx/sites-enabled/default        # the stock "Welcome to nginx" site (sites-available/default stays)

render() {  # render <template> <target>: fill in the domain names; drop the www block when WITH_WWW isn't 1
  sed -e "s/__SERVER_NAMES__/$SERVER_NAMES/g" -e "s/__DOMAIN__/$DOMAIN/g" "$1" |
    if [ "$WITH_WWW" = 1 ]; then cat; else sed '/^# BEGIN www$/,/^# END www$/d'; fi > "$2"
  chmod 644 "$2"
}

if [ "$SKIP_FIREWALL" != 1 ]; then
  say "Firewall (ufw): 80, 443; SSH"
  ufw allow 80/tcp
  ufw allow 443/tcp
  if command -v tailscale >/dev/null 2>&1; then
    ufw allow in on tailscale0 to any port 22 proto tcp
  fi
  if [ -f /etc/caster/ssh-public-closed ]; then
    echo "Port 22 stays closed: SSH only through Tailscale."
  else
    ufw allow OpenSSH
  fi
  ufw --force enable
fi

if [ "$SKIP_TLS" != 1 ] && [ ! -f "/etc/letsencrypt/live/$DOMAIN/fullchain.pem" ]; then
  say "Certificate for $SERVER_NAMES (Let's Encrypt, HTTP-01)"
  render "$HERE/nginx/caster-acme.conf" /etc/nginx/sites-enabled/caster.conf
  nginx -t
  reload_nginx
  domains=(-d "$DOMAIN"); [ "$WITH_WWW" = 1 ] && domains+=(-d "www.$DOMAIN")
  if [ -n "$CERT_EMAIL" ]; then email=(--email "$CERT_EMAIL"); else email=(--register-unsafely-without-email); fi
  certbot certonly --webroot -w /var/www/acme "${domains[@]}" "${email[@]}" --agree-tos --non-interactive \
    || die "the certificate failed: check that DNS for $SERVER_NAMES points at this server and port 80 is reachable"
fi
install -d /etc/letsencrypt/renewal-hooks/deploy
printf '#!/bin/sh\n/usr/sbin/nginx -t -q && /bin/systemctl reload nginx\n' > /etc/letsencrypt/renewal-hooks/deploy/reload-nginx
chmod 755 /etc/letsencrypt/renewal-hooks/deploy/reload-nginx

say "Site config"
render "$HERE/nginx/caster-site.conf" /etc/nginx/sites-enabled/caster.conf
if [ "$SKIP_TLS" = 1 ] && [ ! -f "/etc/letsencrypt/live/$DOMAIN/fullchain.pem" ]; then
  echo "SKIP_TLS=1 and no certificate: the site config is installed but nginx won't load it until a certificate exists."
else
  nginx -t
  reload_nginx
fi

say "Automatic security updates"
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF

say "Done"
cat <<EOF
Site:       https://$DOMAIN/  (a placeholder page until the first deploy)
Deploy as:  $DEPLOY_USER@$TAILSCALE_HOSTNAME (server\\deploy.ps1 on your PC)
Downloads:  /srv/caster/downloads/   Names file: /srv/caster/data/supporters.json
Country:    $GEO$( [ "$GEO" = none ] && printf ' (every visitor counts as unknown: region-gated content is refused for all)' )
SSH:        $( if [ -f /etc/caster/ssh-public-closed ]; then echo "Tailscale only"; elif command -v tailscale >/dev/null 2>&1; then echo "Tailscale and public port 22 (close it with caster-close-public-ssh, run over Tailscale)"; else echo "public port 22"; fi )
EOF
