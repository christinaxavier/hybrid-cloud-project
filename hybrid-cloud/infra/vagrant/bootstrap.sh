#!/usr/bin/env bash
# Prepares an Ubuntu server (Vagrant VM or EC2) to run the application.
# Safe to run repeatedly. Must run as root.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

if ! command -v docker >/dev/null || ! command -v ufw >/dev/null; then
  apt-get update -q
  apt-get install -y -q docker.io ufw curl
fi
systemctl enable --now docker

# Let the "vagrant" (VM) or "ubuntu" (EC2) login use docker without sudo.
for user in vagrant ubuntu; do
  if id "$user" >/dev/null 2>&1; then usermod -aG docker "$user"; fi
done

# The container uses the host network so that UFW really filters it: ports
# published with "docker run -p" bypass UFW. This lets the non-root container
# user listen on port 80.
echo 'net.ipv4.ip_unprivileged_port_start=80' > /etc/sysctl.d/60-cirrus.conf
sysctl -q -p /etc/sysctl.d/60-cirrus.conf

docker --version
