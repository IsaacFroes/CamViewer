# CamViewer cloud relay

Watch the cameras and move them from outside the home network, through your own server.

```
camera ──LAN── home device ══ SSH tunnel ══▶ server ◀══ TLS ══ phone or PC (mobile data, other Wi-Fi)
               (PC or OpenWrt)               MediaMTX: video, rtsps://:8322
                                             nginx:    camera list + ONVIF, https://:8443
```

The cameras are behind the home router, so a device at home (this PC, or better an always-on
OpenWrt router or access point) opens an SSH connection to the server and lends it each
camera's RTSP and ONVIF ports, on the server's loopback only. On the server:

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

Then list the cameras and the tunnel's public key in `/etc/camviewer-relay/relay.json` (see
the top of `droplet/camviewer-relay-config` for the format) and run `camviewer-relay-config`.
Write each camera password as plain text: the Windows app's `cameras.json` keeps it encrypted
(`dpapi:...`), and that form only works on the PC that wrote it.
Open TCP 8322 and 8443 if the server has a firewall. A certbot hook gives MediaMTX the renewed
certificate.

## Home tunnel

- **OpenWrt** (always on): `home/openwrt/camviewer-tunnel`, a procd service using dropbear's
  `dbclient`.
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
