"""Find cameras on the local network.

Three methods, combined:
  * ONVIF WS-Discovery (multicast) - most modern IP cameras answer.
  * XMEye/DVRIP broadcast search on UDP 34569 - cheap Chinese cameras.
  * TCP sweep of every address on each local /24 for common camera ports.
"""
import concurrent.futures as cf
import ipaddress
import json
import re
import select
import socket
import struct
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from urllib.parse import unquote

from .i18n import tr
from .rtsp import rtsp_identity, tcp_open

# Ports that indicate a camera (80 is only collected for information).
CAMERA_PORTS = [554, 8554, 34567, 37777, 8000, 8899, 2020]
SWEEP_PORTS = CAMERA_PORTS + [80]


@dataclass
class FoundDevice:
    ip: str
    ports: set = field(default_factory=set)
    name: str = ""
    model: str = ""
    mac: str = ""
    server: str = ""
    realm: str = ""
    sources: set = field(default_factory=set)   # onvif / xmeye / ports
    aliases: list = field(default_factory=list)  # other IPs of the same camera

    @property
    def rtsp_port(self) -> int:
        if 554 in self.ports or not self.ports:
            return 554
        return 8554 if 8554 in self.ports else 554

    @property
    def preset(self) -> str:
        text = f"{self.name} {self.model} {self.server}".lower()
        if "xmeye" in self.sources or 34567 in self.ports or "h264dvr" in text:
            return "xmeye"
        for key, words in (("hikvision", ("hikvision", "hik")), ("dahua", ("dahua", "amcrest", "lorex")),
                           ("reolink", ("reolink",)), ("tapo", ("tapo", "tp-link", "vigi")),
                           ("uniview", ("uniview", "unv")), ("axis", ("axis",))):
            if any(w in text for w in words):
                return key
        if 37777 in self.ports:
            return "dahua"
        if 8000 in self.ports and 554 in self.ports:
            return "hikvision"
        if 2020 in self.ports:
            return "tapo"
        return ""

    def is_camera(self) -> bool:
        if self.sources & {"onvif", "xmeye"}:
            return True
        strong = self.ports & {554, 8554, 34567, 37777, 8899, 2020}
        return bool(strong)


def local_ipv4s() -> list[str]:
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:  # no packet is sent: this only asks the OS which interface it would use
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith(("127.", "169.254.", "0.")))


def local_subnets(ips: list[str]) -> list[ipaddress.IPv4Network]:
    nets = []
    for ip in ips:
        net = ipaddress.ip_network(f"{ip}/24", strict=False)
        if net not in nets:
            nets.append(net)
    return nets


# ---------------------------------------------------------------- ONVIF ---
_WSD_PROBE = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
    'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
    'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
    'xmlns:dn="http://www.onvif.org/ver10/network/wsdl">'
    '<e:Header><w:MessageID>uuid:{id}</w:MessageID>'
    '<w:To e:mustUnderstand="true">urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>'
    '<w:Action e:mustUnderstand="true">http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action>'
    '</e:Header><e:Body><d:Probe>{types}</d:Probe></e:Body></e:Envelope>'
)


def ws_discovery(local_ips: list[str], timeout: float = 3.0) -> dict[str, FoundDevice]:
    found: dict[str, FoundDevice] = {}
    socks = []
    for lip in local_ips:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(lip))
            s.bind((lip, 0))
            for types in ("<d:Types>dn:NetworkVideoTransmitter</d:Types>", ""):
                msg = _WSD_PROBE.format(id=uuid.uuid4(), types=types)
                s.sendto(msg.encode(), ("239.255.255.250", 3702))
            socks.append(s)
        except OSError:
            continue
    end = time.monotonic() + timeout
    while socks and time.monotonic() < end:
        ready, _, _ = select.select(socks, [], [], 0.25)
        for s in ready:
            try:
                data, addr = s.recvfrom(65535)
            except OSError:
                continue
            text = data.decode("utf-8", "replace")
            if "ProbeMatch" not in text:
                continue
            ip = addr[0]
            xaddrs = " ".join(re.findall(r"XAddrs>([^<]+)<", text))
            m = re.search(r"https?://([\d.]+)", xaddrs)
            if m:
                ip = m.group(1)
            scopes = " ".join(re.findall(r"Scopes[^>]*>([^<]+)<", text))
            dev = found.setdefault(ip, FoundDevice(ip))
            dev.sources.add("onvif")
            pm = re.search(r"https?://[\d.]+:(\d+)", xaddrs)
            dev.ports.add(int(pm.group(1)) if pm else 80)
            for scope in scopes.split():
                if "/name/" in scope and not dev.name:
                    dev.name = unquote(scope.rsplit("/name/", 1)[1])
                elif "/hardware/" in scope and not dev.model:
                    dev.model = unquote(scope.rsplit("/hardware/", 1)[1])
                elif "/mac/" in scope and not dev.mac:
                    dev.mac = scope.rsplit("/mac/", 1)[1]
    for s in socks:
        s.close()
    return found


