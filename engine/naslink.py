"""Which of this machine's network links reaches the NAS, so a 47 GB film moves over the WIRED one.

TWO MACHINES, TWO DIALECTS (live-caught 2026-12-27). The engine runs on the Ally, which is
Linux, far more often than on a Mac, and every reader here was written against macOS's
`ifconfig`, `arp`, `networksetup` and `route`. On the Ally they read NOTHING: no interface, no
hardware address. Nothing was ever bound to the cable, "Ethernet only" would have failed every
transfer for want of a wired link, and literal_refuted, which keeps the NAS's password away
from somebody else's device, could never fire on the machine that does the logging in. Linux is
asked with `ip -j` (JSON, always installed) and /sys/class/net; everything after the readers is
one code path, because both give parse_ifconfig's shape. "The Mac" below means "this machine".

User-dictated 2026-10-07: "make sure the download/upload thing exactly replicates how visionary
handles downloading and uploading, the ethernet prioritization, everything visionary does". This is
Visionary's engine/nas_link.py (2026-09-30 onward), ported as Expurgate's own code — never imported
from Visionary, which may not be installed (CLAUDE.md: never depend on Visionary).

WHY IT EXISTS, as Visionary measured it: left to routing, transfers took Wi-Fi while a 2.5 GbE adapter
sat on the same subnet (~57 MB/s against ~156 MB/s on the cable). On this Mac today the route happens
to go through en12 only because "Living Room 5G LAN" is first in the service order; unplug it or
reorder the services and every transfer silently moves to the air.

So a transfer to the NAS is BOUND (the FTP connection's source address) to the link the "NAS network"
setting picks:
  ethernet       Ethernet first (the default): the first ACTIVE, NON-Wi-Fi interface on the NAS's
                 subnet, in the Mac's network service order; else Wi-Fi; else ordinary routing
  wifi           Wi-Fi first, then Ethernet, then ordinary routing
  ethernet_only  Ethernet or nothing: with no cable a film WAITS rather than cross the air

THE NAS'S LAN ADDRESS MUST BE PROVEN before anything is bound to it (Visionary's review 2026-09-30):
a bare 192.168.1.x matches half the networks in the world, and trying it first on someone else's
would send the FTP login to whatever answered there. Proof is a configured NAME that resolves FRESHLY
over mDNS, or a configured TAILSCALE address whose peer answers `tailscale ping` directly from a LAN
address. Without proof the configured host order stands exactly as before.

PURE (unit-tested): parse_ifconfig, parse_hardware_ports, parse_service_order, pick_wired, pick_wifi,
choose, link_speed, valid_priority, parse_pong, attachment, net_signature, link_key; and Linux's
parse_ip_addr, linux_ports, linux_ifaces, parse_neigh, parse_route_dev, speed_label. The rest runs
`ifconfig` / `networksetup` / `route` / `ip` / `tailscale` locally, by absolute path (the engine
is started with a bare PATH) — never anything on the NAS.
"""

import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time

CACHE_SECS = 30
RESOLVE_DEADLINE = 1.0          # an mDNS name that has not answered by now is treated as absent
NEGATIVE_SECS = 300             # ...and not asked again for this long (away from home it never can)
KNOWN_SECS = 600                # a recent answer stands in for one that is slow or failing
PRIORITIES = ("ethernet", "wifi", "ethernet_only")
DEFAULT_PRIORITY = "ethernet"
# Never a path to the NAS even when they carry an address on its subnet: tunnels, the Thunderbolt
# bridge, Apple's peer-to-peer Wi-Fi links, loopback.
_NOT_A_LINK = ("lo", "utun", "bridge", "awdl", "llw", "anpi", "gif", "stf", "ap", "ipsec")
# Wired-looking but not the Ethernet: a tethered phone, Bluetooth PAN (Visionary's test caught
# "Ethernet only" pinning to "iPhone USB").
_NOT_ETHERNET = ("iphone", "ipad", "bluetooth", "modem", "tether")

IFCONFIG = "/sbin/ifconfig"
ARP = "/usr/sbin/arp"
STATE_FILE = os.path.expanduser("~/.expurgate/naslink.json")
NETWORKSETUP = "/usr/sbin/networksetup"
ROUTE = "/sbin/route"
TAILSCALE_CLIS = ("/Applications/Tailscale.app/Contents/MacOS/Tailscale",
                  "/opt/homebrew/bin/tailscale", "/usr/local/bin/tailscale",
                  "/usr/bin/tailscale", "/usr/sbin/tailscale")
