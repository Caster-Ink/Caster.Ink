#!/usr/bin/env bash
# Runs inside a throwaway Ubuntu container (server/test/run.ps1 starts it). Exercises setup.sh, the nginx config and
# caster-activate with the real built site, and prints PASS/FAIL per check. Exit code 1 if any check failed.
# What it can't do in a container: the firewall, the Let's Encrypt certificate (a self-signed one stands in), systemd,
# and a real MaxMind lookup (a header stands in for the country; the GeoIP2 module is loaded against MaxMind's test DB).
set -uo pipefail
S=/root/server
TGZ=/root/site.tgz
fails=0
pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; fails=$((fails + 1)); }
check() { if [ "$2" = "$3" ]; then pass "$1"; else fail "$1  (expected '$2', got '$3')"; fi; }
has() { case "$3" in *"$2"*) pass "$1" ;; *) fail "$1  (expected to contain '$2', got '$3')" ;; esac; }

echo "== $(. /etc/os-release; echo "$PRETTY_NAME")"
bash -n "$S/setup.sh" && pass "setup.sh parses" || fail "setup.sh parses"
bash -n "$S/bin/caster-activate" && pass "caster-activate parses" || fail "caster-activate parses"
bash -n "$S/bin/caster-close-public-ssh" && pass "caster-close-public-ssh parses" || fail "caster-close-public-ssh parses"

echo "== tools for the test (openssl, curl)"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q >/dev/null && apt-get install -y -q openssl curl >/dev/null || { echo "apt failed"; exit 1; }

echo "== a self-signed certificate where Let's Encrypt's would be"
mkdir -p /etc/letsencrypt/live/caster.ink
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=caster.ink" \
  -addext "subjectAltName=DNS:caster.ink,DNS:www.caster.ink" \
  -keyout /etc/letsencrypt/live/caster.ink/privkey.pem -out /etc/letsencrypt/live/caster.ink/fullchain.pem 2>/dev/null

echo "== setup.sh"
DEPLOY_KEY="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITestKeyOnly test" SKIP_TLS=1 SKIP_FIREWALL=1 \
  bash "$S/setup.sh" > /root/setup.log 2>&1
rc=$?
check "setup.sh exit code" 0 "$rc"
[ "$rc" = 0 ] || { tail -30 /root/setup.log; exit 1; }
echo "   nginx: $(nginx -v 2>&1)"
check "deploy user exists" yes "$(id caster-deploy >/dev/null 2>&1 && echo yes || echo no)"
check "authorized_keys mode" 600 "$(stat -c %a /home/caster-deploy/.ssh/authorized_keys)"
check "incoming/ not world-readable" 700 "$(stat -c %a /srv/caster/incoming)"
check "placeholder is live" "/srv/caster/site/releases/placeholder" "$(readlink -f /srv/caster/site/current)"
check "default site removed" no "$( [ -e /etc/nginx/sites-enabled/default ] && echo yes || echo no )"
check "no MaxMind key -> geo-none config" yes "$(grep -q 'map \$host \$caster_country_raw' /etc/nginx/conf.d/caster-geo.conf && echo yes || echo no)"
check "auto-upgrades on" yes "$(grep -q 'Unattended-Upgrade "1"' /etc/apt/apt.conf.d/20auto-upgrades && echo yes || echo no)"

C="curl -sk --resolve caster.ink:443:127.0.0.1 --resolve caster.ink:80:127.0.0.1 --resolve www.caster.ink:443:127.0.0.1 --resolve www.caster.ink:80:127.0.0.1"
code() { $C -o /dev/null -w '%{http_code}' "$@"; }
hdr() { $C -o /dev/null -D - "${@:2}" | tr -d '\r' | grep -i "^$1:" | head -1 | cut -d' ' -f2-; }

echo "== no country lookup: everyone counts as unknown"
check "geo.json, no lookup" '{"country":""}' "$($C https://caster.ink/geo.json)"

