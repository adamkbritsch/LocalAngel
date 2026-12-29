"""Blu-ray PGS subtitles (.sup) -> timed cues, each with its bitmap(s) written as a PNG for OCR.

Why this exists (user-dictated 2026-10-07: cross-reference the language pass with the subtitles "that
way we know where specific words are, while making sure we don't miss certain words"). The library is
UHD Blu-ray remuxes, and their English subtitles are PGS — pictures of text, not text (Drive (2011):
16 tracks, all hdmv_pgs_subtitle). The words come from OCR in the worker; everything about TIME
stays here, in pure Python the isolated engine can run (standard library only: no numpy needed).

Format, in brief. A .sup is a stream of segments, each `"PG" pts(4) dts(4) type(1) size(2) body`, pts
in 90 kHz ticks. A display set runs from a PCS (presentation composition) to an END segment and may
carry window (WDS), palette (PDS) and object (ODS) definitions. Objects and palettes persist within an
EPOCH (a PCS whose composition state is 0x80 starts one) and a later display set may show an object
defined earlier. A cue STARTS at a PCS that shows at least one object and ENDS at the next PCS of any
kind — usually one showing nothing (a clear), sometimes one replacing the text outright. ODS bitmaps
are run-length encoded and may be split across several segments (first/last-in-sequence flags).
Measured on Drive: 559 cues on the SDH track, no fragmentation, one object per composition — the
parser handles fragmentation, several objects and epoch persistence anyway, because other discs do.
"""

import os
import struct
import zlib

PDS, ODS, PCS, WDS, END = 0x14, 0x15, 0x16, 0x17, 0x80
EPOCH_START = 0x80
TICKS_PER_CS = 900          # 90 kHz -> centiseconds


class PGSError(ValueError):
    pass


def segments(data):
    """PURE. [(pts_ticks, type, body)] in stream order. Refuses anything that is not a .sup."""
    out, i, n = [], 0, len(data)
    while i < n:
        if i + 13 > n or data[i:i + 2] != b"PG":
            raise PGSError("not a PGS stream at byte %d" % i)
        pts = struct.unpack(">I", data[i + 2:i + 6])[0]
        typ = data[i + 10]
        size = struct.unpack(">H", data[i + 11:i + 13])[0]
        body = data[i + 13:i + 13 + size]
        if len(body) != size:
            raise PGSError("truncated segment at byte %d" % i)
        out.append((pts, typ, body))
        i += 13 + size
    return out


def _pcs(b):
    w, h, _fr, _num, state, _pupd, pal_id, nobj = struct.unpack(">HHBHBBBB", b[:11])
    objs, j = [], 11
    for _ in range(nobj):
        oid, _wid, flag, x, y = struct.unpack(">HBBHH", b[j:j + 8])
        j += 8
        if flag & 0x80:                      # cropped: the crop rectangle follows
            j += 8
        objs.append((oid, x, y))
    return {"w": w, "h": h, "state": state, "palette": pal_id, "objects": objs}


def _pds(b):
    pal = {}
    for k in range(2, len(b) - 4, 5):
        e, y, _cr, _cb, a = b[k:k + 5]
        pal[e] = (y, a)
    return b[0], pal


def decode_rle(data, width, height):
    """PURE. PGS run-length bitmap -> bytearray of palette indices, width*height, row-major.

    Codes: a non-zero byte is one pixel of that colour; 0x00 then 0x00 ends the line; otherwise the
    two high bits of the next byte say whether the run length is 6 or 14 bits and whether a colour
    byte follows (colour 0 when it does not)."""
    out = bytearray(width * height)
    x = y = 0
    i, n = 0, len(data)
    while i < n and y < height:
        b = data[i]
        i += 1
        if b:
            count, colour = 1, b
        else:
            if i >= n:
                break
            b2 = data[i]
            i += 1
            if b2 == 0:
                x, y = 0, y + 1
                continue
            mode = b2 & 0xC0
            if mode == 0x00:
                count, colour = b2 & 0x3F, 0
            elif mode == 0x40:
                count, colour = ((b2 & 0x3F) << 8) | data[i], 0
                i += 1
            elif mode == 0x80:
                count, colour = b2 & 0x3F, data[i]
                i += 1
            else:
                count, colour = ((b2 & 0x3F) << 8) | data[i], data[i + 1]
                i += 2
        if colour:
            start = y * width + x
            end = min(start + count, (y + 1) * width)
            if end > start:
                out[start:end] = bytes([colour]) * (end - start)
        x += count
    return out