# Linux (MEASURED on the Ally, Bazzite, iproute2 7.0): `ip` answers in JSON and sysfs says what
# kind of port a device is. net-tools' ifconfig happens to be there too and is not used: it is
# deprecated, and a third dialect of text to scrape.
IP_CLIS = ("/usr/sbin/ip", "/sbin/ip", "/usr/bin/ip", "/bin/ip")
SYS_NET = "/sys/class/net"
# The kernel drivers of a phone sharing its connection over USB: a cable to plug in, and the air
# beyond it. Named as "tether" so _NOT_ETHERNET turns it down like macOS's "iPhone USB".
_TETHER_DRIVERS = ("ipheth", "rndis_host")
_TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")
_PONG = re.compile(r"pong from .*?\((?P<ts>[0-9.]+)\) via (?P<ip>\d{1,3}(?:\.\d{1,3}){3}):\d+")
_PONG_ANY = re.compile(r"pong from .*?\((?P<ts>[0-9.]+)\) via ")

_lock = threading.Lock()
_cache = {}                     # (host, priority) -> (monotonic time, link)
_last = {"link": None}          # the link the most recent transfer used, for the state poll
_last_wired = {}                # host -> the wired port that last reached it
_negative = {}                  # host -> wall time until which a FAILED lookup is not repeated
_known = {}                     # host -> (wall time, ip, network signature) of the last ANSWER
_fresh = {}                     # host -> did the last nas_ipv4 get a fresh answer
_ts_seen = {}                   # tailscale ip -> (sampled, attachment, LAN ip or None, last proven)
_ts_refreshing = set()
_ifc_cache = {"at": 0.0, "ifaces": None}


# ---- parsing (PURE) ----------------------------------------------------------------------------

def parse_ifconfig(text):
    """PURE. {iface: {"inet", "mask" (prefix length), "active", "media"}} — IPv4 interfaces only."""
    out, cur = {}, None
    for line in (text or "").splitlines():
        m = re.match(r"^([a-zA-Z0-9]+):\s", line)
        if m:
            cur = m.group(1)
            out[cur] = {"inet": None, "mask": None, "active": None, "media": ""}
            continue
        if cur is None:
            continue
        s = line.strip()
        m = re.match(r"inet (\d+\.\d+\.\d+\.\d+) netmask (0x[0-9a-fA-F]+)", s)
        if m and out[cur]["inet"] is None:
            out[cur]["inet"] = m.group(1)
            out[cur]["mask"] = bin(int(m.group(2), 16)).count("1")
        elif s.startswith("status:"):
            out[cur]["active"] = s.split(":", 1)[1].strip() == "active"
        elif s.startswith("media:"):
            out[cur]["media"] = s.split(":", 1)[1].strip()
    return dict((k, v) for k, v in out.items() if v["inet"])


def parse_ip_addr(text):
    """PURE. parse_ifconfig's shape from Linux's `ip -j addr show`, plus the kernel's
    `link_type`. `active` is UP with a carrier (LOWER_UP): an address outlives a pulled cable."""
    try:
        rows = json.loads(text or "")
    except (TypeError, ValueError):
        return {}
    out = {}
    for r in rows if isinstance(rows, list) else ():
        if not isinstance(r, dict) or not r.get("ifname"):
            continue
        v4 = next((a for a in r.get("addr_info") or () if isinstance(a, dict)
                   and a.get("family") == "inet" and a.get("local")), None)
        if not v4:
            continue
        try:
            mask = int(v4.get("prefixlen"))
        except (TypeError, ValueError):
            continue
        flags = r.get("flags") or ()
        out[str(r["ifname"])] = {"inet": str(v4["local"]), "mask": mask,
                                 "active": "UP" in flags and "LOWER_UP" in flags, "media": "",
                                 "link_type": r.get("link_type")}
    return out


def read_sys_net(root=SYS_NET):
    """{device: {"physical", "wireless", "driver", "mbps"}} from sysfs; {} when it cannot be
    read. `physical` = the device has hardware behind it (a `device` link): a tunnel, a bridge
    and loopback have none. Reads only; `root` is injectable for the tests."""
    try:
        devs = sorted(os.listdir(root))
    except OSError:
        return {}
    out = {}
    for dev in devs:
        d = os.path.join(root, dev)
        if not os.path.isdir(d):
            continue
        driver = os.path.join(d, "device", "driver")
        mbps = None
        try:
            with open(os.path.join(d, "speed")) as f:
                v = int(f.read().strip())
            mbps = v if v > 0 else None        # -1 is "not known"; a Wi-Fi card refuses the read
        except (OSError, ValueError):
            pass
        out[dev] = {"physical": os.path.exists(os.path.join(d, "device")),
                    "wireless": os.path.isdir(os.path.join(d, "wireless")),
                    "driver": os.path.basename(os.path.realpath(driver))
                    if os.path.exists(driver) else "",
                    "mbps": mbps}
    return out


def linux_ports(sysnet):
    """PURE. parse_hardware_ports' shape from read_sys_net: REAL ports only, named so is_wifi
    and is_ethernet_like read them as they read macOS's names."""
    out = {}
    for dev, s in (sysnet or {}).items():
        if not isinstance(s, dict) or not s.get("physical"):
            continue
        out[dev] = ("Wi-Fi" if s.get("wireless")
                    else "USB tether" if s.get("driver") in _TETHER_DRIVERS else "Ethernet")
    return out