# ---------------------------------------------------------------- XMEye ---
_XM_SEARCH = bytes.fromhex("ff00000000000000000000000000fa0500000000")


def xmeye_discovery(local_ips: list[str], timeout: float = 2.5) -> dict[str, FoundDevice]:
    found: dict[str, FoundDevice] = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(("0.0.0.0", 34569))   # some devices reply by broadcast to this port
    except OSError:
        s.bind(("0.0.0.0", 0))
    targets = {"255.255.255.255"} | {str(n.broadcast_address) for n in local_subnets(local_ips)}
    for t in targets:
        try:
            s.sendto(_XM_SEARCH, (t, 34569))
        except OSError:
            pass
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        ready, _, _ = select.select([s], [], [], 0.25)
        if not ready:
            continue
        try:
            data, addr = s.recvfrom(65535)
        except OSError:
            continue
        if len(data) <= 20 or data[0] != 0xFF:
            continue
        try:
            info = json.loads(data[20:].rstrip(b"\x00").decode("utf-8", "replace"))
            net = info.get("NetWork.NetCommon", {})
        except ValueError:
            net = {}
        ip = addr[0]
        host_ip = net.get("HostIP", "")
        if isinstance(host_ip, str) and host_ip.startswith("0x"):
            try:
                ip = socket.inet_ntoa(struct.pack("<I", int(host_ip, 16)))
            except (ValueError, struct.error):
                pass
        dev = found.setdefault(ip, FoundDevice(ip))
        dev.sources.add("xmeye")
        dev.ports.add(int(net.get("TCPPort", 34567) or 34567))
        dev.name = dev.name or net.get("HostName", "")
        dev.mac = dev.mac or net.get("MAC", "")
    s.close()
    return found


# ------------------------------------------------------ finding a camera ---
def norm_mac(mac: str) -> str:
    return mac.strip().lower().replace(":", "-")


