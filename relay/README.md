# CamViewer cloud relay

Watch the cameras and move them from outside the home network, through your own server.

```
camera ──LAN── home device ══ SSH tunnel ══▶ server ◀══ TLS ══ phone or PC (mobile data, other Wi-Fi)
               (PC or OpenWrt)               MediaMTX: video, rtsps://:8322
                                             nginx:    camera list + ONVIF, https://:8443
```

The cameras are behind the home router, so a device that stays at home (best an always-on
OpenWrt router or access point, or a PC that never leaves the house) opens an SSH connection to
the server and lends it each camera's RTSP and ONVIF ports, on the server's loopback only. On
the server:

- **MediaMTX** serves each camera's video over RTSP with TLS. It connects to a camera only while
  someone is watching it (`sourceOnDemand`), so the home upload is used only then.
- **nginx** serves the list of cameras and passes ONVIF requests (PTZ, saved positions) through
  to the camera.
- Everything asks for the **relay key**: the RTSPS password (user `camviewer`) and the
  `X-Relay-Key` header for HTTPS. The key never reaches the cameras; the cameras still check their
  own passwords for PTZ.
- The tunnel's SSH key can only open the cameras' loopback ports on the server: no shell, no
  other forwarding (`restrict,port-forwarding,permitlisten=...`).

The apps use the relay for a camera only when they can't reach the camera directly (not
answering at its address, or something else answering there). A cloud mark on the camera's
name shows it. Set it up with the cloud button on the Android camera wall, or **Cloud relay** at
the bottom of the Windows sidebar: the server's address and the key. The key ignores case.
Cameras are matched by their RTSP identity (realm), else by name.

libVLC 3 (the Windows app's player) can't open `rtsps://`, so the Windows app runs a small
bridge on 127.0.0.1: VLC speaks plain RTSP to it and the bridge carries the bytes to the relay
over TLS. Over TLS the relay offers SRTP (`RTP/SAVP`), which VLC's RTSP client rejects; the bridge
rewrites the description to `RTP/AVP`, and the session runs as plain RTP inside the TLS
connection. Nothing unencrypted leaves the PC.

## Server (Ubuntu with nginx and a Let's Encrypt certificate)

```sh
sh droplet/install.sh <certificate name>     # prints the new relay key
```

Then list the cameras and the tunnel's public key in `/etc/camviewer-relay/relay.json` (format:
[droplet/example/relay.json](droplet/example/relay.json)) and run `camviewer-relay-config`.
Write each camera password as plain text: the Windows app's `cameras.json` keeps it encrypted
(`dpapi:...`), and that form only works on the PC that wrote it.
Open TCP 8322 and 8443 if the server has a firewall. A certbot hook gives MediaMTX the renewed
certificate.

### What is on the server

Everything comes from the two scripts in `droplet/`; nothing is edited by hand.
`relay.json` is the only file you write, and the only one with secrets in it (root-only).
[droplet/example/](droplet/example/) holds what `camviewer-relay-config` writes from the
example `relay.json`, with made-up values.

| On the server | Written by | Example |
|---|---|---|
| `/etc/camviewer-relay/relay.json`: key, cameras, tunnel keys | you (`install.sh` starts it) | [relay.json](droplet/example/relay.json) |
| `/etc/mediamtx/mediamtx.yml`: RTSPS, one path per stream, pulled on demand | `camviewer-relay-config` | [mediamtx.yml](droplet/example/mediamtx.yml) |
| `/etc/nginx/sites-available/camviewer-relay`: key check, camera list, ONVIF per camera | `camviewer-relay-config` | [nginx-camviewer-relay.conf](droplet/example/nginx-camviewer-relay.conf) |
| `/var/lib/camviewer-relay/cameras.json`: what the apps read | `camviewer-relay-config` | [cameras.json](droplet/example/cameras.json) |
| `/var/lib/camrelay/.ssh/authorized_keys`: the tunnel may only open the cameras' ports | `camviewer-relay-config` | [authorized_keys](droplet/example/authorized_keys) |
| `/etc/mediamtx/tls/`: a copy of the certificate MediaMTX can read | `camviewer-relay-config` | |
| `/usr/local/bin/mediamtx` and `mediamtx.service` (user `mediamtx`) | `install.sh` | |
| `/etc/ssh/sshd_config.d/50-camrelay.conf`: the `camrelay` user, forwarding only | `install.sh` | |
| `/etc/letsencrypt/renewal-hooks/deploy/camviewer-relay`: re-run the config after renewal | `install.sh` | |

## Home tunnel

- **OpenWrt** (always on, recommended): `home/openwrt/camviewer-tunnel`, a procd service using
  dropbear's `dbclient`. It starts at boot, reconnects after a drop and checks the server's key
  (setup steps at the top of the file).
- **Windows**: `home/camviewer-tunnel.ps1 -Server camrelay@<server>`; to keep it running,
  register it as a scheduled task at logon. Only on a PC that stays on the cameras' network:
  on another network it would hand the server whatever answers at those addresses, and the
  relay is down whenever the PC is off.

The forwards (`server port:camera address:camera port`) must match `rtsp_port` and
`onvif_port` in relay.json. Give the cameras fixed addresses (a DHCP reservation or a static
address).

## Costs

The video crosses the home upload and the server twice (in and out). SD is about 0.5–1 Mbit/s,
HD 2–4 Mbit/s (about 1.5 GB an hour). The app opens the SD stream unless you choose HD.