echo "== deploy the real site with caster-activate (as caster-deploy)"
cp "$TGZ" /srv/caster/site/incoming.tgz && chown caster-deploy: /srv/caster/site/incoming.tgz
su caster-deploy -s /bin/bash -c "caster-activate /srv/caster/site/incoming.tgz" > /root/activate.log 2>&1
check "caster-activate exit code" 0 "$?"
first="$(readlink -f /srv/caster/site/current)"
has "live is a new release" "/srv/caster/site/releases/20" "$first"
check "uploaded archive removed" no "$( [ -e /srv/caster/site/incoming.tgz ] && echo yes || echo no )"
check "release files owned by caster-deploy" caster-deploy "$(stat -c %U "$first/index.html")"

echo "== region still unknown: gated paths refused"
check "/docs-img/ refused (unknown)" 403 "$(code https://caster.ink/docs-img/setup.png)"

echo "== a test-only country source: the X-Test-Country header (replaces the geo-none config)"
cat > /etc/nginx/conf.d/caster-geo.conf <<'EOF'
map $http_x_test_country $caster_country_raw {
    default "";
    "~^(?<tc>[A-Z]{2})$" $tc;
}
include /etc/nginx/snippets/caster-region.conf;
EOF
nginx -t -q && nginx -s reload && sleep 1
US=(-H "X-Test-Country: US"); DE=(-H "X-Test-Country: DE")

echo "== redirects"
check "http -> https" 301 "$(code http://caster.ink/docs/)"
check "http -> https, Location" "https://caster.ink/docs/" "$(hdr Location http://caster.ink/docs/)"
check "www -> apex" "https://caster.ink/" "$(hdr Location https://www.caster.ink/)"
check "acme path served on port 80" 404 "$(code http://caster.ink/.well-known/acme-challenge/none)"
check "/docs -> /docs/" 301 "$(code https://caster.ink/docs)"
has "/docs -> /docs/, Location" "/docs/" "$(hdr Location https://caster.ink/docs)"

echo "== pages and headers"
check "home 200" 200 "$(code https://caster.ink/)"
has "home is HTML" "text/html" "$(hdr Content-Type https://caster.ink/)"
check "home no-cache" no-cache "$(hdr Cache-Control https://caster.ink/)"
has "HSTS" "max-age=31536000" "$(hdr Strict-Transport-Security https://caster.ink/)"
check "nosniff" nosniff "$(hdr X-Content-Type-Options https://caster.ink/)"
check "docs page 200" 200 "$(code https://caster.ink/docs/using/review-stops/)"
check "missing page 404" 404 "$(code https://caster.ink/no-such-page/)"
check "sw.js 200" 200 "$(code https://caster.ink/demo/sw.js)"
has "sw.js is JavaScript" "javascript" "$(hdr Content-Type https://caster.ink/demo/sw.js)"
check "sw.js no-cache" no-cache "$(hdr Cache-Control https://caster.ink/demo/sw.js)"
has "sw.js has nosniff too" nosniff "$(hdr X-Content-Type-Options https://caster.ink/demo/sw.js)"
asset="$(grep -o '/_astro/[^"]*\.css' "$first/index.html" | head -1)"
check "/_astro/ immutable" "public, max-age=31536000, immutable" "$(hdr Cache-Control "https://caster.ink$asset")"
check "pagefind script 200" 200 "$(code https://caster.ink/pagefind/pagefind.js)"
pf="$(cd "$first" && ls pagefind/*.pagefind 2>/dev/null | head -1)"
[ -n "$pf" ] && check ".pagefind type" "application/octet-stream" "$(hdr Content-Type "https://caster.ink/$pf")"
has "gzip on JSON" gzip "$($C -o /dev/null -D - -H 'Accept-Encoding: gzip' "${US[@]}" https://caster.ink/demo/tapes/batch/tape.json | tr -d '\r' | grep -i '^content-encoding:')"

