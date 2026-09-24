"""Review assets: the representative frame, filmstrip and preview clip for each moment.

Everything here is CUT FROM WHAT PASS 1 ALREADY PRODUCED. The extracted inference frames are
already tone-mapped SDR JPEGs and the proxy is already tone-mapped SDR H.264, so a review asset
costs a file copy or a short ffmpeg cut — never a second decode of a 33 GB source. That matters
because the source is deleted the moment Pass 1 finishes with a film: Adam reviews later, with
nothing local, so every asset must be complete and self-contained before the film is released.

The spec's rule that review assets are SDR at review resolution therefore falls out for free, and
so does its rule that full-res frames are never stored.
"""

import os
import subprocess

import timing
import versions

FFMPEG = versions.FFMPEG

FILMSTRIP_FRAMES = 8           # spec asks for ~6-12 evenly spaced across the moment
PREVIEW_PRE_S = 2.0
PREVIEW_POST_S = 2.0
BOX_THICKNESS = 3

# How much context a crop keeps around the box, as a fraction of the box's LARGER side. 0.9 is
# verify.MARGIN, and it is the same number for the same measured reason: a box tight around a body
# part is genuinely ambiguous, because swim shorts and their absence differ mostly OUTSIDE the box.
# Anything judging a region from a crop needs to see the person it belongs to.
CROP_MARGIN = 0.9


def nearest_sampled(frame, sampled):
    """PURE. The sampled frame closest to `frame`. `sampled` is the ascending [(frame, path)] list.

    A moment's bounds are in SOURCE frames but only every Nth frame was extracted, so every asset
    lookup has to snap. Returns None for an empty set rather than raising — a moment whose frames
    were swept can still be reviewed from its filmstrip."""
    if not sampled:
        return None
    best, best_d = None, None
    for f, path in sampled:
        d = abs(f - frame)
        if best_d is None or d < best_d:
            best, best_d = (f, path), d
    return best


