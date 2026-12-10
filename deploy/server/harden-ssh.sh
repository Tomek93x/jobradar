#!/usr/bin/env bash
# SSH: keys only, root without password. Run with sudo ONLY after `ssh admin@<server>` with
# the key works, otherwise you can lock yourself out. The file name starts with 00 so it wins
# over cloud images' 50-cloud-init.conf (sshd keeps the first value it reads).
set -euo pipefail

cat > /etc/ssh/sshd_config.d/00-hardening.conf <<'SSHD'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
PubkeyAuthentication yes
MaxAuthTries 4
X11Forwarding no
SSHD

sshd -t
systemctl reload ssh 2>/dev/null || systemctl reload sshd
sshd -T | grep -E '^(passwordauthentication|kbdinteractiveauthentication|permitrootlogin) '
