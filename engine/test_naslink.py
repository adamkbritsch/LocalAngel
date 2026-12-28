"""The NAS link chooser's pure parts (naslink.py, ported from Visionary's nas_link.py 2026-10-07)."""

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
