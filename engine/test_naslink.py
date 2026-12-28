"""The NAS link chooser's pure parts (naslink.py, ported from Visionary's nas_link.py 2026-10-07)."""

import json
import os
import shutil
import tempfile
import unittest

import naslink

IFCONFIG = """lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
\tinet 127.0.0.1 netmask 0xff000000
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet 192.168.1.31 netmask 0xffffff00 broadcast 192.168.1.255
\tmedia: autoselect
\tstatus: active
en12: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet 192.168.1.20 netmask 0xffffff00 broadcast 192.168.1.255
\tmedia: autoselect (2500Base-T <full-duplex>)
\tstatus: active
en7: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet 172.20.10.2 netmask 0xfffffff0 broadcast 172.20.10.15
\tstatus: active
utun3: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1280
\tinet 100.101.1.5 --> 100.101.1.5 netmask 0xffffffff
"""
PORTS = """Hardware Port: Wi-Fi
Device: en0
Ethernet Address: aa

Hardware Port: USB 10/100/1G/2.5G LAN
Device: en12
Ethernet Address: bb

Hardware Port: iPhone USB
Device: en7
Ethernet Address: cc
"""
ORDER = """An asterisk (*) denotes that a network service is disabled.
(1) Living Room 5G LAN
(Hardware Port: USB 10/100/1G/2.5G LAN, Device: en12)

(2) Wi-Fi
(Hardware Port: Wi-Fi, Device: en0)

(*) Old Thing
(Hardware Port: Thunderbolt Bridge, Device: bridge0)
"""


class ParseTests(unittest.TestCase):
    def test_ifconfig_keeps_ipv4_interfaces_with_prefix_status_and_media(self):
        i = naslink.parse_ifconfig(IFCONFIG)
        self.assertEqual(i["en12"]["inet"], "192.168.1.20")
        self.assertEqual(i["en12"]["mask"], 24)
        self.assertTrue(i["en12"]["active"])
        self.assertIn("2500Base-T", i["en12"]["media"])

    def test_service_order_skips_disabled_services(self):
        self.assertEqual(naslink.parse_service_order(ORDER),
                         [("Living Room 5G LAN", "en12"), ("Wi-Fi", "en0")])

    def test_link_speed_reads_the_media_line(self):
        self.assertEqual(naslink.link_speed("autoselect (2500Base-T <full-duplex>)"), "2.5 GbE")
        self.assertEqual(naslink.link_speed("autoselect (1000baseT <full-duplex>)"), "1 GbE")
        self.assertEqual(naslink.link_speed("autoselect"), "")


class ChooseTests(unittest.TestCase):
    def setUp(self):
        self.i = naslink.parse_ifconfig(IFCONFIG)
        self.p = naslink.parse_hardware_ports(PORTS)
        self.o = naslink.parse_service_order(ORDER)

    def test_ethernet_first_binds_the_cable_not_the_air_nor_the_phone(self):
        self.assertEqual(naslink.choose("192.168.1.195", self.i, self.p, self.o, "ethernet"),
                         ("en12", False))

    def test_wifi_first_binds_the_air(self):
        self.assertEqual(naslink.choose("192.168.1.195", self.i, self.p, self.o, "wifi"),
                         ("en0", False))

    def test_ethernet_only_without_a_cable_is_unavailable_never_wifi(self):
        del self.i["en12"]
        self.assertEqual(naslink.choose("192.168.1.195", self.i, self.p, self.o, "ethernet_only"),
                         (None, True))

    def test_ethernet_first_falls_back_to_wifi_when_unplugged(self):
        self.i["en12"]["active"] = False
        self.assertEqual(naslink.choose("192.168.1.195", self.i, self.p, self.o, "ethernet"),
                         ("en0", False))

    def test_an_unknown_setting_is_ethernet_first(self):
        self.assertEqual(naslink.valid_priority("cable"), "ethernet")