def filmstrip_frames(moment, sampled, count=FILMSTRIP_FRAMES):
    """PURE. `count` evenly spaced sampled frames across the moment, ascending, deduplicated.

    Spread across the moment's own span rather than the shot's: a shot-extended moment would
    otherwise show mostly frames the detector never fired on."""
    a, b = int(moment["start_frame"]), int(moment["end_frame"])
    inside = [(f, p) for f, p in (sampled or []) if a <= f < b]
    if not inside:
        near = nearest_sampled((a + b) // 2, sampled)
        return [near] if near else []
    if len(inside) <= count:
        return inside
    step = (len(inside) - 1) / float(count - 1) if count > 1 else 1
    picked, seen = [], set()
    for i in range(count):
        item = inside[int(round(i * step))]
        if item[0] not in seen:
            seen.add(item[0])
            picked.append(item)
    return picked


def box_in_frame(box, width, height, active=None):
    """PURE. One active-area box as (x, y, w, h) FRACTIONS OF THE WHOLE EXTRACTED FRAME.

    Boxes in the segment map are normalised to the ACTIVE PICTURE AREA while every extracted JPEG is
    the whole letterboxed frame, so anything that draws on one or cuts one out has to make this
    conversion. It is a function rather than four lines repeated twice because two callers now have to
    agree EXACTLY: the red outline a review card draws, and the crop the adjudication MCP cuts. If
    they disagreed the crop would cut part of the outlined region away, and whoever judged the crop
    would be judging a region they could not see — with no way to tell from the picture."""
    x, y, w, h = box
    if active:
        aw, ah, ax, ay = active
    else:
        aw, ah, ax, ay = width, height, 0, 0
    sw = float(width or aw or 1)
    sh = float(height or ah or 1)
    return ((ax + x * aw) / sw, (ay + y * ah) / sh, (w * aw) / sw, (h * ah) / sh)


def crop_window(boxes, width, height, active=None, margin=CROP_MARGIN):
    """PURE. (x, y, w, h) frame fractions: the union of `boxes`, grown by `margin`, clamped to the frame.

    None when there are no boxes — a language moment has none, and cropping "nothing" to a default
    region would show a confident picture of the wrong part of the frame.

    Grown by a fraction of the LARGER side on every side, so a wide thin box does not end up with a
    sliver of vertical context: the thing being judged is a person, and a person is taller than the box
    around any one part of them."""
    fr = [box_in_frame(b, width, height, active) for b in (boxes or []) if b]
    if not fr:
        return None
    x0 = min(b[0] for b in fr)
    y0 = min(b[1] for b in fr)
    x1 = max(b[0] + b[2] for b in fr)
    y1 = max(b[1] + b[3] for b in fr)
    pad = float(margin) * max(x1 - x0, y1 - y0)
    x0, y0 = max(0.0, x0 - pad), max(0.0, y0 - pad)
    x1, y1 = min(1.0, x1 + pad), min(1.0, y1 + pad)
    return (x0, y0, max(0.0, x1 - x0), max(0.0, y1 - y0))


def build_crop_command(ffmpeg, src_jpeg, out_jpeg, window, quality=3):
    """PURE. Cut one window out of an already-extracted JPEG. argv only, nothing runs here.

    The geometry is emitted as iw/ih EXPRESSIONS for the same reason build_drawbox_filter does: the
    only thing this is ever applied to is an extracted review JPEG whose pixel size depends on the
    extraction settings, and absolute pixels from the source's 3840 would land off the canvas. The
    fractions are clamped in Python rather than with min()/max() inside the filter string, because a
    comma inside an ffmpeg filter argument has to be escaped and an unescaped one silently becomes a
    second filter."""
    x, y, w, h = window
    vf = "crop=iw*%.6f:ih*%.6f:iw*%.6f:ih*%.6f" % (w, h, x, y)
    return [ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", src_jpeg,
            "-vf", vf, "-frames:v", "1", "-q:v", str(int(quality)), out_jpeg]


def build_drawbox_filter(boxes, width, height, active=None, thickness=BOX_THICKNESS):
    """PURE. An ffmpeg filter drawing each normalised box as an OUTLINE for review.

    Outlined, not filled: the review card has to show what is UNDER the proposed mask so Adam can
    judge whether the box is in the right place and big enough. The filled version is what Pass 2
    renders; seeing a solid black rectangle at review time would tell him nothing.

    `active` is the active picture area (w, h, x, y) in SOURCE pixels and `width`/`height` are the
    source's own dimensions — boxes are normalised to the active area, not to the full frame, so a
    letterboxed film maps correctly.

    THE GEOMETRY IS EMITTED RELATIVE TO THE INPUT, as `iw`/`ih` expressions, and that is the whole
    point. It used to emit absolute SOURCE pixels — x=1900 on a 3840-wide frame — while the only
    thing this filter is ever applied to is an already-extracted 640x360 JPEG. Every review box
    therefore landed off the canvas or crushed into the corner, on every film, which is invisible in
    a unit test asserting on the argv and obvious the moment a card is looked at. Expressing the box
    as a fraction of whatever the filter is actually drawing on makes the canvas size irrelevant and
    the class of bug unrepeatable."""
    if not boxes:
        return None
    parts = []
    for box in boxes:
        fx, fy, fw, fh = box_in_frame(box, width, height, active)
        parts.append(r"drawbox=x=iw*%.6f:y=ih*%.6f:w=max(1\,iw*%.6f):h=max(1\,ih*%.6f):"
                     r"color=red@0.9:t=%d" % (fx, fy, fw, fh, thickness))
    return ",".join(parts)


def build_annotate_command(ffmpeg, src_jpeg, out_jpeg, vf):
    """PURE. Draw boxes onto one already-extracted JPEG."""
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", src_jpeg]
    if vf:
        cmd += ["-vf", vf]
    return cmd + ["-frames:v", "1", "-q:v", "3", out_jpeg]


def build_preview_command(ffmpeg, proxy, out_mp4, start_s, duration_s, height=360):
    """PURE. Cut a preview clip from the PROXY, never from the source.

    Re-encoded rather than stream-copied: a copy can only cut on a keyframe, which at proxy GOP
    sizes would drift the start by up to a second and show the wrong moment. The proxy is already
    480p SDR so this is cheap."""
    return [ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-y",
            "-ss", "%.3f" % max(0.0, start_s), "-i", proxy,
            "-t", "%.3f" % max(0.1, duration_s),
            "-vf", "scale=-2:%d" % height,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
            # STEREO, always. The proxy's audio can be a 6-channel AAC with an `unknown` layout, and
            # the native aac encoder refuses that outright ("Unsupported channel layout \"6
            # channels\"") — which made EVERY preview clip on the first real film 0 bytes. A review
            # clip has no use for 5.1 anyway.
            "-ac", "2", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", out_mp4]


def preview_span(moment, rate, pre=PREVIEW_PRE_S, post=PREVIEW_POST_S):
    """PURE. (start_seconds, duration_seconds) for a moment's preview, with pre/post roll."""
    a = timing.frames_to_seconds(moment["start_frame"], rate)
    b = timing.frames_to_seconds(moment["end_frame"], rate)
    if a is None or b is None:
        return None
    start = max(0.0, a - pre)
    return (start, (b + post) - start)


def build_moment_assets(moment, sampled, out_dir, rate, proxy=None, active=None,
                        frame_size=None, ffmpeg=FFMPEG, count=FILMSTRIP_FRAMES, run=True):
    """Write a moment's assets and return the dict that goes in the segment map.

    `run=False` builds the plan without touching ffmpeg, which is what the tests use."""
    if run:
        os.makedirs(out_dir, exist_ok=True)   # a dry-run plan must touch nothing
    mid = moment["id"]
    strip = filmstrip_frames(moment, sampled, count)
    rep = nearest_sampled(moment.get("peak_frame", moment["start_frame"]), sampled)

    width, height = frame_size or (0, 0)
    vf = build_drawbox_filter(moment.get("coarse_boxes") or [], width, height, active) \
        if (width and height) else None

    assets = {"representative": None, "filmstrip": [], "preview": None}
    commands = []

    if rep:
        dst = os.path.join(out_dir, "%s_rep.jpg" % mid)
        commands.append(build_annotate_command(ffmpeg, rep[1], dst, vf))
        assets["representative"] = dst
    for i, (_f, path) in enumerate(strip):
        dst = os.path.join(out_dir, "%s_strip_%02d.jpg" % (mid, i))
        commands.append(build_annotate_command(ffmpeg, path, dst, vf))
        assets["filmstrip"].append(dst)
    if proxy and os.path.exists(proxy):
        span = preview_span(moment, rate)
        if span:
            dst = os.path.join(out_dir, "%s_preview.mp4" % mid)
            commands.append(build_preview_command(ffmpeg, proxy, dst, span[0], span[1]))
            assets["preview"] = dst

    if run:
        # AN ASSET IS RECORDED ONLY IF IT EXISTS. The paths used to be written into the map before
        # ffmpeg ran and kept whatever its exit code was, so a stage that failed for every moment in
        # the film still produced a full-looking `review_assets` block pointing at 0-byte files — and
        # the review UI has no way to tell that from a picture it simply cannot draw.
        failed = []
        for cmd in commands:
            try:
                r = subprocess.run(cmd, capture_output=True, timeout=120)
                rc = r.returncode
            except (subprocess.SubprocessError, OSError):
                rc = -1
            out = cmd[-1]
            if rc != 0 or not os.path.exists(out) or os.path.getsize(out) == 0:
                failed.append(out)
                if os.path.exists(out):
                    os.unlink(out)
        if failed:
            bad = set(failed)
            if assets.get("representative") in bad:
                assets["representative"] = None
            if assets.get("preview") in bad:
                assets["preview"] = None
            assets["filmstrip"] = [p for p in assets["filmstrip"] if p not in bad]
            assets["failed"] = len(failed)
    return assets, commands
