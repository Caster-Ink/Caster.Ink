# What caster.ink needs from the server's owner

The short version of the request. Everything else (web server, HTTPS, country lookup, deploys, the payment service)
is set up by the caster.ink side with the scripts in `server/`. The full spec is `docs/server-setup.md`.

## The message

> caster.ink is ready to go on a server. All I need is a small Linux machine I can run myself:
>
> - Ubuntu 24.04 preferred (Debian 12 or Ubuntu 22.04 work too), as a VM (or a container that can run Docker), with
>   root over SSH.
> - A public IPv4 address (IPv6 too, if you have it), with ports 80 and 443 reachable from the internet. Port 22 only
>   for the first setup: after that, SSH runs over Tailscale and I close it.
> - About 2 CPU cores, 2 GB of RAM and 30 GB of disk.
>
> I'll set up and maintain everything on it. Two questions:
> 1. Is there a monthly traffic limit? For scale: a normal page is under 1 MB, opening one of the demo's workflows is
>    9-65 MB, the Windows setup program is 51 MB per download, and the Linux download will be 3.2 GB, later.
> 2. Are there host-level backups or snapshots of the VM?

## What stays with the server's owner

- The machine: power, network, the public IP and the open ports.
- Telling the caster.ink side about outages or maintenance.
- The console, if SSH over Tailscale ever stops working (public SSH is closed after setup).
- Host-level backups, if there are any (the site itself can always be redeployed from the repo; the payment
  service's database is backed up from inside the machine).

## What the caster.ink side does

- Points caster.ink's DNS at the machine (the domain is the caster.ink side's).
- Runs `server/setup.sh` once, then deploys and maintains everything with the other scripts in `server/`.