def to_gray(indices, palette):
    """PURE. Palette indices -> 8-bit grayscale, DARK text on WHITE (what OCR reads best).

    Each entry's luma is weighted by its alpha, so the white fill of subtitle text comes out dark and
    its transparent background white; the dark outline disappears into the background, which is the
    point — it is what makes OCR misread PGS text rendered as it appears on screen."""
    lut = bytearray(256)
    for k in range(256):
        y, a = palette.get(k, (0, 0))
        lut[k] = 255 - (y * a) // 255
    return bytes(indices.translate(lut))


def write_png(path, gray, width, height):
    """A grayscale PNG with the standard library: zlib plus the four chunks a decoder needs."""
    def chunk(tag, payload):
        return (struct.pack(">I", len(payload)) + tag + payload
                + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))
    raw = b"".join(b"\x00" + gray[r * width:(r + 1) * width] for r in range(height))
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 6))
           + chunk(b"IEND", b""))
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(png)
    os.replace(tmp, path)


def cues(data):
    """PURE. [{start_cs, end_cs, objects: [(x, y, w, h, gray)]}] for every shown composition.

    A cue's end is the next composition's start; a final composition with nothing after it is given
    no end (None) and the caller decides. Objects are listed top to bottom."""
    palettes, objects, frags = {}, {}, {}
    out, current = [], None
    for pts, typ, body in segments(data):
        if typ == PCS:
            pcs = _pcs(body)
            if pcs["state"] & EPOCH_START:
                palettes, objects = {}, {}
            if current is not None:
                current["end_cs"] = pts // TICKS_PER_CS
                current = None
            current = {"start_cs": pts // TICKS_PER_CS, "end_cs": None, "pcs": pcs, "objects": []}
            out.append(current)
        elif typ == PDS:
            pid, pal = _pds(body)
            palettes.setdefault(pid, {}).update(pal)
        elif typ == ODS:
            oid = struct.unpack(">H", body[:2])[0]
            seq = body[3]
            if seq & 0x80:                   # first in sequence: length(3) width(2) height(2) data
                w, h = struct.unpack(">HH", body[7:11])
                frags[oid] = [w, h, bytearray(body[11:])]
            elif oid in frags:
                frags[oid][2] += body[4:]
            if seq & 0x40 and oid in frags:  # last in sequence: the object is complete
                w, h, rle = frags.pop(oid)
                objects[oid] = (w, h, bytes(rle))
        elif typ == END and current is not None and not current["objects"]:
            pcs = current["pcs"]
            pal = palettes.get(pcs["palette"], {})
            for oid, x, y in pcs["objects"]:
                if oid in objects:
                    w, h, rle = objects[oid]
                    current["objects"].append((x, y, w, h, to_gray(decode_rle(rle, w, h), pal)))
            current["objects"].sort(key=lambda o: o[1])
    shown = []
    for c in out:
        if c["objects"]:
            shown.append({"start_cs": c["start_cs"], "end_cs": c["end_cs"], "objects": c["objects"]})
    return shown


def write_cues(sup_path, out_dir, track):
    """write_pngs of a .sup file."""
    with open(sup_path, "rb") as f:
        return write_pngs(cues(f.read()), out_dir, track)


def write_pngs(shown, out_dir, track):
    """Write each cue's bitmaps (what `cues` answers, vobsub.cues too) as PNGs. Returns the manifest
    the OCR worker reads: {"track", "cues": [{"cue", "start_cs", "end_cs", "images": [{"png", "x",
    "y", "w", "h"}]}]}."""
    os.makedirs(out_dir, exist_ok=True)
    manifest = {"schema": 1, "track": track, "cues": []}
    for k, c in enumerate(shown):
        images = []
        for j, (x, y, w, h, gray) in enumerate(c["objects"]):
            if not (w and h):
                continue
            png = os.path.join(out_dir, "cue%04d_o%d.png" % (k, j))
            write_png(png, gray, w, h)
            images.append({"png": png, "x": x, "y": y, "w": w, "h": h})
        if images:
            manifest["cues"].append({"cue": k, "start_cs": c["start_cs"], "end_cs": c["end_cs"],
                                     "images": images})
    return manifest
