"""NudeNet 640m inference, with the postprocessing a content filter actually needs.

WHY THIS DOES NOT CROP TO PEOPLE. The plan committed to running the detector on Vision person
crops at native resolution, on the theory that a background subject is missed because the square
letterbox downscales it. The theory is CORRECT — recall is a clean monotone function of subject
height in MODEL-INPUT pixels: reliable above ~32 px, coin-flip at ~21 px, dead below 12 px, so at
640 on a 4K frame (a 6x downscale) anything under ~192 px of real height is degraded and anything
under ~72 px is invisible. Feeding the same pixels in a 640x640 window instead of the whole frame
took recall from 0/13 to 13/13 on subjects 65-95 px tall.

Measured 2026-09-23, three findings killed it for Pass 1 anyway:

  1. NOTHING CAN PROPOSE THE CROP where it pays. Vision returns 0 humans at 70 px subject height
     and 0 humans / 0 faces at 35 px — exactly the band where the crop wins. Seeding from a
     whole-frame 640m pass is worse. Both winning crop conditions were centred on GROUND TRUTH;
     they are oracles, and the oracle is the whole problem.
  2. A TIGHT CROP LOSES detections the whole frame already gets: the 3x-expanded person box scored
     FACE_MALE 0/21, FEMALE_BREAST_COVERED 0/14, FEET_COVERED 0/7 against whole-frame's 5/21, 4/14,
     1/7. Those labels need body context the crop cuts away.
  3. A CROP COSTS FULL PRICE. 95% of per-frame cost is the fixed forward pass, so N crops cost N x
     a whole frame with no volume discount.

So Pass 1 runs WHOLE FRAMES at a higher inference resolution, which is the cheaper lever and
applies everywhere rather than only where a proposer happened to look. And it is effectively free:
Pass 1 is EXTRACTION-bound (27.4 min/film) not inference-bound (10.1 min at 640, 21.6 at 960), so
960 hides entirely under extraction. The crop idea belongs in Pass 2, as an escalation on the small
set of moments Pass 1 already flagged — there the proposer problem is gone because Pass 1 has
said where to look.
"""

import os
import sys

import cv2
import numpy as np

from quiet_ort import onnxruntime as ort    # its telemetry off: quiet_ort.py says why

MODEL = os.path.expanduser("~/discretion/worker/models/640m.onnx")

# The model was exported at 640, but its input spatial dims are dynamic. 960 is 1.5x the linear
# resolution, dropping the reliable-detection floor from ~192 px to ~128 px of real height in a 4K
# frame, and it costs nothing in wall clock because extraction is the binding stage.
INFERENCE_RESOLUTION = 960

# THE ONE-LINE CONSEQUENCE. Omitting these options is 2.2x slower at 640 and a HARD FAILURE at 960
# and 1280 ("Error in building plan"). One agent built its entire anti-resolution argument on that
# failure without realising it had simply left the options off.
COREML_OPTIONS = {"ModelFormat": "MLProgram", "MLComputeUnits": "ALL"}

# nudenet's own constants, kept for the equivalence check.
NUDENET_CONF_FLOOR = 0.2
NUDENET_NMS_SCORE = 0.25
NUDENET_NMS_IOU = 0.45