def linux_ifaces(ifaces, sysnet):
    """PURE. parse_ip_addr's interfaces with `virtual` and `mbps` from read_sys_net.

    Linux names say nothing (a bridge is `br-0a1b2c`, a container's end `veth...`), so
    _NOT_A_LINK's prefixes cannot be the test there. Virtual is: not Ethernet-framed at all
    (loopback, a tunnel), or no hardware behind it. With sysfs unreadable only the first can be
    known and nothing else is marked: unknown is not a no. A bridged cable is virtual too, so
    it is never bound and "Ethernet only" will not use it: it cannot be shown to be a cable."""
    out = {}
    for dev, info in (ifaces or {}).items():
        info = dict(info)
        s = (sysnet or {}).get(dev) or {}
        info["virtual"] = (info.get("link_type") not in (None, "ether")
                           or bool(sysnet and not s.get("physical")))
        info["mbps"] = s.get("mbps")
        out[dev] = info
    return out


def parse_hardware_ports(text):
    """PURE. {device: hardware port name} from `networksetup -listallhardwareports`."""
    out, port = {}, None
    for line in (text or "").splitlines():
        if line.startswith("Hardware Port:"):
            port = line.split(":", 1)[1].strip()
        elif line.startswith("Device:") and port is not None:
            dev = line.split(":", 1)[1].strip()
            if dev:
                out[dev] = port
            port = None
    return out


def parse_service_order(text):
    """PURE. [(service name, device)] in the Mac's network service order. Disabled ones `(*)` skip."""
    out, name = [], None
    for line in (text or "").splitlines():
        m = re.match(r"^\((\d+|\*)\)\s+(.*)$", line.strip())
        if m:
            name = None if m.group(1) == "*" else m.group(2).strip()
            continue
        m = re.search(r"Device:\s*([^)\s]+)\)", line)
        if m and name:
            out.append((name, m.group(1)))
            name = None
    return out


def is_wifi(device, ports):
    port = (ports.get(device) or "").lower()
    return "wi-fi" in port or "airport" in port


def is_ethernet_like(device, ports, info=None):
    """A wired LAN port: not a tunnel or bridge, not Wi-Fi, not a phone or Bluetooth link.
    `info` is the interface's own entry, where Linux marks a tunnel or bridge (linux_ifaces)."""
    port = (ports.get(device) or "").lower()
    return (not device.startswith(_NOT_A_LINK) and not (info or {}).get("virtual")
            and not is_wifi(device, ports) and not any(w in port for w in _NOT_ETHERNET))


def _on_subnet(ip, info):
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network(
            "%s/%s" % (info["inet"], info["mask"]), strict=False)
    except (ValueError, TypeError, KeyError):
        return False


def order_rank(order, dev):
    for i, (_n, d) in enumerate(order or ()):
        if d == dev:
            return i
    return 999


def pick_wired(nas_ip, ifaces, ports, order):
    """PURE. The wired interface to bind to, or None: up, an IPv4 address on the NAS's subnet, not
    Wi-Fi or a tunnel. Ties go to the Mac's service order, then the device name."""
    try:
        ipaddress.ip_address(nas_ip)
    except (ValueError, TypeError):
        return None
    cands = [(order_rank(order, dev), dev) for dev, info in ifaces.items()
             if is_ethernet_like(dev, ports, info) and info.get("active") is not False
             and _on_subnet(nas_ip, info)]
    return min(cands)[1] if cands else None


def pick_wifi(nas_ip, ifaces, ports):
    """PURE. The active Wi-Fi interface with an address on the NAS's subnet, or None."""
    try:
        ipaddress.ip_address(nas_ip)
    except (ValueError, TypeError):
        return None
    for dev, info in sorted(ifaces.items()):
        if is_wifi(dev, ports) and info.get("active") is not False and _on_subnet(nas_ip, info):
            return dev
    return None


def valid_priority(v):
    return v if v in PRIORITIES else DEFAULT_PRIORITY


def choose(nas_ip, ifaces, ports, order, priority):
    """PURE. (interface to bind or None, unavailable). `unavailable` only for ethernet_only with no
    wired link to a KNOWN NAS address — the caller must not fall back. An unknown address is not proof
    the cable is missing (the NAS may be rebooting), so it is never "unavailable"; Ethernet only still
    pins to an active wired port then, because its promise is "never over the air"."""
    priority = valid_priority(priority)
    if not nas_ip:
        if priority == "ethernet_only":
            wired = sorted((order_rank(order, d), d) for d, i in ifaces.items()
                           if is_ethernet_like(d, ports, i) and i.get("active") is not False)
            return (wired[0][1], False) if wired else (None, True)
        return None, False
    wired = pick_wired(nas_ip, ifaces, ports, order)
    wifi = pick_wifi(nas_ip, ifaces, ports)
    seq = {"ethernet": [wired, wifi], "wifi": [wifi, wired], "ethernet_only": [wired]}[priority]
    for dev in seq:
        if dev:
            return dev, False
    return None, priority == "ethernet_only"


