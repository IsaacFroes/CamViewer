#!/bin/sh
# Sets up the CamViewer cloud relay on an Ubuntu server that already has nginx and a
# Let's Encrypt certificate (certbot). Safe to run again.
#
#   sh install.sh <certificate name in /etc/letsencrypt/live>
#
# Installs MediaMTX (video over RTSPS), a "camrelay" SSH account that can only open the home
# tunnel's ports on this server's loopback, the gate to the cameras' recordings, the config
# generator and a certbot hook. Then edit
# /etc/camviewer-relay/relay.json (cameras) and run camviewer-relay-config.
set -eu

MTX_VERSION="v1.22.1"
MTX_SHA256="654fefeaefacec7af6b439ab918cddef24189111a50a6df23ee29aa0c0c31d13"  # linux_amd64 tarball
CERT_NAME="${1:?usage: install.sh <certificate name in /etc/letsencrypt/live>}"
HERE="$(cd "$(dirname "$0")" && pwd)"

[ -d "/etc/letsencrypt/live/$CERT_NAME" ] || { echo "no certificate $CERT_NAME"; exit 1; }

# --- MediaMTX ------------------------------------------------------------------------------
if ! /usr/local/bin/mediamtx --version 2>/dev/null | grep -qx "$MTX_VERSION"; then
  tmp="$(mktemp -d)"
  base="https://github.com/bluenviron/mediamtx/releases/download/$MTX_VERSION"
  file="mediamtx_${MTX_VERSION}_linux_amd64.tar.gz"
  curl -fsSL -o "$tmp/$file" "$base/$file"
  echo "$MTX_SHA256  $tmp/$file" | sha256sum -c -
  tar -xzf "$tmp/$file" -C "$tmp" mediamtx
  install -m 755 "$tmp/mediamtx" /usr/local/bin/mediamtx
  rm -rf "$tmp"
fi
id mediamtx >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin mediamtx
install -d -m 750 -o root -g mediamtx /etc/mediamtx /etc/mediamtx/tls

cat > /etc/systemd/system/mediamtx.service <<'EOF'
[Unit]
Description=MediaMTX (CamViewer cloud relay: camera video over RTSPS)
After=network-online.target
Wants=network-online.target

[Service]
User=mediamtx
Group=mediamtx
ExecStart=/usr/local/bin/mediamtx /etc/mediamtx/mediamtx.yml
Restart=always
RestartSec=5
MemoryMax=150M
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
AmbientCapabilities=

[Install]
WantedBy=multi-user.target
EOF

# --- the home tunnel's account ----------------------------------------------------------------
id camrelay >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/camrelay \
  --shell /usr/sbin/nologin camrelay
install -d -m 700 -o camrelay -g camrelay /var/lib/camrelay/.ssh
touch /var/lib/camrelay/.ssh/authorized_keys
chown camrelay:camrelay /var/lib/camrelay/.ssh/authorized_keys
chmod 600 /var/lib/camrelay/.ssh/authorized_keys

cat > /etc/ssh/sshd_config.d/50-camrelay.conf <<'EOF'
# CamViewer relay: the home tunnel may only forward ports to this server (see authorized_keys)
Match User camrelay
    AllowTcpForwarding remote
    GatewayPorts no
    X11Forwarding no
    AllowAgentForwarding no
    PermitTTY no
    ClientAliveInterval 30
    ClientAliveCountMax 3
EOF
sshd -t
systemctl reload ssh

# --- the recordings gate (nginx hands it the app's connection after checking the key) ----------
install -m 755 "$HERE/camviewer-dvrip-gate" /usr/local/sbin/camviewer-dvrip-gate
cat > /etc/systemd/system/camviewer-dvrip-gate.service <<'UNIT'
[Unit]
Description=CamViewer relay: the cameras' recordings (XMEye DVR-IP) behind nginx
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=/usr/bin/python3 /usr/local/sbin/camviewer-dvrip-gate
DynamicUser=yes
Restart=always
RestartSec=5
MemoryMax=60M
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_INET AF_INET6

[Install]
WantedBy=multi-user.target
UNIT

# --- config generator, cert hook, initial config -----------------------------------------------
install -m 755 "$HERE/camviewer-relay-config" /usr/local/sbin/camviewer-relay-config
install -d -m 755 /etc/letsencrypt/renewal-hooks/deploy
cat > /etc/letsencrypt/renewal-hooks/deploy/camviewer-relay <<'EOF'
#!/bin/sh
# a renewed certificate: give MediaMTX its copy and restart it
[ -f /etc/camviewer-relay/relay.json ] && /usr/local/sbin/camviewer-relay-config
EOF
chmod 755 /etc/letsencrypt/renewal-hooks/deploy/camviewer-relay

install -d -m 700 /etc/camviewer-relay
if [ ! -f /etc/camviewer-relay/relay.json ]; then
  key="$(python3 -c 'import secrets; a="abcdefghjkmnpqrstuvwxyz23456789"; print("-".join("".join(secrets.choice(a) for _ in range(5)) for _ in range(4)))')"
  cat > /etc/camviewer-relay/relay.json <<EOF
{
  "cert_dir": "/etc/letsencrypt/live/$CERT_NAME",
  "rtsps_port": 8322,
  "https_port": 8443,
  "key": "$key",
  "tunnel_keys": [],
  "cameras": []
}
EOF
  chmod 600 /etc/camviewer-relay/relay.json
  echo "relay key (the app's Key): $key"
fi

systemctl daemon-reload
systemctl enable mediamtx camviewer-dvrip-gate >/dev/null
/usr/local/sbin/camviewer-relay-config
systemctl start mediamtx
systemctl restart camviewer-dvrip-gate
echo "next: add the cameras and the home tunnel's public key to /etc/camviewer-relay/relay.json,"
echo "then run camviewer-relay-config (see relay/README.md)"