def make_session(model=MODEL, coreml=True, log_severity=3):
    """An onnxruntime session on CoreML, verified to take the graph.

    Measured: CoreML MLProgram puts 349 of 382 nodes into 6 partitions — no partition thrash — and
    returns BIT-IDENTICAL results to the CPU provider (16/16 exact class and integer-box agreement).
    So this is a pure speed win with no accuracy question.

    Note on the six E5RT "unbounded dimension" exceptions CoreML prints at session init: they are
    noise from the model's dynamic input shape, not failures, and ORT's log_severity does NOT
    silence them — verified, they still reach stderr at severity 3, because they come from the
    CoreML framework rather than from ORT's logger. Ignore them; a fixed-shape re-export would
    remove them properly."""
    # COREML IS MACONLY (2026-12-26, the Ally move). Ask for it only where it exists: on Linux the
    # EP simply is not registered, ORT drops it from the provider list, and the guard below read
    # that as a refusal and killed a 40-minute scan at its last stage. CPU is the only door here,
    # so the ~5x tax is a fact of Linux, not an error.
    if coreml and sys.platform != "darwin":
        coreml = False
    so = ort.SessionOptions()
    so.log_severity_level = log_severity
    providers = ([("CoreMLExecutionProvider", COREML_OPTIONS), "CPUExecutionProvider"]
                 if coreml else ["CPUExecutionProvider"])
    sess = ort.InferenceSession(model, so, providers=providers)
    got = sess.get_providers()
    if coreml and got and got[0] != "CoreMLExecutionProvider":
        # Falling back silently would cost ~5x and nobody would notice until a batch ran overnight.
        raise RuntimeError("CoreML EP did not take the graph; got %s" % got)
    return sess


def attach_session(detector, sess):
    """Swap a session into a live NudeDetector.

    nudenet's `providers` constructor argument is DEAD CODE — the line passing it to onnxruntime is
    commented out in the shipped source, so a NudeDetector always runs on whatever ORT picks by
    default, which on this machine is CPU only. The class only ever touches onnx_session,
    input_name and input_width/height, so replacing them in place is safe and needs no fork."""
    detector.onnx_session = sess
    detector.input_name = sess.get_inputs()[0].name
    return detector


def letterbox(bgr, size):
    """PURE-ish. nudenet's exact preprocessing: pad to a square on the BOTTOM and RIGHT only, then
    resize to `size`.

    Padding only bottom/right is why detections need no origin correction — the box coordinates come
    back already relative to the original image's top-left."""
    h, w = bgr.shape[:2]
    m = max(h, w)
    if m != h or m != w:
        bgr = cv2.copyMakeBorder(bgr, 0, m - h, 0, m - w, cv2.BORDER_CONSTANT, value=(0, 0, 0))
    blob = cv2.dnn.blobFromImage(bgr, 1 / 255.0, (size, size), (0, 0, 0), swapRB=True, crop=False)
    return blob, m / float(size)


def suppress_exclusive(results, exclusive_group, iou_threshold=0.75):
    """PURE. Drop the weaker of two mutually exclusive labels describing the same region.

    Per-class NMS cannot see across classes, so it happily returns FACE_FEMALE and FACE_MALE on the
    IDENTICAL box — live-caught 2026-09-23 at box (128,86,70,70). Downstream that is two moments for
    one subject, and one decision would silently not cover the other.

    Keeps the higher-scoring label, i.e. trusts the model about which state it believes. The
    alternative — always keeping the more severe label of an exposed/covered pair — would bias
    toward over-masking, but it would also mask a great many clothed people, so it is not the
    default."""
    keep = [True] * len(results)
    for i, a in enumerate(results):
        if not keep[i]:
            continue
        peers = exclusive_group(a["class"])
        if not peers:
            continue
        for j, b in enumerate(results):
            if j <= i or not keep[j] or b["class"] == a["class"]:
                continue
            if b["class"] not in peers:
                continue
            if _box_iou(a["box"], b["box"]) < iou_threshold:
                continue
            if b["score"] > a["score"]:
                keep[i] = False
                break
            keep[j] = False
    return [r for r, k in zip(results, keep) if k]


