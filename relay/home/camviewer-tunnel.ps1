# Keeps the CamViewer relay tunnel open from a Windows PC on the cameras' network.
#
# The relay server can't reach the cameras (they're behind the home router), so this PC opens
# an SSH connection to it and lends it each camera's RTSP and ONVIF ports, on the server's
# loopback only. The server's camrelay account accepts nothing else from this key.
#
#   powershell -File camviewer-tunnel.ps1 -Server camrelay@relay.example.org
#
# Key: ssh-keygen -t ed25519 -N '""' -C camviewer-tunnel -f $env:USERPROFILE\.ssh\camviewer_relay
# then put the .pub line in the server's /etc/camviewer-relay/relay.json "tunnel_keys".
param(
    [Parameter(Mandatory = $true)][string]$Server,
    [string]$Key = "$env:USERPROFILE\.ssh\camviewer_relay",
    # server loopback port : camera address : camera port, as in relay.json
    [string[]]$Forward = @('18554:192.168.1.10:554', '18899:192.168.1.10:8899', '18567:192.168.1.10:34567')
)

$ssh = "$env:windir\System32\OpenSSH\ssh.exe"
$sshArgs = @('-N', '-T',
    '-o', 'BatchMode=yes',
    '-o', 'ExitOnForwardFailure=yes',   # a stale session still holds the port: retry later
    '-o', 'ServerAliveInterval=20',
    '-o', 'ServerAliveCountMax=3',
    '-o', 'StrictHostKeyChecking=accept-new',
    '-i', $Key)
foreach ($f in $Forward) { $sshArgs += @('-R', "127.0.0.1:$f") }

while ($true) {
    & $ssh @sshArgs $Server
    Start-Sleep -Seconds 15
}