def speed_label(mbps):
    """PURE. 2500 -> "2.5 GbE", 100 -> "100 Mb/s"; "" when unknown (None, the kernel's -1)."""
    try:
        mbps = int(mbps)
    except (TypeError, ValueError):
        return ""
    if mbps <= 0:
        return ""
    if mbps >= 1000:
        return "%g GbE" % (mbps / 1000.0)
    return "%d Mb/s" % mbps


def link_speed(media):
    """PURE. "autoselect (2500Base-T <full-duplex>)" -> "2.5 GbE"; "" when unknown."""
    m = re.search(r"(\d+)(G)?[Bb]ase", media or "")
    if not m:
        return ""
    return speed_label(int(m.group(1)) * (1000 if m.group(2) else 1))


def parse_route_dev(text):
    """PURE. The interface a route leaves by: macOS `route -n get` ("interface: en12") or
    Linux `ip -j route get` ([{"dev": ...}]). None when neither says."""
    text = text or ""
    m = re.search(r"interface:\s*(\S+)", text)
    if m:
        return m.group(1)
    try:
        rows = json.loads(text)
    except (TypeError, ValueError):
        return None
    for r in rows if isinstance(rows, list) else ():
        if isinstance(r, dict) and r.get("dev"):
            return str(r["dev"])
    return None


# ---- the questions, in each machine's dialect (PURE) -------------------------------------------
# On Linux with no `ip` to be found there is nothing to ask: None, and the reader gets "".

def build_ifaces_command(linux, ip_cli=None):
    if not linux:
        return [IFCONFIG]
    return [ip_cli, "-j", "addr", "show"] if ip_cli else None


def build_neigh_command(linux, ip, ip_cli=None):
    if not linux:
        return [ARP, "-n", ip]
    return [ip_cli, "-j", "neigh", "show", ip] if ip_cli else None


def build_route_command(linux, ip, ip_cli=None):
    if not linux:
        return [ROUTE, "-n", "get", ip]
    return [ip_cli, "-j", "route", "get", ip] if ip_cli else None


def net_signature(ifaces):
    """PURE. The Mac's active local addresses — a saved NAS address is only good on its network."""
    return tuple(sorted(i["inet"] for i in ifaces.values()
                        if i.get("inet") and i.get("active") is not False))


def attachment(ip, ifaces):
    """PURE. The active interfaces whose subnet holds `ip`, as (device, address, prefix)."""
    try:
        ipaddress.ip_address(ip)
    except (ValueError, TypeError):
        return ()
    return tuple(sorted((dev, i["inet"], i["mask"]) for dev, i in ifaces.items()
                        if i.get("active") is not False and i.get("inet") and _on_subnet(ip, i)))


def parse_pong(text, ts_ip):
    """PURE. The private IPv4 a `tailscale ping` reply from `ts_ip` came back over DIRECTLY, or None —
    relayed through DERP, a public address, another peer's reply, or nothing at all."""
    for m in _PONG.finditer(text or ""):
        if m.group("ts") != ts_ip:
            continue
        try:
            ip = ipaddress.ip_address(m.group("ip"))
        except ValueError:
            continue
        if (ip.version == 4 and ip.is_private and ip not in _TAILSCALE_NET
                and not ip.is_loopback and not ip.is_link_local and not ip.is_unspecified):
            return str(ip)
    return None


def link_key(ln):
    """PURE. What a running transfer leg is tied to: the interface it is bound to and whether any may
    be used. The setting's name is left out — Ethernet first -> Ethernet only on the same cable is the
    same route, and a relink there would only cost a restart (Visionary's review 2026-09-30)."""
    ln = ln or {}
    return (ln.get("iface") if ln.get("bound") else None, bool(ln.get("unavailable")))


def is_literal(host):
    try:
        ipaddress.ip_address(host)
        return True
    except (ValueError, TypeError):
        return False


def is_tailscale(host):
    try:
        return ipaddress.ip_address(host) in _TAILSCALE_NET
    except (ValueError, TypeError):
        return False


# ---- the live system ---------------------------------------------------------------------------

def _under_test():
    return "unittest" in sys.modules


def _run(cmd):
    if _under_test():                  # a test sees no links unless it feeds the text itself
        return ""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _linux():
    return sys.platform.startswith("linux")


def _ip_cli():
    return next((c for c in IP_CLIS if os.path.exists(c)), None)


def _ask(cmd):
    return _run(cmd) if cmd else ""


def _read_ifaces():
    """This machine's IPv4 interfaces, in parse_ifconfig's shape, from the tools it has."""
    if _under_test():
        return {}
    if _linux():
        return linux_ifaces(parse_ip_addr(_ask(build_ifaces_command(True, _ip_cli()))),
                            read_sys_net())
    return parse_ifconfig(_ask(build_ifaces_command(False)))