def _box_iou(a, b):
    """PURE. IoU of two [x, y, w, h] pixel boxes."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    union = aw * ah + bw * bh - inter
    return (inter / float(union)) if union > 0 else 0.0


def decode(output, scale, orig_w, orig_h, labels, score_floor, nms_iou=NUDENET_NMS_IOU,
           exclusive_group=None):
    """PURE. Raw (1, 4+nc, anchors) YOLO output -> [{'class','score','box'}] with PER-CLASS
    thresholds and PER-CLASS NMS.

    Two departures from nudenet, both deliberate:

    Per-class score floors. nudenet applies one 0.2 floor and one 0.25 NMS threshold to all 18
    classes. That is backwards for a filter: recall matters enormously on the handful of labels that
    count, and a false positive there costs one keystroke, while the anatomical labels should
    produce almost nothing.

    Per-class NMS. nudenet pools every class into ONE cv2.dnn.NMSBoxes call, so a FACE box can
    suppress a co-located detection we care about. Note the honest caveat: on ordinary footage the
    detections this rescues are overwhelmingly FACE_MALE and FACE_FEMALE suppressing each other on
    the SAME face at IoU 0.92-0.99 — the model emitting two mutually exclusive gender labels — which
    is not obviously a gain. It matters for the case it was built for: a face overlapping a body
    label that actually needs masking.

    Vectorised rather than looping the anchor rows. nudenet's pure-Python loop costs ~10 ms/frame;
    this is ~0.25 ms. Against a CPU budget that was 4% and ignorable, but against the CoreML budget
    of ~44 ms it is 23%."""
    out = np.asarray(output[0], dtype=np.float64)   # float64 to match nudenet's scalar math exactly;
    if out.ndim == 3:                               # in float32 the int() truncation drifts by 1 px
        out = out[0]
    preds = out.T                                   # (anchors, 4+nc)
    boxes_xywh = preds[:, :4]
    scores_all = preds[:, 4:]
    class_ids = scores_all.argmax(axis=1)
    scores = scores_all.max(axis=1)

    floors = np.array([score_floor(labels[i]) for i in range(scores_all.shape[1])], dtype=np.float32)
    keep = scores >= floors[class_ids]
    if not keep.any():
        return []
    boxes_xywh = boxes_xywh[keep]
    class_ids = class_ids[keep]
    scores = scores[keep]

    # centre -> top-left, then back to original-image pixels via the letterbox scale.
    x = (boxes_xywh[:, 0] - boxes_xywh[:, 2] / 2.0) * scale
    y = (boxes_xywh[:, 1] - boxes_xywh[:, 3] / 2.0) * scale
    w = boxes_xywh[:, 2] * scale
    h = boxes_xywh[:, 3] * scale
    x = np.clip(x, 0, orig_w)
    y = np.clip(y, 0, orig_h)
    w = np.minimum(w, orig_w - x)
    h = np.minimum(h, orig_h - y)

    results = []
    for cid in np.unique(class_ids):
        sel = class_ids == cid
        rects = np.stack([x[sel], y[sel], w[sel], h[sel]], axis=1).tolist()
        confs = scores[sel].astype(float).tolist()
        idxs = cv2.dnn.NMSBoxes(rects, confs, float(floors[cid]), nms_iou)
        for i in np.array(idxs).flatten().tolist() if len(idxs) else []:
            bx, by, bw, bh = rects[int(i)]
            results.append({"class": labels[int(cid)], "score": float(confs[int(i)]),
                            "box": [int(bx), int(by), int(bw), int(bh)]})
    if exclusive_group is not None:
        results = suppress_exclusive(results, exclusive_group)
    return results


def detect(sess, bgr, labels, score_floor, size=INFERENCE_RESOLUTION, exclusive_group=None):
    """Whole-frame detection. Returns [{'class','score','box'}] in ORIGINAL image pixels."""
    if bgr is None or bgr.size == 0:
        return []
    h, w = bgr.shape[:2]
    blob, scale = letterbox(bgr, size)
    name = sess.get_inputs()[0].name
    out = sess.run(None, {name: blob})
    return decode(out, scale, w, h, labels, score_floor, exclusive_group=exclusive_group)


def detect_file(sess, path, labels, score_floor, size=INFERENCE_RESOLUTION):
    return detect(sess, cv2.imread(path), labels, score_floor, size)