class ProofTests(unittest.TestCase):
    def test_a_direct_pong_proves_the_lan_address(self):
        out = "pong from nas (100.101.182.68) via 192.168.1.195:41691 in 2ms"
        self.assertEqual(naslink.parse_pong(out, "100.101.182.68"), "192.168.1.195")

    def test_a_relayed_or_public_pong_proves_nothing(self):
        self.assertIsNone(naslink.parse_pong("pong from nas (100.101.182.68) via DERP(sea) in 40ms",
                                             "100.101.182.68"))
        self.assertIsNone(naslink.parse_pong("pong from nas (100.101.182.68) via 8.8.8.8:41641",
                                             "100.101.182.68"))

    def test_a_bare_literal_is_never_its_own_proof(self):
        """Visionary's review 2026-09-30: a 192.168.1.x matches half the networks in the world."""
        self.assertIsNone(naslink.lan_link(["192.168.1.195"]))


class DescribeTests(unittest.TestCase):
    def test_the_step_line_names_the_link(self):
        ln = {"kind": "Ethernet", "name": "Living Room 5G LAN", "speed": "2.5 GbE"}
        self.assertEqual(naslink.describe(ln), "Ethernet · Living Room 5G LAN · 2.5 GbE")
        self.assertEqual(naslink.describe(None), "")

    def test_the_link_key_ignores_the_settings_name(self):
        a = {"iface": "en12", "bound": True, "priority": "ethernet"}
        b = {"iface": "en12", "bound": True, "priority": "ethernet_only"}
        self.assertEqual(naslink.link_key(a), naslink.link_key(b))


if __name__ == "__main__":
    unittest.main()


class HardwareProofTests(unittest.TestCase):
    """2026-10-07: mDNS silent and Tailscale hairpinned through the public address — the configured
    literal is proven by the hardware address that answered at the last good login."""

    def test_arp_lines_are_read_for_that_address_only(self):
        out = ("? (192.168.1.195) at 6c:1f:f7:a:b:c on en0 ifscope [ethernet]\n"
               "? (192.168.1.195) at 6c:1f:f7:0a:0b:0c on en12 ifscope [ethernet]\n"
               "? (192.168.1.1) at 11:22:33:44:55:66 on en12 ifscope [ethernet]\n")
        self.assertEqual(naslink.parse_arp(out, "192.168.1.195"), {"6c:1f:f7:0a:0b:0c"})

    def test_a_proof_on_one_link_does_not_count_for_another(self):
        out = ("? (192.168.1.195) at 6c:1f:f7:0a:0b:0c on en0 ifscope [ethernet]\n"
               "? (192.168.1.195) at aa:bb:cc:dd:ee:ff on en12 ifscope [ethernet]\n")
        self.assertEqual(naslink.parse_arp(out, "192.168.1.195", iface="en12"), {"aa:bb:cc:dd:ee:ff"})
        self.assertEqual(naslink.parse_arp(out, "192.168.1.195", iface="en7"), set())

    def test_a_tailscale_or_public_literal_is_never_a_candidate(self):
        self.assertFalse(naslink._private_literal("100.101.1.2"))
        self.assertFalse(naslink._private_literal("8.8.8.8"))
        self.assertTrue(naslink._private_literal("192.168.1.195"))

    def test_nothing_is_learned_or_proven_from_a_test(self):
        naslink.learn("192.168.1.195")
        self.assertFalse(naslink.literal_proven("192.168.1.195"))