def _read_ports_order():
    """({device: port name}, [(service name, device)]). Linux has no service order: ties between
    two cables on the NAS's subnet go to the device name."""
    if _under_test():
        return {}, []
    if _linux():
        return linux_ports(read_sys_net()), []
    return (parse_hardware_ports(_run([NETWORKSETUP, "-listallhardwareports"])),
            parse_service_order(_run([NETWORKSETUP, "-listnetworkserviceorder"])))


def priority_setting():
    """The NAS network setting, read at use time so a change applies within CACHE_SECS."""
    try:
        import settings
        return valid_priority(settings.get_settings().get("nas_network"))
    except Exception:  # noqa: BLE001
        return DEFAULT_PRIORITY


def _ifaces_now():
    """parse_ifconfig, re-read at most every few seconds (a leg asks every 2 s)."""
    now = time.time()
    with _lock:
        if _ifc_cache["ifaces"] is not None and 0 <= now - _ifc_cache["at"] < 5:
            return _ifc_cache["ifaces"]
    ifaces = _read_ifaces()
    with _lock:
        _ifc_cache.update(at=now, ifaces=ifaces)
    return ifaces


def local_address_active(addr):
    """`addr` is still an address of an ACTIVE interface on this Mac — what a pulled cable changes."""
    return any(i.get("inet") == addr and i.get("active") is not False
               for i in _ifaces_now().values())


def parse_own(ifaces):
    """PURE. (lan, tailscale) IPv4 of THIS Mac from parse_ifconfig output — the addresses the engine
    publishes so a remote app knows which URL can reach it (2026-12-26: with none of this, a phone on
    another network could only be pointed at by hand, and had no way to learn the token either).
    lan: the first ACTIVE private IPv4 on a link outside _NOT_A_LINK — tunnels and bridges carry
    addresses too easily, and the one that works from another network is a physical link. tailscale:
    an address in the CGNAT range on ANY interface — Tailscale's interface is usually a utun, which
    is exactly why the lan scan skips that family."""
    lan = None
    for dev, info in sorted((ifaces or {}).items()):
        if (not isinstance(info, dict) or dev.startswith(_NOT_A_LINK) or info.get("virtual")
                or info.get("active") is not True or not info.get("inet")):
            continue
        try:
            if ipaddress.ip_address(info["inet"]).is_private:
                lan = info["inet"]
                break
        except ValueError:
            continue
    ts = None
    for dev, info in sorted((ifaces or {}).items()):
        if not isinstance(info, dict):
            continue
        try:
            if info.get("inet") and ipaddress.ip_address(info["inet"]) in _TAILSCALE_NET:
                ts = info["inet"]
                break
        except ValueError:
            continue
    return lan, ts


def own_addresses():
    """parse_own over a live snapshot."""
    return parse_own(_ifaces_now())


def nas_ipv4(host, sig=None):
    """The NAS's IPv4 for a name or address. A name is resolved through the system (mDNS for .local)
    and waited on for RESOLVE_DEADLINE; an ANSWER is kept KNOWN_SECS with the network it came from, a
    FAILURE is not retried for NEGATIVE_SECS. Wall-clock times: a monotonic clock stops while the lid
    is closed, which let a home address survive into a cafe (Visionary's review 2026-09-30)."""
    if is_literal(host):
        with _lock:
            _fresh[host] = True
        return host
    if _under_test():
        return None
    now = time.time()

    def kept():
        with _lock:
            k = _known.get(host)
        if k and now - k[0] < KNOWN_SECS and (sig is None or k[2] == sig):
            return k[1]
        return None

    with _lock:
        failed_recently = _negative.get(host, 0) > now
        _fresh[host] = False
    if failed_recently:
        return kept()
    box = []

    def look():
        try:
            infos = socket.getaddrinfo(host, 21, socket.AF_INET, socket.SOCK_STREAM)
            ip = infos[0][4][0] if infos else None
        except OSError:
            ip = None
        with _lock:
            if ip:
                _known[host] = (time.time(), ip, sig)
                _negative.pop(host, None)
            else:
                _negative[host] = time.time() + NEGATIVE_SECS
        box.append(ip)
    t = threading.Thread(target=look, daemon=True, name="nas-resolve")
    t.start()
    t.join(RESOLVE_DEADLINE)
    if box and box[0]:
        with _lock:
            _fresh[host] = True
        return box[0]
    return kept()


def last_was_fresh(host):
    with _lock:
        return bool(_fresh.get(host))


def forget():
    """Drop every cached choice — a transfer on the chosen link just failed, so look again. A
    Tailscale proof is only marked for re-checking: a running leg must not lose its link to a sample
    not yet back."""
    with _lock:
        _cache.clear()
        _mac_cache.clear()
        for k, v in list(_ts_seen.items()):
            _ts_seen[k] = (0.0,) + tuple(v[1:])
        _ifc_cache.update(at=0.0, ifaces=None)


