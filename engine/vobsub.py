#!/usr/bin/python3
"""DVD subtitles (VobSub, ffmpeg's dvd_subtitle) as pictures the subtitle reader can read.

30 of Adam's 806 film files carry their English subtitles only like this (MEASURED 2026-12-29), and
until then they were reported as unreadable: those films were filtered with no subtitles to check
the hearing against. Four of them, looked at: 1920x1080 pictures, made from a Blu-ray's by the
program that shrank the film.

A packet is one picture of four colours, in two fields of run lengths, and a few commands that say
which palette entries they are, how see-through, where it stands and when it comes and goes. The
palette is text in the stream's header. ffmpeg copies the track into a small file of its own
(subtitles.build_extract_command) and ffprobe prints that file's packets (`build_packets_command`);
`cues` answers in pgs.cues's shape, so pgs.write_pngs and the reader do not know the difference."""
import re
import struct

import pgs


# No line stays up this long: such an end is ffmpeg's way of not knowing one, and then a line has
# this much.
LONGEST_CS = 3000
LINE_CS = 700


class VobSubError(ValueError):
    pass


def build_packets_command(ffprobe, path):
    """PURE. ffprobe argv printing the track's header and every packet with its bytes, as JSON."""
    return [ffprobe, "-v", "error", "-show_entries",
            "stream=codec_name,extradata:packet=pts_time,duration_time,data", "-show_data",
            "-of", "json", path]


def undump(text):
    """PURE. The bytes ffprobe printed: an offset, 16 bytes in hex, and the same as letters."""
    return bytes.fromhex("".join(line.partition(": ")[2][:40].replace(" ", "")
                                 for line in str(text or "").splitlines() if ": " in line))


def palette(header):
    """PURE. How bright each of the film's 16 colours is, from the header's "palette:" line."""
    m = re.search(r"palette:\s*([0-9a-fA-F]{6}(?:\s*,\s*[0-9a-fA-F]{6}){3,15})", header)
    if not m:
        raise VobSubError("the track does not say what its colours are")
    rgb = [bytes.fromhex(c.strip()) for c in m.group(1).split(",")]
    return [(299 * r + 587 * g + 114 * b) // 1000 for r, g, b in rgb]


def _runs(data, at, width, rows):
    """PURE. `rows` lines of `width` colours (0 to 3) from the run lengths at byte `at`."""
    out, i = [], at * 2

    def nibble(k):
        b = data[k >> 1]
        return b & 15 if k & 1 else b >> 4
    for _ in range(rows):
        line = bytearray()
        while len(line) < width:
            v = nibble(i)
            i += 1
            for least in (4, 16, 64):
                if v >= least:
                    break
                v = v << 4 | nibble(i)
                i += 1
            n = v >> 2 or width                             # no length: to the end of the line
            line += bytes([v & 3]) * min(n, width - len(line))
        out.append(line)
        i += i & 1                                          # every line starts on a whole byte
    return out


def picture(packet):
    """PURE. {start, stop, x, y, w, h, pixels, colours, alphas} of one packet; its times are 1/90000
    seconds after the packet's own, `stop` None where it does not say."""
    big = packet[:2] == b"\0\0"                             # too large for two-byte offsets
    size = 4 if big else 2

    def number(i):
        return struct.unpack(">I" if big else ">H", packet[i:i + size])[0]
    got = {"start": 0, "stop": None}
    at, seen = number(6 if big else 2), set()
    while at not in seen and at + 2 + size < len(packet):
        seen.add(at)
        when, after, i = struct.unpack(">H", packet[at:at + 2])[0] * 1024, number(at + 2), at + 2 + size
        while i < len(packet):
            what, b = packet[i], packet[i + 1:i + 9]
            if what == 1:
                got["start"] = when
            elif what == 2:
                got["stop"] = when
            elif what in (3, 4):
                got["colours" if what == 3 else "alphas"] = [b[1] & 15, b[1] >> 4, b[0] & 15, b[0] >> 4]
                i += 2
            elif what == 5:
                x, x2 = b[0] << 4 | b[1] >> 4, (b[1] & 15) << 8 | b[2]
                y, y2 = b[3] << 4 | b[4] >> 4, (b[4] & 15) << 8 | b[5]
                got.update(x=x, y=y, w=x2 - x + 1, h=y2 - y + 1)
                i += 6
            elif what in (6, 0x86):
                wide = what == 0x86
                got["fields"] = struct.unpack(">II" if wide else ">HH", b[:8 if wide else 4])
                i += 8 if wide else 4
            elif what != 0:
                break                                       # 0xff, or nothing we know
            i += 1
        at = after
    w, h = got["w"], got["h"]
    if not (0 < w <= 4096 and 0 < h <= 4096):
        raise VobSubError("a picture of %d by %d" % (w, h))
    odd = [_runs(packet, got["fields"][0], w, (h + 1) // 2), _runs(packet, got["fields"][1], w, h // 2)]
    return dict(got, pixels=b"".join(bytes(odd[r & 1][r >> 1]) for r in range(h)))


def cues(doc):
    """PURE. [{start_cs, end_cs, objects: [(x, y, w, h, gray)]}] from what build_packets_command
    printed, dark on white like pgs.cues. A packet that cannot be read is left out: the others can."""
    streams = [s for s in doc.get("streams") or [] if s.get("codec_name") in (None, "dvd_subtitle")]
    luma = palette(undump((streams or [{}])[0].get("extradata")).decode("latin-1"))
    out = []
    for p in doc.get("packets") or []:
        try:
            pts, pic = float(p["pts_time"]) * 100.0, picture(undump(p.get("data")))
            look = {k: (luma[c] if c < len(luma) else 0, a * 17)
                    for k, (c, a) in enumerate(zip(pic["colours"], pic["alphas"]))}
            gray = pgs.to_gray(pic["pixels"], look)
        except (KeyError, IndexError, TypeError, ValueError, struct.error):
            continue
        start = pts + pic["start"] / 900.0
        ends = [pts + pic["stop"] / 900.0 if pic["stop"] else 0.0,
                pts + float(p.get("duration_time") or 0) * 100.0]
        end = next((e for e in ends if 0 < e - start <= LONGEST_CS), start + LINE_CS)
        out.append({"start_cs": int(start), "end_cs": int(end),
                    "objects": [(pic["x"], pic["y"], pic["w"], pic["h"], gray)]})
    out.sort(key=lambda c: c["start_cs"])
    for c, after in zip(out, out[1:]):
        c["end_cs"] = min(c["end_cs"], after["start_cs"])
    return out
