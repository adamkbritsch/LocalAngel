"""Apple Vision person detection, pose and instance masks. Runs in the worker venv via PyObjC.

This is the fix for background and out-of-focus nudity, because that failure was RESOLUTION, not
capability: NudeNet's square letterbox to 640 downscales a 4K frame ~6x, so a background figure
becomes a handful of pixels. Vision finds people at native resolution for free (Neural Engine, no
licence question), and NudeNet then runs on each person CROP where the subject fills the input.

Verified 2026-09-22 on macOS 26.5.1: all three requests work from an ad-hoc-signed, non-GUI python
subprocess with no NSApplication and even with the environment stripped (`env -i`). Detection runs
in-process — no XPC helper and no WindowServer contact. So no Swift helper binary is needed.

THE SILENT BUG THIS MODULE EXISTS TO PREVENT: `upperBodyOnly` defaults to **YES**. Apple's own
header says so ("The default is YES, meaning the request is setup to detect upper body only") and
the PyObjC getter agrees. An upper-body box is the wrong crop for NudeNet, whose labels span the
whole body — buttocks, genitalia and feet all fall outside it. Nothing here ever relies on the
default.
"""

import Quartz
import Vision
from Foundation import NSData, NSURL

# VNGeneratePersonInstanceMaskRequest returns at most FOUR instances. Measured: a 3x3 grid of people
# yields 4, and so does a 4x4. The header declares no constant for it, so it is easy to assume
# unlimited and silently lose people in a crowd scene.
MASK_INSTANCE_CAP = 4

# Vision's own rectangle confidences on ordinary footage ran min 0.552 / median 0.669 / max 0.874
# over 137 detections, so a floor much above 0.5 would start discarding real people.
MIN_PERSON_CONFIDENCE = 0.30

# Torso is derived from these four joints. Values are the internal strings behind the public
# VNHumanBodyPoseObservationJointName* constants.
TORSO_JOINTS = ("left_shoulder_1_joint", "right_shoulder_1_joint",
                "left_upLeg_joint", "right_upLeg_joint")
MIN_JOINT_CONFIDENCE = 0.10


def cgimage_from_file(path):
    src = Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(path), None)
    return Quartz.CGImageSourceCreateImageAtIndex(src, 0, None) if src else None


def cgimage_from_bytes(data):
    src = Quartz.CGImageSourceCreateWithData(
        NSData.dataWithBytes_length_(data, len(data)), None)
    return Quartz.CGImageSourceCreateImageAtIndex(src, 0, None) if src else None


def _flip(bb):
    """PURE. Vision's normalised BOTTOM-LEFT rect -> normalised TOP-LEFT (x, y, w, h).

    Vision's y is the box's BOTTOM edge measured upward from the image bottom, so the top edge is
    1 - y - height. Verified against Apple's own VNImageRectForNormalizedRect to under 0.01 px —
    and note that helper does NOT flip for you, it returns pixel coords still in bottom-left origin,
    which is exactly the trap that makes this look like it works while masking the wrong region.

    The result is CLAMPED to the unit square. Vision extrapolates a person past the frame edge when
    they are cut off by it — live-caught 2026-09-23, real detections came back with height 1.281 and
    1.279 on a subject standing out of frame at the bottom. A normalised box is a mask rectangle
    downstream, so letting one escape [0, 1] would place mask geometry outside the picture."""
    x0 = max(0.0, min(1.0, float(bb.origin.x)))
    x1 = max(0.0, min(1.0, float(bb.origin.x) + float(bb.size.width)))
    h = float(bb.size.height)
    y0 = max(0.0, min(1.0, 1.0 - float(bb.origin.y) - h))
    y1 = max(0.0, min(1.0, 1.0 - float(bb.origin.y)))
    return (x0, y0, max(0.0, x1 - x0), max(0.0, y1 - y0))


def _perform(request, cgimg):
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cgimg, None)
    ok, err = handler.performRequests_error_([request], None)
    if not ok:
        raise RuntimeError("Vision request failed: %s" %
                           (err.localizedDescription() if err else "unknown"))
    return handler