echo "== geo.json"
check "geo.json US" '{"country":"US"}' "$($C "${US[@]}" https://caster.ink/geo.json)"
check "geo.json DE" '{"country":"DE"}' "$($C "${DE[@]}" https://caster.ink/geo.json)"
check "geo.json XX (Cloudflare unknown)" '{"country":""}' "$($C -H 'X-Test-Country: XX' https://caster.ink/geo.json)"
check "geo.json none" '{"country":""}' "$($C https://caster.ink/geo.json)"
has "geo.json is JSON" "application/json" "$(hdr Content-Type https://caster.ink/geo.json)"
check "geo.json no-store" no-store "$(hdr Cache-Control https://caster.ink/geo.json)"

echo "== region-gated paths"
glb="$(cd "$first" && find demo/tapes -name '*.glb' | head -1)"
obj="$(cd "$first" && find demo/tapes -name '*.obj' | head -1)"
stl="$(cd "$first" && find demo/tapes -name '*.stl' | head -1)"
zip="$(cd "$first" && find demo/tapes -name '*.zip' | head -1)"
for p in /docs-img/setup.png /img/still-barrel.png /demo/tapes/index.json "/$glb"; do
  check "US  $p" 200 "$(code "${US[@]}" "https://caster.ink$p")"
  check "DE  $p" 403 "$(code "${DE[@]}" "https://caster.ink$p")"
  check "XX  $p" 403 "$(code -H 'X-Test-Country: XX' "https://caster.ink$p")"
  check "KR  $p" 403 "$(code -H 'X-Test-Country: KR' "https://caster.ink$p")"
  check "GB  $p" 403 "$(code -H 'X-Test-Country: GB' "https://caster.ink$p")"
  check "none $p" 403 "$(code "https://caster.ink$p")"
done
has "gated: private" private "$(hdr Cache-Control "${US[@]}" https://caster.ink/docs-img/setup.png)"
check "tapes index: private, no-cache" "private, no-cache" "$(hdr Cache-Control "${US[@]}" https://caster.ink/demo/tapes/index.json)"
check "PNG type" image/png "$(hdr Content-Type "${US[@]}" https://caster.ink/docs-img/setup.png)"
check ".glb type" model/gltf-binary "$(hdr Content-Type "${US[@]}" "https://caster.ink/$glb")"
[ -n "$obj" ] && check ".obj type" model/obj "$(hdr Content-Type "${US[@]}" "https://caster.ink/$obj")"
[ -n "$stl" ] && check ".stl type" model/stl "$(hdr Content-Type "${US[@]}" "https://caster.ink/$stl")"
[ -n "$zip" ] && check ".zip type" application/zip "$(hdr Content-Type "${US[@]}" "https://caster.ink/$zip")"

echo "== downloads"
head -c 1048576 /dev/urandom > /srv/caster/downloads/CasterInk-Setup-0.0.0-test.exe
(cd /srv/caster/downloads && sha256sum CasterInk-Setup-0.0.0-test.exe > CasterInk-Setup-0.0.0-test.exe.sha256)
D=https://caster.ink/downloads/CasterInk-Setup-0.0.0-test.exe
check "download US" 200 "$(code "${US[@]}" $D)"
check "download DE" 403 "$(code "${DE[@]}" $D)"
check "download none" 403 "$(code $D)"
check "download disposition" attachment "$(hdr Content-Disposition "${US[@]}" $D)"
check "download type" application/octet-stream "$(hdr Content-Type "${US[@]}" $D)"
check "download resumes (range)" 206 "$(code "${US[@]}" -r 100-199 $D)"
check "download not gzipped" "" "$($C -o /dev/null -D - -H 'Accept-Encoding: gzip' "${US[@]}" $D | tr -d '\r' | grep -i '^content-encoding:')"
has ".sha256 is text" text/plain "$(hdr Content-Type "${US[@]}" $D.sha256)"
check "incoming/ not served" 404 "$(code "${US[@]}" https://caster.ink/incoming/)"