class NotTheNasTests(unittest.TestCase):
    """Live-caught 2026-12-27: away from home, on a network numbered like home, another device
    held the NAS's address and the engine went there first with the NAS's password ready."""

    NAS = "192.168.1.195"
    HOME = {"en0": {"inet": "192.168.1.66", "mask": 24, "active": True, "media": ""}}

    def setUp(self):
        self.saved = (naslink._known_macs, naslink._ifaces_now, naslink._arp_macs)
        naslink._mac_cache.clear()
        self.asked = []

    def tearDown(self):
        naslink._known_macs, naslink._ifaces_now, naslink._arp_macs = self.saved
        naslink._mac_cache.clear()

    def world(self, known="6c:1f:f7:2a:16:d5", answering=("c8:d9:d2:82:1b:82",), ifaces=None):
        naslink._known_macs = lambda: ({self.NAS: known} if known else {})
        naslink._ifaces_now = lambda: (self.HOME if ifaces is None else ifaces)

        def arp(ip, populate=True, iface=None):
            self.asked.append((ip, populate))
            return set(answering)
        naslink._arp_macs = arp

    def test_the_decision(self):
        self.assertTrue(naslink.refuted("aa", {"bb"}))
        self.assertFalse(naslink.refuted("aa", {"aa"}))
        self.assertFalse(naslink.refuted("aa", {"aa", "bb"}))
        self.assertFalse(naslink.refuted("aa", set()))       # nobody answers: nothing to refuse
        self.assertFalse(naslink.refuted(None, {"bb"}))      # never logged in there: no record
        self.assertFalse(naslink.refuted("", set()))

    def test_another_device_at_the_nas_address_is_refused(self):
        self.world()
        self.assertTrue(naslink.literal_refuted(self.NAS))

    def test_the_nas_itself_is_not(self):
        self.world(answering=("6c:1f:f7:2a:16:d5",))
        self.assertFalse(naslink.literal_refuted(self.NAS))

    def test_an_address_never_logged_in_to_is_not(self):
        self.world(known=None)
        self.assertFalse(naslink.literal_refuted(self.NAS))
        self.assertEqual(self.asked, [])

    def test_off_its_own_network_nothing_is_read_and_nothing_refused(self):
        self.world(ifaces={"en0": {"inet": "10.0.0.8", "mask": 24, "active": True, "media": ""}})
        self.assertFalse(naslink.literal_refuted(self.NAS))
        self.assertEqual(self.asked, [])

    def test_only_a_private_literal_is_ever_looked_at(self):
        self.world()
        for host in ("100.101.1.2", "nas.local", "8.8.8.8", None):
            self.assertFalse(naslink.literal_refuted(host), host)
        self.assertEqual(self.asked, [])

    def test_a_running_legs_check_never_sends_the_packet_that_fills_the_table(self):
        self.world(answering=())
        self.assertFalse(naslink.literal_refuted(self.NAS, wait=False))
        self.assertEqual(self.asked, [(self.NAS, False)])
        # ...and an empty answer got without it is not remembered as "fine"
        self.world()
        self.assertTrue(naslink.literal_refuted(self.NAS, wait=False))

    def test_the_answer_is_cached_per_network(self):
        self.world()
        self.assertTrue(naslink.literal_refuted(self.NAS))
        self.assertTrue(naslink.literal_refuted(self.NAS))
        self.assertEqual(len(self.asked), 1)
        # back home (another attachment) it is asked again
        self.world(answering=("6c:1f:f7:2a:16:d5",),
                   ifaces={"en12": {"inet": "192.168.1.20", "mask": 24, "active": True, "media": ""}})
        self.assertFalse(naslink.literal_refuted(self.NAS))