def detect_people(cgimg, min_confidence=MIN_PERSON_CONFIDENCE):
    """[(x, y, w, h, confidence)] normalised TOP-LEFT, one per person.

    Measured throughput including JPEG decode from disk: 78 fps at 640x360, 57 fps at 3840x2160 —
    cheap enough to run on every sampled frame."""
    req = Vision.VNDetectHumanRectanglesRequest.alloc().init()
    req.setUpperBodyOnly_(False)          # never trust the default; see the module docstring
    _perform(req, cgimg)
    out = []
    for obs in (req.results() or []):     # results() is None, not [], when nothing is found
        conf = float(obs.confidence())
        if conf < min_confidence:
            continue
        x, y, w, h = _flip(obs.boundingBox())
        out.append((x, y, w, h, conf))
    return out


# Faces are CUT OUT of every body cover (user-dictated 2026-10-06: "the face takes priority, and gets
# cut out so it's not covered"), so a missed face is a covered face. The floor stays low for that.
MIN_FACE_CONFIDENCE = 0.30


def detect_faces(cgimg, min_confidence=MIN_FACE_CONFIDENCE):
    """[(x, y, w, h, confidence)] normalised TOP-LEFT, one per face, clamped like every Vision box.

    Vision's face rectangle runs from brow to chin and ear to ear — the region a cover must leave
    visible. Cheap: the same in-process request family as detect_people."""
    req = Vision.VNDetectFaceRectanglesRequest.alloc().init()
    _perform(req, cgimg)
    out = []
    for obs in (req.results() or []):
        conf = float(obs.confidence())
        if conf < min_confidence:
            continue
        x, y, w, h = _flip(obs.boundingBox())
        out.append((x, y, w, h, conf))
    return out


def torso_boxes(cgimg, min_joint_confidence=MIN_JOINT_CONFIDENCE):
    """[(x, y, w, h)] normalised TOP-LEFT torso regions from pose landmarks.

    The geometric fallback for when NudeNet finds nothing on a blurred body but Vision still knows
    a person is there and where their shoulders and hips are. 19 joints are available; only the four
    that bound the torso are used, and a person missing any of them is skipped rather than guessed at.
    Measured ~110 fps at 640x360 — cheaper than the rectangle request."""
    req = Vision.VNDetectHumanBodyPoseRequest.alloc().init()
    _perform(req, cgimg)
    out = []
    for obs in (req.results() or []):
        pts, _err = obs.recognizedPointsForJointsGroupName_error_(
            Vision.VNHumanBodyPoseObservationJointsGroupNameAll, None)
        pts = pts or {}
        if not all(k in pts and pts[k].confidence() > min_joint_confidence for k in TORSO_JOINTS):
            continue
        xs = [float(pts[k].location().x) for k in TORSO_JOINTS]
        ys = [float(pts[k].location().y) for k in TORSO_JOINTS]
        x0, x1 = min(xs), max(xs)
        # location() is bottom-left like boundingBox(), so the same flip applies.
        y0 = 1.0 - max(ys)
        y1 = 1.0 - min(ys)
        out.append((max(0.0, x0), max(0.0, y0), x1 - x0, y1 - y0))
    return out


def person_count(cgimg):
    """How many people Vision sees. Cheap gate for "is there anyone here at all"."""
    return len(detect_people(cgimg))


def crop_pixels(box, width, height, pad=0.0):
    """PURE. Normalised TOP-LEFT box -> integer (x0, y0, x1, y1) pixel crop, clamped to the image.

    `pad` grows the crop by a fraction of the box per side. A person crop wants a little slack: the
    rectangle is tight on the body and NudeNet's own letterbox will pad to square anyway, so a crop
    that clips a shoulder costs recall for nothing."""
    x, y, w, h = box[:4]
    dx, dy = w * pad, h * pad
    x0 = int(max(0.0, (x - dx)) * width)
    y0 = int(max(0.0, (y - dy)) * height)
    x1 = int(round(min(1.0, x + w + dx) * width))
    y1 = int(round(min(1.0, y + h + dy) * height))
    # A degenerate crop would make cv2 return an empty array and NudeNet raise deep inside blobFromImage.
    if x1 <= x0:
        x1 = min(width, x0 + 1)
    if y1 <= y0:
        y1 = min(height, y0 + 1)
    return (x0, y0, x1, y1)
