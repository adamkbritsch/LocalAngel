"""The DVD subtitle decoder, on packets built here so every rule is pinned without a disc. The
check on real ones (four films of the library) is in the commit that added it."""
import struct
import unittest

import vobsub

INFO = "size: 720x480\npalette: 000000, f0f0f0, cccccc, 00ff00, " + ", ".join(["123456"] * 12) + "\n"


def nibbles(*codes):
    """Run codes (length, colour), each line padded to a whole byte. (0, colour) runs to the edge."""
    out = ""
    for line in codes:
        s = ""
        for n, colour in line:
            v = n << 2 | colour
            s += "%04x" % v if n == 0 or n > 63 else "%03x" % v if n > 15 else "%02x" % v if n > 3 else "%x" % v
        out += s + "0" * (len(s) % 2)
    return bytes.fromhex(out)


def spu(top, bottom, x=10, y=400, w=8, h=2, colours=(0, 1, 2, 3), alphas=(0, 15, 15, 15), start=0, stop=200):
    """One packet: two fields of runs, then "show it like this" and "take it away"."""
    data = top + bottom
    c3, a3 = colours[::-1], alphas[::-1]
    x2, y2 = x + w - 1, y + h - 1
    show = (bytes([3, c3[0] << 4 | c3[1], c3[2] << 4 | c3[3], 4, a3[0] << 4 | a3[1], a3[2] << 4 | a3[3], 5])
            + bytes([x >> 4, (x & 15) << 4 | x2 >> 8, x2 & 255, y >> 4, (y & 15) << 4 | y2 >> 8, y2 & 255, 6])
            + struct.pack(">HH", 4, 4 + len(top)) + b"\x01\xff")
    at = 4 + len(data)
    then = at + 4 + len(show)
    body = data + struct.pack(">HH", start, then) + show + struct.pack(">HH", stop, then) + b"\x02\xff"
    return struct.pack(">HH", 4 + len(body), at) + body


def dump(raw):
    """As ffprobe -show_data prints bytes."""
    lines = []
    for i in range(0, len(raw), 16):
        b = raw[i:i + 16]
        h = " ".join(b[k:k + 2].hex() for k in range(0, len(b), 2))
        lines.append("%08x: %-39s  %s" % (i, h, "".join(chr(c) if 32 <= c < 127 else "." for c in b)))
    return "\n" + "\n".join(lines) + "\n"


def doc(*packets, info=INFO):
    return {"streams": [{"codec_name": "dvd_subtitle", "extradata": dump(info.encode())}],
            "packets": [{"pts_time": "%.6f" % t, "duration_time": "2.000000", "data": dump(p)}
                        for t, p in packets]}


TOP, BOTTOM = nibbles([(2, 0), (4, 1), (2, 0)]), nibbles([(1, 1), (0, 0)])


class VobSubTests(unittest.TestCase):
    def test_a_line_is_its_picture_its_place_and_its_time(self):
        (c,) = vobsub.cues(doc((52.636, spu(TOP, BOTTOM))))
        self.assertEqual(c["start_cs"], 5263)
        self.assertEqual(c["end_cs"], 5491)                  # 52.636 s and 200 * 1024 / 90000 more
        (x, y, w, h, gray), = c["objects"]
        self.assertEqual((x, y, w, h), (10, 400, 8, 2))
        dark, white = 255 - 0xf0, 255
        self.assertEqual(list(gray), [white] * 2 + [dark] * 4 + [white] * 2 + [dark] + [white] * 7)

    def test_long_runs(self):
        line = nibbles([(20, 1), (70, 0), (0, 1)])
        (c,) = vobsub.cues(doc((1.0, spu(line, line, w=100))))
        row = list(c["objects"][0][4])[:100]
        self.assertEqual([len([v for v in row if v < 128]), row[19] < 128, row[20], row[89], row[90] < 128],
                         [30, True, 255, 255, True])

    def test_its_own_colours_and_what_is_see_through(self):
        """Colour 1 of the picture is the film's palette entry 2 here, and colour 3 cannot be seen."""
        line = nibbles([(4, 1), (4, 3)])
        (c,) = vobsub.cues(doc((1.0, spu(line, line, colours=(0, 2, 0, 1), alphas=(0, 15, 15, 0)))))
        self.assertEqual(list(c["objects"][0][4])[:8], [255 - 0xcc] * 4 + [255] * 4)

    def test_a_line_that_is_never_taken_away_ends_with_its_packet(self):
        p = spu(TOP, BOTTOM)
        p = p[:-6]                                              # no "take it away"
        (c,) = vobsub.cues(doc((3.0, p)))
        self.assertEqual((c["start_cs"], c["end_cs"]), (300, 500))

    def test_a_line_nobody_says_the_end_of_is_not_on_for_twelve_minutes(self):
        """ffmpeg writes the largest number there is where it does not know."""
        d = doc((3.0, spu(TOP, BOTTOM, stop=0xffff)), (60.0, spu(TOP, BOTTOM)))
        d["packets"][0].pop("duration_time")
        self.assertEqual([(c["start_cs"], c["end_cs"]) for c in vobsub.cues(d)], [(300, 1000), (6000, 6227)])

    def test_one_broken_packet_does_not_cost_the_others(self):
        good = spu(TOP, BOTTOM)
        got = vobsub.cues(doc((1.0, b"\x00\x09\x00"), (2.0, good[:9]), (3.0, good), (4.0, b"")))
        self.assertEqual([c["start_cs"] for c in got], [300])

    def test_a_track_with_no_palette_is_refused(self):
        with self.assertRaises(vobsub.VobSubError):
            vobsub.cues(doc((1.0, spu(TOP, BOTTOM)), info="size: 720x480\n"))


if __name__ == "__main__":
    unittest.main()
