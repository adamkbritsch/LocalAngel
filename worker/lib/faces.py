"""Face identity: detect, ALIGN, embed. The alignment is not a refinement — it is the feature.

MEASURED 2026-09-23, on 157 native-resolution frames of a film matched against its own Plex cast and
against a foreign film's cast as a control:

    embedding                       own cast          foreign control
    Vision feature print            0.535 mean        0.455 mean      <- not identity at all
    ArcFace, unaligned crops        0.236 mean        0.189 mean      <- barely better
    ArcFace, 5-point aligned        0.511 mean        0.139 mean      <- 84% over 0.35 vs 0%

The first row is the important negative: Apple's generic image descriptor does NOT do face
recognition. It ranked two bit-part actors above the co-lead, and it produced an equally confident,
equally arbitrary distribution against a cast from a different film — because a generic descriptor
keys on hair, lighting and pose, and a few images sit centrally in the space and win by default.

The third row is the whole feature. Aligning the face to ArcFace's canonical five points before
embedding moved the mean from 0.236 to 0.511 and dropped the foreign control to 0.139 — from
unusable to a clean separation with nothing overlapping. Unaligned ArcFace looks like it is working
and is not, which is exactly the kind of result that ships.

macOS HAS NO FACE IDENTITY API. Vision offers detection, landmarks, capture quality and pose, and
nothing that identifies anybody — checked against the installed SDK headers. So Vision supplies the
landmarks and ArcFace supplies the identity: LResNet100E-IR from the ONNX Model Zoo, Apache-2.0 with
an SPDX identifier in its own README, 99.77% on LFW.
"""

import cv2
import numpy as np
import Vision
from Foundation import NSURL

# ArcFace's canonical five points at 112x112: left eye, right eye, nose, mouth left, mouth right.
TEMPLATE = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
                     [41.5493, 92.3655], [70.7299, 92.2041]], dtype=np.float32)
CHIP = 112

# A face smaller than this carries too little to identify, and a confident answer from one would be
# worse than no answer.
MIN_FACE_PX = 48


def landmark_observations(path):
    """Vision face observations WITH landmarks, or []."""
    handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(
        NSURL.fileURLWithPath_(path), {})
    req = Vision.VNDetectFaceLandmarksRequest.alloc().init()
    ok, _err = handler.performRequests_error_([req], None)
    return list(req.results() or []) if ok else []


def five_points(obs, width, height):
    """PURE-ish. The five alignment points in IMAGE pixels, or None.

    Two coordinate conversions, both easy to get silently wrong: Vision's origin is BOTTOM-left where
    an image's is top-left, and landmark coordinates are normalised WITHIN THE FACE BOX rather than
    within the frame. Getting either wrong produces a plausible-looking chip of the wrong part of the
    picture, and an embedding of it that is confidently somebody else."""
    lm = obs.landmarks()
    if lm is None:
        return None

    def centre(region):
        if region is None:
            return None
        pts = region.normalizedPoints()
        n = region.pointCount()
        if not n:
            return None
        return (float(np.mean([pts[i].x for i in range(n)])),
                float(np.mean([pts[i].y for i in range(n)])))

    def extremes(region):
        if region is None:
            return None, None
        pts = region.normalizedPoints()
        n = region.pointCount()
        if n < 2:
            return None, None
        ordered = sorted(((pts[i].x, pts[i].y) for i in range(n)), key=lambda t: t[0])
        return ordered[0], ordered[-1]

    left_eye, right_eye = centre(lm.leftEye()), centre(lm.rightEye())
    nose = centre(lm.nose())
    mouth_l, mouth_r = extremes(lm.outerLips())
    if not all([left_eye, right_eye, nose, mouth_l, mouth_r]):
        return None
    box = obs.boundingBox()

    def to_image(p):
        x = (box.origin.x + p[0] * box.size.width) * width
        y = (1.0 - (box.origin.y + p[1] * box.size.height)) * height
        return [x, y]

    return np.array([to_image(left_eye), to_image(right_eye), to_image(nose),
                     to_image(mouth_l), to_image(mouth_r)], dtype=np.float32)


def align(image, obs):
    """A 112x112 chip warped onto the canonical template, or None.

    A SIMILARITY transform — rotation, uniform scale and translation only. A full affine would shear
    the face to fit the template and embed the shear rather than the person."""
    h, w = image.shape[:2]
    box = obs.boundingBox()
    if box.size.height * h < MIN_FACE_PX or box.size.width * w < MIN_FACE_PX:
        return None
    pts = five_points(obs, w, h)
    if pts is None:
        return None
    m, _inliers = cv2.estimateAffinePartial2D(pts, TEMPLATE, method=cv2.LMEDS)
    if m is None:
        return None
    return cv2.warpAffine(image, m, (CHIP, CHIP), borderValue=0)


def face_boxes(path):
    """[(x, y, w, h)] normalised to the frame with a TOP-left origin, matching everything else here.

    Vision reports bottom-left; every box in this project is top-left, and mixing the two is how a
    mask ends up on the wrong half of the picture."""
    out = []
    for obs in landmark_observations(path):
        b = obs.boundingBox()
        out.append((float(b.origin.x), float(1.0 - b.origin.y - b.size.height),
                    float(b.size.width), float(b.size.height)))
    return out


def make_session(model_path, threads=6):
    from quiet_ort import onnxruntime as ort    # its telemetry off: quiet_ort.py says why
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = int(threads)
    s = ort.InferenceSession(model_path, sess_options=opts, providers=["CPUExecutionProvider"])
    names = [i.name for i in s.get_inputs()]
    if names != ["data"]:
        raise RuntimeError("unexpected ArcFace input signature %s — refusing to guess" % names)
    return s


def embed_chip(session, chip):
    """A unit-norm 512-vector. RGB, CHW, float32 — the ONNX Model Zoo's own convention."""
    x = cv2.cvtColor(chip, cv2.COLOR_BGR2RGB).astype(np.float32)
    x = np.transpose(x, (2, 0, 1))[None, ...]
    v = session.run(None, {"data": x})[0][0]
    n = float(np.linalg.norm(v))
    return (v / n) if n else v


def embed_image(session, path):
    """[(box_top_left, vector)] for every identifiable face in one image."""
    image = cv2.imread(path)
    if image is None:
        return []
    out = []
    h, w = image.shape[:2]
    for obs in landmark_observations(path):
        chip = align(image, obs)
        if chip is None:
            continue
        b = obs.boundingBox()
        box = (float(b.origin.x), float(1.0 - b.origin.y - b.size.height),
               float(b.size.width), float(b.size.height))
        out.append((box, embed_chip(session, chip)))
    return out