# What the Ally printed on 2026-12-27 (`ip -j addr show`, iproute2 7.0), addresses changed. The
# bridge is not the Ally's: it is the case a container host adds.
IP_ADDR = json.dumps([
    {"ifindex": 1, "ifname": "lo", "flags": ["LOOPBACK", "UP", "LOWER_UP"], "operstate": "UNKNOWN",
     "link_type": "loopback",
     "addr_info": [{"family": "inet", "local": "127.0.0.1", "prefixlen": 8, "scope": "host"},
                   {"family": "inet6", "local": "::1", "prefixlen": 128, "scope": "host"}]},
    {"ifindex": 2, "ifname": "enp11s0f3u1u2", "flags": ["BROADCAST", "MULTICAST", "UP", "LOWER_UP"],
     "operstate": "UP", "link_type": "ether",
     "addr_info": [{"family": "inet6", "local": "fe80::1", "prefixlen": 64, "scope": "link"},
                   {"family": "inet", "local": "192.168.1.133", "prefixlen": 24,
                    "broadcast": "192.168.1.255", "scope": "global", "dynamic": True}]},
    {"ifindex": 3, "ifname": "wlp6s0", "flags": ["BROADCAST", "MULTICAST"], "operstate": "DOWN",
     "link_type": "ether", "addr_info": []},
    {"ifindex": 4, "ifname": "tailscale0",
     "flags": ["POINTOPOINT", "MULTICAST", "NOARP", "UP", "LOWER_UP"], "operstate": "UNKNOWN",
     "link_type": "none",
     "addr_info": [{"family": "inet", "local": "100.79.1.2", "prefixlen": 32, "scope": "global"}]},
    {"ifindex": 5, "ifname": "br-0a1b2c", "flags": ["BROADCAST", "MULTICAST", "UP", "LOWER_UP"],
     "operstate": "UP", "link_type": "ether",
     "addr_info": [{"family": "inet", "local": "172.18.0.1", "prefixlen": 16, "scope": "global"}]},
])
NAS = "192.168.1.195"


def fake_sys_net(root):
    """A /sys/class/net the shape of the Ally's: a USB Ethernet adapter, Wi-Fi, loopback, the
    Tailscale tunnel, a bridge, and a phone sharing its connection over USB."""
    drivers, net = os.path.join(root, "drivers"), os.path.join(root, "net")

    def dev(name, driver=None, wireless=False, speed=None):
        d = os.path.join(net, name)
        os.makedirs(d)
        if driver:
            os.makedirs(os.path.join(d, "device"))
            os.makedirs(os.path.join(drivers, driver), exist_ok=True)
            os.symlink(os.path.join(drivers, driver), os.path.join(d, "device", "driver"))
        if wireless:
            os.makedirs(os.path.join(d, "wireless"))
        if speed is not None:
            with open(os.path.join(d, "speed"), "w") as f:
                f.write("%s\n" % speed)

    dev("enp11s0f3u1u2", driver="r8152", speed=1000)
    dev("wlp6s0", driver="mt7921e", wireless=True)
    dev("lo")
    dev("tailscale0", speed=-1)
    dev("br-0a1b2c", speed=10000)
    dev("usb0", driver="ipheth", speed=480)
    with open(os.path.join(net, "bonding_masters"), "w") as f:      # sysfs keeps files here too
        f.write("\n")
    return net