def arp_table() -> dict[str, str]:
    """IP -> MAC of devices this PC has talked to recently."""
    try:
        out = subprocess.run(["arp", "-a"], capture_output=True, text=True, timeout=5,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    return {m.group(1): m.group(2).lower() for m in
            re.finditer(r"(\d+\.\d+\.\d+\.\d+)\s+([0-9a-f]{2}(?:-[0-9a-f]{2}){5})\s+dynamic", out, re.I)}


def identify(ip: str, port: int = 554) -> tuple[str, str]:
    """(realm, mac) that identify the camera at ip; either may be "" if unknown."""
    realm = rtsp_identity(ip, port)[1]
    return (realm if _looks_unique(realm) else ""), arp_table().get(ip, "")


def find_camera(realm: str, mac: str, port: int = 554, cancel: threading.Event | None = None) -> str | None:
    """The camera's current IP address, looked up by its MAC and/or RTSP realm. Used when the
    router has given a saved camera a new address. Takes a few seconds; call from a thread."""
    mac = norm_mac(mac)
    cancel = cancel or threading.Event()

    def is_it(ip: str) -> bool:
        if not tcp_open(ip, port, 1.0):
            return False
        return not realm or rtsp_identity(ip, port)[1] == realm

    def by_mac() -> str | None:
        if mac:
            for ip in sorted(ip for ip, m in arp_table().items() if m == mac):
                if is_it(ip):
                    return ip
        return None

    ip = by_mac()
    if ip or cancel.is_set():
        return ip
    ips = local_ipv4s()
    if not ips:
        return None
    candidates: set[str] = set()
    with cf.ThreadPoolExecutor(max_workers=2) as ex:
        for f in (ex.submit(ws_discovery, ips, 2.0), ex.submit(xmeye_discovery, ips, 2.0)):
            for d in f.result().values():
                if mac and norm_mac(d.mac) == mac and is_it(d.ip):
                    return d.ip
                candidates.add(d.ip)
    if cancel.is_set():
        return None
    hosts = [str(h) for n in local_subnets(ips) for h in n.hosts() if str(h) not in ips]
    candidates |= set(port_sweep(hosts, [port], cancel))
    ip = by_mac()   # the sweep has filled the ARP table
    if ip or not realm or cancel.is_set():
        return ip
    with cf.ThreadPoolExecutor(max_workers=16) as ex:
        found = {h: ex.submit(rtsp_identity, h, port) for h in candidates}
        hits = sorted(h for h, f in found.items() if f.result()[1] == realm)
    return hits[0] if hits else None


# ---------------------------------------------------------------- sweep ---
def port_sweep(hosts: list[str], ports: list[int], cancel: threading.Event,
               progress=None, timeout: float = 0.6) -> dict[str, set]:
    result: dict[str, set] = {}
    tasks = [(h, p) for h in hosts for p in ports]
    done = 0
    ex = cf.ThreadPoolExecutor(max_workers=192)
    try:
        futs = {ex.submit(tcp_open, h, p, timeout): (h, p) for h, p in tasks}
        for fut in cf.as_completed(futs):
            if cancel.is_set():
                break
            done += 1
            h, p = futs[fut]
            if fut.result():
                result.setdefault(h, set()).add(p)
            if progress and done % 25 == 0:
                progress(done, len(tasks))
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    return result


def _looks_unique(realm: str) -> bool:
    """A realm like "b5fe88836f70d6af" identifies one device; "RTSP Server" doesn't."""
    return len(realm) >= 8 and sum(ch.isdigit() for ch in realm) >= 3


def merge_duplicates(cams: list[FoundDevice], prefer_ips=()) -> list[FoundDevice]:
    """Fold devices that are the same camera on several IP addresses into one entry."""
    groups: dict[tuple, list[FoundDevice]] = {}
    out = []
    for d in cams:
        if _looks_unique(d.realm):
            groups.setdefault((d.realm, d.server), []).append(d)
        else:
            out.append(d)
    prefer = set(prefer_ips)

    def rank(d: FoundDevice):
        return (d.ip not in prefer, not (d.sources & {"onvif", "xmeye"}),
                tuple(int(x) for x in d.ip.split(".")))

    for members in groups.values():
        members.sort(key=rank)
        main = members[0]
        for other in members[1:]:
            main.aliases.append(other.ip)
            main.ports |= other.ports
            main.sources |= other.sources
            main.name = main.name or other.name
            main.model = main.model or other.model
        out.append(main)
    return out


def scan(cancel: threading.Event, on_status=None, on_progress=None, on_found=None,
         prefer_ips=()) -> list[FoundDevice]:
    """Run the full scan. Callbacks are called from worker threads."""
    ips = local_ipv4s()
    if not ips:
        if on_status:
            on_status(tr("No network connection found."))
        return []
    devices: dict[str, FoundDevice] = {}

    def merge(found: dict[str, FoundDevice]):
        for ip, d in found.items():
            cur = devices.setdefault(ip, FoundDevice(ip))
            cur.ports |= d.ports
            cur.sources |= d.sources
            cur.name = cur.name or d.name
            cur.model = cur.model or d.model
            cur.mac = cur.mac or d.mac

    if on_status:
        on_status(tr("Asking cameras to identify themselves…"))
    with cf.ThreadPoolExecutor(max_workers=2) as ex:
        f1 = ex.submit(ws_discovery, ips)
        f2 = ex.submit(xmeye_discovery, ips)
        merge(f2.result())   # XMEye first: its HostName is more useful than ONVIF's "NVT"
        merge(f1.result())
    if on_found:
        on_found([d for d in devices.values() if d.is_camera()])
    if cancel.is_set():
        return list(devices.values())

    subnets = local_subnets(ips)
    hosts = [str(h) for n in subnets for h in n.hosts() if str(h) not in ips]
    if on_status:
        on_status(tr("Checking {n} addresses on {nets}…", n=len(hosts),
                     nets=", ".join(str(n) for n in subnets)))
    open_ports = port_sweep(hosts, SWEEP_PORTS, cancel, on_progress)
    for ip, ports in open_ports.items():
        merge({ip: FoundDevice(ip, ports=set(ports), sources={"ports"})})

    cams = [d for d in devices.values() if d.is_camera()]
    if not cancel.is_set():
        if on_status:
            on_status(tr("Identifying cameras…"))
        with cf.ThreadPoolExecutor(max_workers=16) as ex:
            ids = {d.ip: ex.submit(rtsp_identity, d.ip, d.rtsp_port)
                   for d in cams if d.ports & {554, 8554}}
            for ip, f in ids.items():
                devices[ip].server, devices[ip].realm = f.result()
        cams = merge_duplicates(cams, prefer_ips)
    cams.sort(key=lambda d: tuple(int(x) for x in d.ip.split(".")))
    if on_found:
        on_found(cams)
    return cams