def detect(host, priority=None):
    """{"iface", "bound", "wired", "kind", "name", "speed", "ip", "src", "priority", "unavailable",
    "fresh", "unresolved"} for reaching `host` under `priority` (default: the setting). `bound` = the
    transfers are pinned to `iface`; otherwise routing picks and `iface` is only what it picked."""
    priority = valid_priority(priority or priority_setting())
    key = (host, priority)
    with _lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_SECS:
            return hit[1]
    ifaces = _read_ifaces()
    ip = nas_ipv4(host, net_signature(ifaces))
    fresh = last_was_fresh(host)
    ports, order = _read_ports_order()
    names = dict((dev, n) for n, dev in order)
    dev, unavailable = choose(ip, ifaces, ports, order, priority)
    if ip is None and priority == "ethernet_only":
        with _lock:
            last = _last_wired.get(host)
        if last and last in ifaces and (ifaces.get(last) or {}).get("active") is not False:
            dev, unavailable = last, False
    bound = dev is not None
    if not dev and ip and not unavailable:
        dev = parse_route_dev(_ask(build_route_command(_linux(), ip, _ip_cli())))
    wifi = bool(dev) and is_wifi(dev, ports)
    wired = bound and not wifi
    kind = ("Wi-Fi" if wifi else "Ethernet" if wired
            else (ports.get(dev) or dev or ("none" if unavailable else "unknown")))
    link = {"iface": dev, "bound": bound, "wired": wired, "kind": kind, "ip": ip,
            "unresolved": ip is None, "fresh": fresh,
            "src": (ifaces.get(dev) or {}).get("inet") if bound else None,
            "priority": priority, "unavailable": unavailable,
            "name": names.get(dev) or ports.get(dev) or dev,
            "speed": (link_speed((ifaces.get(dev) or {}).get("media", ""))
                      or speed_label((ifaces.get(dev) or {}).get("mbps"))) if dev else ""}
    with _lock:
        _cache[key] = (time.monotonic(), link)
        if ip and wired:
            _last_wired[host] = dev
    return link


def _proof_key(ip, ifaces):
    return attachment(ip, ifaces) if ip else net_signature(ifaces)


def _ts_sample(cli, ts_ip, ifaces):
    """Ping once (up to five pongs) and record the result. A proof survives samples that got NO
    answer (a restarting tailscaled, a lost packet) for KNOWN_SECS on the same attachment, and is
    dropped at once on CONTRARY evidence: the NAS answered, but not directly from a LAN address."""
    out = _run([cli, "ping", "--c", "5", "--timeout", "2s", ts_ip])
    ip = parse_pong(out, ts_ip)
    answered = any(m.group("ts") == ts_ip for m in _PONG_ANY.finditer(out or ""))
    now = time.time()
    with _lock:
        prev = _ts_seen.get(ts_ip)
        if ip:
            _ts_seen[ts_ip] = (now, _proof_key(ip, ifaces), ip, now)
        elif (not answered and prev and prev[2] and prev[3] is not None
              and prev[1] == _proof_key(prev[2], ifaces) and 0 <= now - prev[3] < KNOWN_SECS):
            _ts_seen[ts_ip] = (now, prev[1], prev[2], prev[3])
        else:
            _ts_seen[ts_ip] = (now, _proof_key(None, ifaces), None, None)
        return _ts_seen[ts_ip][2]


def tailscale_lan_ip(ts_ip, wait=True):
    """The NAS's LAN address as Tailscale proves it, or None. "pong from nas (100.x) via
    192.168.1.195:41691" is the NAS itself answering from that address on a network this Mac reaches
    directly — as strong as a fresh mDNS answer, and it still works when the NAS's mDNS responder has
    died (Visionary, live 2026-10-06: every transfer of a day over Tailscale at ~7 MB/s). Re-sampled
    every CACHE_SECS OFF the caller's thread; the one blocking sample is a cold one, and only when
    `wait` (a connect choosing its route — a running leg passes wait=False)."""
    if not is_tailscale(ts_ip):
        return None
    cli = next((c for c in TAILSCALE_CLIS if os.path.exists(c)), None)
    if not cli or _under_test():
        return None
    ifaces = _ifaces_now()
    now = time.time()
    with _lock:
        hit = _ts_seen.get(ts_ip)
    usable = (hit is not None and hit[1] == _proof_key(hit[2], ifaces)
              and (hit[2] is None or (hit[3] is not None and 0 <= now - hit[3] < KNOWN_SECS)))
    if usable and 0 <= now - hit[0] < CACHE_SECS:
        return hit[2]
    if not usable and wait:
        return _ts_sample(cli, ts_ip, ifaces)
    with _lock:
        start = ts_ip not in _ts_refreshing
        if start:
            _ts_refreshing.add(ts_ip)
    if start:
        def refresh():
            try:
                _ts_sample(cli, ts_ip, _ifaces_now())
            finally:
                with _lock:
                    _ts_refreshing.discard(ts_ip)
        threading.Thread(target=refresh, daemon=True, name="nas-tailscale-proof").start()
    return hit[2] if usable else None