echo "== access log: no full IP addresses, no query strings"
$C "https://caster.ink/thanks/?session_id=cs_test_SECRETVALUE" -o /dev/null
$C "http://caster.ink/?q=SECRETVALUE" -o /dev/null
$C "https://caster.ink/no-such-file-here.png" -o /dev/null
sleep 1
log="$(cat /var/log/nginx/access.log)"
has "log line has 127.0.0.0" "127.0.0.0 [" "$log"
check "no full 127.0.0.1 in the access log" 0 "$(grep -c '127\.0\.0\.1' /var/log/nginx/access.log)"
check "no query strings in the access log" 0 "$(grep -c 'SECRETVALUE' /var/log/nginx/access.log)"
has "thanks request logged without its query" '"GET /thanks/' "$log"   # nginx logs it as /thanks/index.html
check "missing file not written to the error log" 0 "$(grep -c 'no-such-file-here' /var/log/nginx/error.log)"

echo "== names file and service"
check "supporters.json" '{"supporters":[]}' "$($C https://caster.ink/supporters.json)"
check "supporters.json no-store" no-store "$(hdr Cache-Control https://caster.ink/supporters.json)"
check "/service/ 502 until the service runs" 502 "$(code https://caster.ink/service/v1/health)"

echo "== caster-activate: list, rollback, keep 3, refuse an incomplete archive"
deploy() { sleep 1.1; cp "$1" /srv/caster/site/incoming.tgz && chown caster-deploy: /srv/caster/site/incoming.tgz
  su caster-deploy -s /bin/bash -c "caster-activate /srv/caster/site/incoming.tgz" >/dev/null 2>&1; }
deploy "$TGZ"; second="$(readlink -f /srv/caster/site/current)"
check "second deploy is live" yes "$( [ "$second" != "$first" ] && echo yes || echo no)"
has "--list marks the live one" "$(basename "$second")  (live)" "$(su caster-deploy -s /bin/bash -c 'caster-activate --list')"
su caster-deploy -s /bin/bash -c "caster-activate --rollback" >/dev/null
check "rollback goes to the first" "$first" "$(readlink -f /srv/caster/site/current)"
check "site still answers after rollback" 200 "$(code https://caster.ink/)"
deploy "$TGZ"; deploy "$TGZ"; deploy "$TGZ"
n="$(find /srv/caster/site/releases -mindepth 1 -maxdepth 1 -type d | wc -l)"
check "releases kept (newest 3)" 3 "$n"
live="$(readlink -f /srv/caster/site/current)"
mkdir -p /root/bad && echo hi > /root/bad/readme.txt && tar -czf /root/bad.tgz -C /root/bad .
cp /root/bad.tgz /srv/caster/site/incoming.tgz && chown caster-deploy: /srv/caster/site/incoming.tgz
su caster-deploy -s /bin/bash -c "caster-activate /srv/caster/site/incoming.tgz" >/dev/null 2>&1
check "incomplete archive refused" 1 "$?"
check "live unchanged after refusal" "$live" "$(readlink -f /srv/caster/site/current)"

echo "== setup.sh runs again without harm"
DEPLOY_KEY="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITestKeyOnly test" SKIP_TLS=1 SKIP_FIREWALL=1 \
  bash "$S/setup.sh" > /root/setup2.log 2>&1
check "second setup.sh exit code" 0 "$?"
check "live release kept" "$live" "$(readlink -f /srv/caster/site/current)"
check "downloads kept" 200 "$(code "${US[@]}" $D)"

echo "== Tailscale: install from Tailscale's repository (joining needs a real key, so install only)"
DEPLOY_KEY="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITestKeyOnly test" SKIP_TLS=1 SKIP_FIREWALL=1 \
  TAILSCALE_AUTHKEY="tskey-test-not-real" TAILSCALE_INSTALL_ONLY=1 bash "$S/setup.sh" > /root/setup3.log 2>&1
