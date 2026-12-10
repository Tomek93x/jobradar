#!/usr/bin/env bash
# First-time setup of a fresh Ubuntu VPS (run as root). Idempotent: safe to run again.
#   - admin user (default "admin", ADMIN_USER=...) with sudo and the given key; created if missing
#   - ufw: only 22, 80, 443 from the outside; k3s pod and service networks allowed inside
#   - fail2ban for sshd, unattended security upgrades
# SSH itself is hardened by harden-ssh.sh, only after key login as that user is confirmed.
# Usage: sudo [ADMIN_USER=admin] bootstrap.sh "<ssh public key line>"
set -euo pipefail

PUBKEY="${1:?usage: bootstrap.sh '<ssh public key>'}"
DEPLOY_USER=${ADMIN_USER:-admin}
export DEBIAN_FRONTEND=noninteractive

apt-get update -q
apt-get upgrade -yq
apt-get install -yq ufw fail2ban unattended-upgrades curl ca-certificates

# --- admin user ----------------------------------------------------------------------------
if ! id "$DEPLOY_USER" >/dev/null 2>&1; then
  adduser --disabled-password --gecos "" "$DEPLOY_USER"
fi
usermod -aG sudo "$DEPLOY_USER"
install -d -m 700 -o "$DEPLOY_USER" -g "$DEPLOY_USER" "/home/$DEPLOY_USER/.ssh"
KEYS="/home/$DEPLOY_USER/.ssh/authorized_keys"
touch "$KEYS"
grep -qxF "$PUBKEY" "$KEYS" || echo "$PUBKEY" >> "$KEYS"
chown "$DEPLOY_USER:$DEPLOY_USER" "$KEYS"
chmod 600 "$KEYS"
echo "$DEPLOY_USER ALL=(ALL) NOPASSWD:ALL" > "/etc/sudoers.d/90-$DEPLOY_USER"
chmod 440 "/etc/sudoers.d/90-$DEPLOY_USER"
visudo -cq

# --- firewall ------------------------------------------------------------------------------
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp
ufw allow 80/tcp
ufw allow 443/tcp
# k3s: pods (10.42.0.0/16) and services (10.43.0.0/16) must reach the node (API, DNS, kubelet).
ufw allow from 10.42.0.0/16 to any
ufw allow from 10.43.0.0/16 to any
ufw --force enable

# --- fail2ban ------------------------------------------------------------------------------
cat > /etc/fail2ban/jail.d/sshd.local <<'JAIL'
[sshd]
enabled = true
backend = systemd
maxretry = 5
findtime = 10m
bantime = 1h
JAIL
systemctl enable --now fail2ban
systemctl restart fail2ban

# --- automatic security updates ------------------------------------------------------------
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'APT'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::AutocleanInterval "7";
APT
systemctl enable --now unattended-upgrades

echo "bootstrap done"