# ---- the third proof: the NAS's own hardware address ---------------------------------------------
#
# ADDED 2026-10-07, beyond Visionary, because both of its proofs failed on this Mac the day the port
# went in: the NAS's mDNS responder was silent (`adamsnas.local` did not resolve — the avahi death
# Visionary logged on 10-06), and Tailscale reached the NAS through the house's PUBLIC address rather
# than directly, so `tailscale ping` proved nothing. A faithful port would therefore never bind to the
# cable at all. But the configured LAN literal answers, and ARP knows the hardware address behind it.
#
# The rule: a configured private literal is proven when the device answering at it has the SAME
# hardware address that answered there when a login with the NAS's credentials last SUCCEEDED
# (learn(), called by transfer after every login). A cafe's 192.168.1.195 is a different box with a
# different address, so the binding never follows the literal onto someone else's network — which is
# the whole of Visionary's objection to literals. Learning costs nothing new: the plain host order
# already logs in to the literal; this only remembers who answered.

def parse_arp(text, ip, iface=None):
    """PURE. The hardware addresses `arp -n <ip>` reports for `ip`, normalised (zero-padded, lower) —
    only those seen on `iface` when one is given: a proof on one link must not authorise a binding
    to another (review 2026-10-07)."""
    out = set()
    for line in (text or "").splitlines():
        if "(%s)" % ip not in line:
            continue
        if iface is not None:
            m = re.search(r" on (\S+)", line)
            if not m or m.group(1) != iface:
                continue
        m = re.search(r" at ((?:[0-9a-fA-F]{1,2}:){5}[0-9a-fA-F]{1,2})\b", line)
        if m:
            out.add(":".join("%02x" % int(b, 16) for b in m.group(1).split(":")))
    return out


def parse_neigh(text, ip, iface=None):
    """PURE. parse_arp's answer from Linux's `ip -j neigh show <ip>`. An entry the kernel marks
    FAILED or INCOMPLETE is nobody answering, whatever address it still carries. A STALE one is
    the last device that did answer, checked again by the kernel the moment it is used, and
    counts: entries are dropped when a link goes down, so none follows the machine to another
    network."""
    try:
        rows = json.loads(text or "")
    except (TypeError, ValueError):
        return set()
    out = set()
    for r in rows if isinstance(rows, list) else ():
        if not isinstance(r, dict) or r.get("dst") != ip:
            continue
        if iface is not None and r.get("dev") != iface:
            continue
        states = r.get("state") or ()
        if "FAILED" in states or "INCOMPLETE" in states:
            continue
        mac = str(r.get("lladdr") or "")
        if re.match(r"^(?:[0-9a-fA-F]{1,2}:){5}[0-9a-fA-F]{1,2}$", mac):
            out.add(":".join("%02x" % int(b, 16) for b in mac.split(":")))
    return out


def _neigh_macs(ip, iface=None):
    if _linux():
        return parse_neigh(_ask(build_neigh_command(True, ip, _ip_cli())), ip, iface)
    return parse_arp(_ask(build_neigh_command(False, ip)), ip, iface)


def _private_literal(host):
    try:
        ip = ipaddress.ip_address(host)
    except (ValueError, TypeError):
        return False
    return ip.version == 4 and ip.is_private and ip not in _TAILSCALE_NET and not ip.is_loopback


def _known_macs():
    try:
        import json
        with open(STATE_FILE) as f:
            d = json.load(f)
        return d.get("macs") or {} if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _arp_macs(ip, populate=True, iface=None):
    macs = _neigh_macs(ip, iface)
    if not macs and populate and not _under_test():
        try:                           # no entry yet: one SYN fills it, no login, no credentials
            socket.create_connection((ip, 21), timeout=1.0).close()
        except OSError:
            pass
        macs = _neigh_macs(ip, iface)
    return macs


def learn(host):
    """After a SUCCESSFUL login to a configured private literal: remember the hardware address that
    answered there. One distinct address only — two would mean the answer cannot be trusted."""
    if _under_test() or not _private_literal(host):
        return
    macs = _arp_macs(host, populate=False)
    if len(macs) != 1:
        return
    mac = next(iter(macs))
    known = _known_macs()
    if known.get(host) == mac:
        return
    known[host] = mac
    try:
        import json
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        tmp = STATE_FILE + ".part"
        with open(tmp, "w") as f:
            json.dump({"macs": known, "learned": time.time()}, f, indent=1, sort_keys=True)
        os.replace(tmp, STATE_FILE)
    except OSError:
        return
    with _lock:
        _mac_cache.clear()             # a False cached a moment ago must not outlive the new record


_mac_cache = {}                 # (host, attachment, iface) -> (monotonic time, proven)


