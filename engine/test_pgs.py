"""The PGS decoder. Built from synthetic streams so every rule is pinned without a disc; the real-data
check (Drive (2011): 692 + 656 cues, parse+PNG 4.5 s a track) is in the commit that added it."""

import os
import shutil
import struct
import tempfile
import unittest
import zlib

import pgs


def seg(pts_cs, typ, body):
    return b"PG" + struct.pack(">II", pts_cs * pgs.TICKS_PER_CS, 0) + bytes([typ]) + \
        struct.pack(">H", len(body)) + body


def pcs(objs, state=0x80, palette=0):
    body = struct.pack(">HHBHBBBB", 1920, 1080, 0x10, 1, state, 0, palette, len(objs))
    for oid, x, y in objs:
        body += struct.pack(">HBBHH", oid, 0, 0, x, y)
    return body


def pds(entries, pid=0):
    body = bytes([pid, 0])
    for e, (y, a) in entries.items():
        body += bytes([e, y, 128, 128, a])
    return body


# 4x2 bitmap: row 0 = [1,1,0,0], row 1 = [0,0,1,1]
RLE = bytes([1, 1, 0x00, 0x02, 0x00, 0x00,
             0x00, 0x02, 1, 1, 0x00, 0x00])


def ods(oid, w, h, data, first=True, last=True):
    flag = (0x80 if first else 0) | (0x40 if last else 0)
    if first:
        return struct.pack(">HBB", oid, 0, flag) + struct.pack(">I", len(data) + 4)[1:] + \
            struct.pack(">HH", w, h) + data
    return struct.pack(">HBB", oid, 0, flag) + data


def stream(*parts):
    return b"".join(parts)


class DecodeTests(unittest.TestCase):
    def test_rle_lines_and_runs(self):
        self.assertEqual(list(pgs.decode_rle(RLE, 4, 2)), [1, 1, 0, 0, 0, 0, 1, 1])

    def test_long_runs_and_coloured_runs(self):
        # 0x00 0x80|3 colour 2 -> three pixels of colour 2; 0x00 0x40|0 0x05 -> five of colour 0
        data = bytes([0x00, 0x83, 2, 0x00, 0x40, 0x05, 0x00, 0x00])
        self.assertEqual(list(pgs.decode_rle(data, 8, 1)), [2, 2, 2, 0, 0, 0, 0, 0])

    def test_a_picture_that_breaks_off_is_shown_as_far_as_it_goes(self):
        """One damaged picture made the whole track unreadable, every other line with it."""
        for cut in (bytes([1, 1, 0x00, 0xC0]), bytes([1, 1, 0x00, 0x81]), bytes([1, 1, 0x00, 0xC0, 9]),
                    bytes([1, 1, 0x00, 0x40]), bytes([1, 1, 0x00])):
            self.assertEqual(list(pgs.decode_rle(cut, 4, 2))[:2], [1, 1], cut)

    def test_text_comes_out_dark_on_white(self):
        gray = pgs.to_gray(bytearray([0, 1]), {1: (235, 255)})
        self.assertEqual(gray[0], 255)          # transparent background -> white
        self.assertLess(gray[1], 40)            # opaque white text -> dark


class CueTests(unittest.TestCase):
    def _one_cue(self, ods_parts):
        return stream(seg(1000, pgs.PCS, pcs([(1, 100, 900)])),
                      seg(1000, pgs.PDS, pds({1: (235, 255)})),
                      *[seg(1000, pgs.ODS, p) for p in ods_parts],
                      seg(1000, pgs.END, b""),
                      seg(1250, pgs.PCS, pcs([], state=0x00)),
                      seg(1250, pgs.END, b""))

    def test_a_cue_runs_from_its_composition_to_the_clear(self):
        cues = pgs.cues(self._one_cue([ods(1, 4, 2, RLE)]))
        self.assertEqual(len(cues), 1)
        self.assertEqual((cues[0]["start_cs"], cues[0]["end_cs"]), (1000, 1250))
        x, y, w, h, gray = cues[0]["objects"][0]
        self.assertEqual((x, y, w, h), (100, 900, 4, 2))
        self.assertEqual(len(gray), 8)

    def test_a_bitmap_split_across_segments_is_joined(self):
        whole = pgs.cues(self._one_cue([ods(1, 4, 2, RLE)]))[0]["objects"][0][4]
        split = pgs.cues(self._one_cue([ods(1, 4, 2, RLE[:5], last=False),
                                        ods(1, 0, 0, RLE[5:], first=False)]))[0]["objects"][0][4]
        self.assertEqual(whole, split)

    def test_an_object_defined_earlier_in_the_epoch_can_be_shown_again(self):
        data = stream(self._one_cue([ods(1, 4, 2, RLE)]),
                      seg(2000, pgs.PCS, pcs([(1, 100, 900)], state=0x00)),
                      seg(2000, pgs.END, b""),
                      seg(2200, pgs.PCS, pcs([], state=0x00)),
                      seg(2200, pgs.END, b""))
        cues = pgs.cues(data)
        self.assertEqual([(c["start_cs"], c["end_cs"]) for c in cues], [(1000, 1250), (2000, 2200)])

    def test_garbage_is_refused_not_misread(self):
        with self.assertRaises(pgs.PGSError):
            pgs.cues(b"not a subtitle stream at all")


class WriteTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_the_manifest_lists_each_cue_with_its_png(self):
        shown = pgs.cues(CueTests()._one_cue([ods(1, 4, 2, RLE)]))
        m = pgs.write_pngs(shown, os.path.join(self.d, "png"), "s6_full")
        self.assertEqual(m["track"], "s6_full")
        img = m["cues"][0]["images"][0]
        with open(img["png"], "rb") as f:
            png = f.read()
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        idat = png[png.index(b"IDAT") + 4:png.index(b"IEND") - 8]
        self.assertEqual(len(zlib.decompress(idat)), 2 * (1 + 4))   # 2 rows, filter byte + 4 px


if __name__ == "__main__":
    unittest.main()