check "setup.sh with Tailscale (install only) exit code" 0 "$?"
check "tailscale installed" yes "$(command -v tailscale >/dev/null && echo yes || echo no)"
echo "   $(tailscale version 2>/dev/null | head -1)"
check "Tailscale repo is signed-by its key" yes "$(grep -q 'signed-by=/usr/share/keyrings/tailscale-archive-keyring.gpg' /etc/apt/sources.list.d/tailscale.list && echo yes || echo no)"
check "close script installed" yes "$( [ -x /usr/local/sbin/caster-close-public-ssh ] && echo yes || echo no)"
/usr/local/sbin/caster-close-public-ssh > /root/close1.log 2>&1
check "close refuses outside SSH" 1 "$?"
SSH_CONNECTION="203.0.113.5 50022 172.17.0.2 22" /usr/local/sbin/caster-close-public-ssh > /root/close2.log 2>&1
check "close refuses a session not from Tailscale" 1 "$?"
has "close says nothing changed" "Nothing was changed" "$(cat /root/close2.log)"
check "no 'closed' marker after refusal" no "$( [ -e /etc/caster/ssh-public-closed ] && echo yes || echo no)"

echo "== Tailscale SSH mode: no deploy key, port 22 remembered as closed"
rm -f /home/caster-deploy/.ssh/authorized_keys
SKIP_TLS=1 SKIP_FIREWALL=1 TAILSCALE_SSH=1 TAILSCALE_INSTALL_ONLY=1 bash "$S/setup.sh" > /root/setup4.log 2>&1
check "setup.sh, Tailscale SSH, no DEPLOY_KEY: exit code" 0 "$?"
check "no authorized_keys written" no "$( [ -e /home/caster-deploy/.ssh/authorized_keys ] && echo yes || echo no)"
check "port 22 remembered as closed" yes "$( [ -e /etc/caster/ssh-public-closed ] && echo yes || echo no)"
check "site still live after the rerun" 200 "$(code https://caster.ink/)"
rm -f /etc/caster/ssh-public-closed
SKIP_TLS=1 SKIP_FIREWALL=1 bash "$S/setup.sh" > /root/setup5.log 2>&1
check "setup.sh without a key or Tailscale SSH refuses" 1 "$?"

echo "== the GeoIP2 module with MaxMind's test database (lookup source: X-Forwarded-For, test only)"
if apt-get install -y -q libnginx-mod-http-geoip2 >/dev/null 2>&1; then
  pass "libnginx-mod-http-geoip2 installs"
  if curl -sfL -o /var/lib/GeoIP-test.mmdb https://raw.githubusercontent.com/maxmind/MaxMind-DB/main/test-data/GeoIP2-Country-Test.mmdb; then
    sed -e 's#/var/lib/GeoIP/GeoLite2-Country.mmdb#/var/lib/GeoIP-test.mmdb#' \
        -e 's#\$caster_country_raw country iso_code;#$caster_country_raw source=$http_x_forwarded_for country iso_code;#' \
        "$S/nginx/caster-geo-maxmind.conf" > /etc/nginx/conf.d/caster-geo.conf
    if nginx -t -q 2>/dev/null; then
      pass "maxmind config loads"
      nginx -s reload; sleep 1
      check "lookup 81.2.69.160 (GB in the test DB)" '{"country":"GB"}' "$($C -H 'X-Forwarded-For: 81.2.69.160' https://caster.ink/geo.json)"
      check "GB refused" 403 "$(code -H 'X-Forwarded-For: 81.2.69.160' https://caster.ink/docs-img/setup.png)"
      check "unknown IP -> empty" '{"country":""}' "$($C -H 'X-Forwarded-For: 10.0.0.1' https://caster.ink/geo.json)"
    else
      fail "maxmind config loads: $(nginx -t 2>&1 | tail -2)"
    fi
  else
    fail "download MaxMind's test database"
  fi
else
  fail "libnginx-mod-http-geoip2 installs"
fi
apt-get install -s -q geoipupdate >/dev/null 2>&1 && pass "geoipupdate available from this release's sources" || fail "geoipupdate available from this release's sources"

echo
if [ "$fails" = 0 ]; then echo "All checks passed"; else echo "$fails check(s) failed"; exit 1; fi