class LinuxTests(unittest.TestCase):
    """The backend is the Ally, and the Ally is Linux (live-caught 2026-12-27): every reader here
    was written against macOS's `ifconfig`, `arp` and `networksetup`. There it read NO interface
    and NO hardware address, so nothing was ever bound to the cable, "Ethernet only" would have
    failed every transfer, and the refusal to log in to somebody else's device at the NAS's
    address could never fire on the machine that does the logging in."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="exp-sysnet-")
        self.sysnet = naslink.read_sys_net(fake_sys_net(self.root))
        self.ifaces = naslink.linux_ifaces(naslink.parse_ip_addr(IP_ADDR), self.sysnet)
        self.ports = naslink.linux_ports(self.sysnet)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    # -- the interfaces --------------------------------------------------------------------------

    def test_ip_addr_gives_the_same_shape_as_ifconfig(self):
        i = naslink.parse_ip_addr(IP_ADDR)
        self.assertEqual(i["enp11s0f3u1u2"]["inet"], "192.168.1.133")
        self.assertEqual(i["enp11s0f3u1u2"]["mask"], 24)
        self.assertIs(i["enp11s0f3u1u2"]["active"], True)
        self.assertEqual(i["tailscale0"]["mask"], 32)
        self.assertNotIn("wlp6s0", i, "no IPv4 address, like parse_ifconfig")

    def test_a_pulled_cable_is_not_active_though_its_address_stays(self):
        rows = [{"ifname": "eth0", "flags": ["NO-CARRIER", "BROADCAST", "MULTICAST", "UP"],
                 "operstate": "DOWN", "link_type": "ether",
                 "addr_info": [{"family": "inet", "local": "192.168.1.9", "prefixlen": 24}]}]
        self.assertIs(naslink.parse_ip_addr(json.dumps(rows))["eth0"]["active"], False)

    def test_junk_reads_as_no_interfaces_and_never_raises(self):
        for junk in (None, "", "not json", "{}", "[1, null, {}]",
                     json.dumps([{"ifname": "eth0", "addr_info": [{"family": "inet"}]}]),
                     json.dumps([{"ifname": "eth0", "addr_info": [
                         {"family": "inet", "local": "192.168.1.9", "prefixlen": "x"}]}])):
            self.assertEqual(naslink.parse_ip_addr(junk), {}, junk)

    # -- what kind of port each one is -----------------------------------------------------------

    def test_sysfs_says_which_are_real_ports_and_what_drives_them(self):
        s = self.sysnet
        self.assertEqual((s["enp11s0f3u1u2"]["physical"], s["enp11s0f3u1u2"]["driver"],
                          s["enp11s0f3u1u2"]["mbps"]), (True, "r8152", 1000))
        self.assertTrue(s["wlp6s0"]["wireless"])
        self.assertIsNone(s["wlp6s0"]["mbps"], "a Wi-Fi card has no speed file to read")
        self.assertFalse(s["tailscale0"]["physical"])
        self.assertIsNone(s["tailscale0"]["mbps"], "-1 is the kernel's 'not known'")
        self.assertEqual(naslink.read_sys_net(os.path.join(self.root, "missing")), {})

    def test_ports_name_only_real_ports(self):
        self.assertEqual(self.ports, {"enp11s0f3u1u2": "Ethernet", "wlp6s0": "Wi-Fi",
                                      "usb0": "USB tether"})
        self.assertTrue(naslink.is_wifi("wlp6s0", self.ports))
        self.assertTrue(naslink.is_ethernet_like("enp11s0f3u1u2", self.ports))
        self.assertFalse(naslink.is_ethernet_like("usb0", self.ports), "a phone is over the air")

    def test_a_tunnel_or_a_bridge_is_marked_and_a_real_port_is_not(self):
        self.assertFalse(self.ifaces["enp11s0f3u1u2"].get("virtual"))
        self.assertEqual(self.ifaces["enp11s0f3u1u2"]["mbps"], 1000)
        for dev in ("lo", "tailscale0", "br-0a1b2c"):
            self.assertTrue(self.ifaces[dev]["virtual"], dev)

    def test_with_sysfs_unreadable_only_the_link_type_marks_a_tunnel(self):
        i = naslink.linux_ifaces(naslink.parse_ip_addr(IP_ADDR), {})
        self.assertTrue(i["tailscale0"]["virtual"])
        self.assertFalse(i["enp11s0f3u1u2"].get("virtual"))
        self.assertFalse(i["br-0a1b2c"].get("virtual"), "unknown is not a no")

    # -- choosing ----------------------------------------------------------------------------------

    def test_the_cable_is_chosen_and_bound(self):
        self.assertEqual(naslink.choose(NAS, self.ifaces, self.ports, [], "ethernet"),
                         ("enp11s0f3u1u2", False))
        self.assertEqual(naslink.choose(NAS, self.ifaces, self.ports, [], "ethernet_only"),
                         ("enp11s0f3u1u2", False))
        self.assertEqual(naslink.attachment(NAS, self.ifaces),
                         (("enp11s0f3u1u2", "192.168.1.133", 24),))

    def test_a_bridge_on_the_nas_subnet_is_never_the_cable(self):
        ifaces = dict(self.ifaces)
        del ifaces["enp11s0f3u1u2"]
        ifaces["br-0a1b2c"] = dict(ifaces["br-0a1b2c"], inet="192.168.1.2", mask=24)
        self.assertEqual(naslink.choose(NAS, ifaces, self.ports, [], "ethernet"), (None, False))
        self.assertEqual(naslink.choose(NAS, ifaces, self.ports, [], "ethernet_only"), (None, True))
        self.assertEqual(naslink.choose(None, ifaces, self.ports, [], "ethernet_only"), (None, True),
                         "with the address unknown, Ethernet only pins to a REAL wired port")

    def test_wifi_is_wifi(self):
        ifaces = {"wlp6s0": {"inet": "192.168.1.77", "mask": 24, "active": True, "media": ""}}
        self.assertEqual(naslink.choose(NAS, ifaces, self.ports, [], "ethernet"), ("wlp6s0", False))
        self.assertEqual(naslink.choose(NAS, ifaces, self.ports, [], "ethernet_only"), (None, True))

    def test_this_machines_own_addresses(self):
        """A bridge sorts before the cable and carries a private address too."""
        self.assertEqual(naslink.parse_own(self.ifaces), ("192.168.1.133", "100.79.1.2"))

    def test_the_speed_comes_from_the_kernel(self):
        self.assertEqual(naslink.speed_label(1000), "1 GbE")
        self.assertEqual(naslink.speed_label(2500), "2.5 GbE")
        self.assertEqual(naslink.speed_label(100), "100 Mb/s")
        for unknown in (None, -1, 0, "x"):
            self.assertEqual(naslink.speed_label(unknown), "")

    # -- who answers at an address -------------------------------------------------------------

    def test_the_neighbour_table_gives_the_hardware_address(self):
        out = json.dumps([{"dst": NAS, "dev": "enp11s0f3u1u2", "lladdr": "6c:1f:f7:a:b:c",
                           "state": ["STALE"]},
                          {"dst": "192.168.1.1", "dev": "enp11s0f3u1u2",
                           "lladdr": "11:22:33:44:55:66", "state": ["REACHABLE"]}])
        self.assertEqual(naslink.parse_neigh(out, NAS), {"6c:1f:f7:0a:0b:0c"})
        self.assertEqual(naslink.parse_neigh(out, NAS, iface="enp11s0f3u1u2"), {"6c:1f:f7:0a:0b:0c"})
        self.assertEqual(naslink.parse_neigh(out, NAS, iface="wlp6s0"), set())

    def test_nobody_answering_is_no_address(self):
        """A FAILED or INCOMPLETE entry is the kernel saying nobody answered: no proof, and
        nothing to refute the NAS with either."""
        for rows in ([], [{"dst": NAS, "dev": "eth0", "state": ["FAILED"]}],
                     [{"dst": NAS, "dev": "eth0", "state": ["INCOMPLETE"]}],
                     [{"dst": NAS, "dev": "eth0", "lladdr": "6c:1f:f7:0a:0b:0c", "state": ["FAILED"]}],
                     [{"dst": NAS, "dev": "eth0", "lladdr": "not-an-address", "state": ["STALE"]}]):
            self.assertEqual(naslink.parse_neigh(json.dumps(rows), NAS), set(), rows)
        for junk in (None, "", "garbage", "{}", "[null, 3]"):
            self.assertEqual(naslink.parse_neigh(junk, NAS), set(), junk)

    def test_a_different_device_at_the_address_refutes_it_on_linux_too(self):
        out = json.dumps([{"dst": NAS, "dev": "enp11s0f3u1u2", "lladdr": "aa:bb:cc:dd:ee:ff",
                           "state": ["REACHABLE"]}])
        self.assertTrue(naslink.refuted("6c:1f:f7:0a:0b:0c", naslink.parse_neigh(out, NAS)))

    # -- the commands ----------------------------------------------------------------------------

    def test_each_question_is_asked_with_the_tools_the_machine_has(self):
        self.assertEqual(naslink.build_ifaces_command(False), [naslink.IFCONFIG])
        self.assertEqual(naslink.build_ifaces_command(True, "/usr/sbin/ip"),
                         ["/usr/sbin/ip", "-j", "addr", "show"])
        self.assertEqual(naslink.build_neigh_command(False, NAS), [naslink.ARP, "-n", NAS])
        self.assertEqual(naslink.build_neigh_command(True, NAS, "/usr/sbin/ip"),
                         ["/usr/sbin/ip", "-j", "neigh", "show", NAS])
        self.assertEqual(naslink.build_route_command(False, NAS), [naslink.ROUTE, "-n", "get", NAS])
        self.assertEqual(naslink.build_route_command(True, NAS, "/usr/sbin/ip"),
                         ["/usr/sbin/ip", "-j", "route", "get", NAS])

    def test_linux_without_the_ip_tool_asks_nothing(self):
        for build in (naslink.build_ifaces_command,):
            self.assertIsNone(build(True, None))
        self.assertIsNone(naslink.build_neigh_command(True, NAS, None))
        self.assertIsNone(naslink.build_route_command(True, NAS, None))

    def test_the_route_names_its_device_in_both_dialects(self):
        self.assertEqual(naslink.parse_route_dev(
            "   route to: 192.168.1.195\n  interface: en12\n      flags: <UP>\n"), "en12")
        self.assertEqual(naslink.parse_route_dev(json.dumps(
            [{"dst": NAS, "dev": "enp11s0f3u1u2", "prefsrc": "192.168.1.133", "flags": []}])),
            "enp11s0f3u1u2")
        for junk in (None, "", "[]", "[{}]", "nothing here"):
            self.assertIsNone(naslink.parse_route_dev(junk), junk)

    def test_tailscales_tool_is_looked_for_where_linux_keeps_it(self):
        self.assertIn("/usr/bin/tailscale", naslink.TAILSCALE_CLIS)

    def test_a_test_never_reads_the_live_machine(self):
        self.assertEqual(naslink._read_ifaces(), {})
        self.assertEqual(naslink._read_ports_order(), ({}, []))
        self.assertEqual(naslink._arp_macs(NAS, populate=False), set())


class OwnAddressesTests(unittest.TestCase):
    """(lan, tailscale) of this Mac for the engine's remote URLs (2026-12-26): a phone on another
    network must be told an address that actually leads here."""

    def test_a_private_active_link_is_the_lan_and_the_cgnat_range_is_tailscale(self):
        ifaces = {"en0": {"inet": "192.168.1.50", "mask": 24, "active": True, "media": ""},
                  "utun4": {"inet": "100.101.1.2", "mask": 32, "active": True, "media": ""}}
        self.assertEqual(naslink.parse_own(ifaces), ("192.168.1.50", "100.101.1.2"))

    def test_a_tunnel_is_never_the_lan_even_when_private(self):
        ifaces = {"utun0": {"inet": "10.9.8.7", "mask": 30, "active": True, "media": ""}}
        self.assertEqual(naslink.parse_own(ifaces), (None, None))

    def test_an_inactive_or_public_link_is_not_the_lan(self):
        ifaces = {"en0": {"inet": "192.168.1.50", "mask": 24, "active": False, "media": ""},
                  "en5": {"inet": "8.8.8.8", "mask": 24, "active": True, "media": ""}}
        self.assertEqual(naslink.parse_own(ifaces), (None, None))

    def test_junk_yields_no_addresses_and_never_raises(self):
        for junk in (None, {}, {"en0": {"inet": "not-an-ip", "active": True}}, {"en0": None}):
            self.assertEqual(naslink.parse_own(junk), (None, None))