def literal_proven(host, iface=None, wait=True):
    """A configured private literal answers with the hardware address recorded at its last good
    login, on a network this Mac is attached to — through `iface` when given. Cached CACHE_SECS per
    attachment and interface. `wait=False` (a running leg's 2 s check) never sends the SYN that fills
    an empty ARP entry, and an answer reached without it is not cached as a refusal."""
    if not _private_literal(host):
        return False
    ifaces = _ifaces_now()
    att = attachment(host, ifaces)
    if not att:
        return False
    key = (host, att, iface)
    with _lock:
        hit = _mac_cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECS:
        return hit[1]
    known = _known_macs().get(host)
    macs = _arp_macs(host, populate=wait, iface=iface) if known else set()
    proven = bool(known) and macs == {known}
    if proven or wait or macs:
        with _lock:
            _mac_cache[key] = (time.monotonic(), proven)
    return proven


def refuted(known, answering):
    """PURE. Something that is NOT the NAS answers at its address: a hardware address was recorded
    there at a good login (`known`) and the ones answering now (`answering`) do not include it.
    No record, or nobody answering, refutes nothing."""
    return bool(known) and bool(answering) and known not in answering


def literal_refuted(host, wait=True):
    """A configured private literal sits on a network this machine is attached to, and the device
    answering there is not the NAS (refuted). NOTHING MAY LOG IN THERE.

    Live-caught 2026-12-27: the laptop was on somebody else's network, which also numbered itself
    192.168.1.x and had another device at the NAS's home address (file sharing open, no FTP).
    `_route_order` kept "the configured order exactly", so the engine went there first: a
    download sat on a connect that could not finish, and had that device listened on port 21 it
    would have been handed the NAS's user name and password in clear text. Home networks are
    numbered alike everywhere, so the address alone says nothing about whose device it is.

    Off the address's own network (a routed path, a subnet router) there is no hardware address
    to read and nothing is refuted here. Cached like literal_proven."""
    if not _private_literal(host):
        return False
    known = _known_macs().get(host)
    if not known:
        return False
    att = attachment(host, _ifaces_now())
    if not att:
        return False
    key = (host, att, "refuted")
    with _lock:
        hit = _mac_cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECS:
        return hit[1]
    macs = _arp_macs(host, populate=wait)
    out = refuted(known, macs)
    if out or wait or macs:
        with _lock:
            _mac_cache[key] = (time.monotonic(), out)
    return out


def lan_link(hosts, wait=True):
    """The detect() link for the NAS's LAN address, when the chosen link reaches it DIRECTLY and the
    address is PROVEN to be the NAS's (a fresh mDNS answer for a configured name, a Tailscale ping,
    or the hardware address recorded at a good login — literal_proven), else None. A configured
    literal is never its OWN proof."""
    for h in hosts or ():
        if is_literal(h):
            continue
        ln = detect(h)
        if ln.get("bound") and ln.get("src") and ln.get("ip") and ln.get("fresh"):
            return ln
    for h in hosts or ():
        ip = tailscale_lan_ip(h, wait)
        if not ip:
            continue
        ln = detect(ip)
        if ln.get("bound") and ln.get("src") and ln.get("ip"):
            return ln
    for h in hosts or ():
        if not _private_literal(h):
            continue
        ln = detect(h)                  # the interface it would bind, THEN the proof on that one
        if ln.get("bound") and ln.get("src") and ln.get("ip") and \
                literal_proven(h, iface=ln.get("iface"), wait=wait):
            return dict(ln, proof="hardware address")
    return None


def lan_route(hosts, wait=True):
    """(NAS LAN address, local address to bind) for lan_link(hosts), or None."""
    ln = lan_link(hosts, wait)
    return (ln["ip"], ln["src"]) if ln else None


def current(hosts):
    """The link transfers will take right now: the proven LAN link when there is one, else what the
    first configured name detects to. Local commands only, cached; never pings on the caller."""
    ln = lan_link(hosts, wait=False)
    if ln:
        return dict(ln)
    name = next((h for h in hosts or () if not is_literal(h)), None)
    return dict(detect(name)) if name else {"iface": None, "bound": False, "kind": "unknown"}


def remember(link):
    """Record the link a transfer is using, stamped, for last()."""
    with _lock:
        _last["link"] = dict(link or {}, at=time.time()) if link else None
    return link


def last():
    """The most recent transfer's link, WITHOUT detecting — safe for the 1.5 s state poll."""
    with _lock:
        return _last["link"]


def describe(link):
    """PURE. "Ethernet · Living Room 5G LAN · 2.5 GbE" — what the running step says it moves over."""
    if not link:
        return ""
    bits = [link.get("kind") or "unknown"]
    if link.get("name") and link.get("name") != link.get("kind"):
        bits.append(str(link["name"]))
    if link.get("speed"):
        bits.append(link["speed"])
    if link.get("via") == "tailscale":
        bits.append("over Tailscale")
    return " · ".join(bits)
