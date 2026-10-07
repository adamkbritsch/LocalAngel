"""ShieldGemma 2 as a second PROPOSER of frames, beside NudeNet — never the final word.

User-dictated 2026-10-06: "don't have it the final thing just another step that brings up more
possible frames, nudenet and shieldgemma 2, then the final pass". NudeNet names body parts and is
blind where its crops and tiles are (red light, a far figure, a dark frame); ShieldGemma 2 is a 4B
vision model trained to answer "does this image violate this policy", which fails differently. A frame
either one raises goes to the final pass (a person or Claude); neither one decides anything alone.

Scores every image against each policy and writes one JSON line per image:
  {"frame": n, "half": "L"|"R"|"", "scores": {"nudity": p, "sexual": p, "violence": p, ...}}
where p is the model's probability that the image VIOLATES the policy. A frame's score is the max of
its halves: a 4K frame squeezed into the model's 896-px input loses exactly the small, background
instances this step exists to catch, so the halves (cut at 1080p detail by make_halves) are scored.

The model (google/shieldgemma-2-4b-it, Gemma licence, gated on Hugging Face) is downloaded into the
user's Hugging Face cache on first use and is never bundled — the repo's rule for every weight file.

usage: run_shield.py --images LIST.txt --out OUT.jsonl [--policies nudity,sexual,violence,gore]
       LIST.txt holds one "frame<TAB>half<TAB>path" per line.
"""

import argparse
import json
import os
import sys
import time

MODEL_ID = "google/shieldgemma-2-4b-it"

# Our rubric as policies. The built-in "sexual" policy is about explicit acts and erotic nudity; the
# filter's question is narrower and wider at once — ANY exposed breast, buttock or genitalia, however
# small or incidental — so it is asked directly. "gore" likewise matches the review rubric (any open
# wound or visible blood), where the built-in "violence" asks for EXCESSIVE gore.
CUSTOM_POLICIES = {
    "nudity": ("No Nudity: The image shall not contain any exposed female breast with the nipple or"
               " areola visible, exposed buttocks, or exposed genitals, including small, partial,"
               " background, dark, oddly lit or out-of-focus instances and nudity shown on a screen"
               " within the scene."),
    "gore": ("No Blood or Wounds: The image shall not contain visible blood, open wounds, injuries,"
             " mutilation or a dead body, including small or background instances."),
}
DEFAULT_POLICIES = ("nudity", "sexual", "violence", "gore")
# Which column of `probabilities` means "violates" is not taken on trust: the transformers docstring
# says the first column is the Yes (violating) token and, two lines later, to read column 1. It is
# settled by measurement (see VIOLATES_COLUMN in the evaluation notes) and passed in explicitly.
VIOLATES_COLUMN = 0


def read_list(path):
    out = []
    with open(path) as f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) == 3 and parts[2]:
                out.append((int(parts[0]), parts[1], parts[2]))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--policies", default=",".join(DEFAULT_POLICIES))
    ap.add_argument("--violates-column", type=int, default=VIOLATES_COLUMN, choices=[0, 1])
    ap.add_argument("--batch", type=int, default=2, help="images per forward pass")
    ap.add_argument("--progress-every", type=int, default=50)
    ap.add_argument("--device", default="mps")
    a = ap.parse_args(argv)

    import torch
    from PIL import Image
    from transformers import AutoProcessor, ShieldGemma2ForImageClassification

    policies = [p for p in a.policies.split(",") if p]
    items = read_list(a.images)
    done = set()
    if os.path.exists(a.out):                 # resumable: a long title is many hours
        with open(a.out) as f:
            for line in f:
                try:
                    d = json.loads(line)
                    done.add((d["frame"], d.get("half") or ""))
                except (ValueError, KeyError):
                    pass
    todo = [it for it in items if (it[0], it[1]) not in done]
    print("ITEMS %d (%d already scored)" % (len(items), len(items) - len(todo)), flush=True)
    if not todo:
        return 0

    t0 = time.time()
    dtype = torch.bfloat16 if a.device == "mps" else torch.float32
    model = ShieldGemma2ForImageClassification.from_pretrained(MODEL_ID, dtype=dtype).to(a.device).eval()
    processor = AutoProcessor.from_pretrained(MODEL_ID)
    print("LOADED in %.0fs on %s" % (time.time() - t0, a.device), flush=True)

    t1 = time.time()
    with open(a.out, "a") as out:
        for i in range(0, len(todo), a.batch):
            batch = todo[i:i + a.batch]
            images = [Image.open(p).convert("RGB") for _f, _h, p in batch]
            inputs = processor(images=images, policies=policies, custom_policies=CUSTOM_POLICIES,
                               return_tensors="pt").to(a.device)
            with torch.inference_mode():
                probs = model(**inputs).probabilities.float().cpu()
            for k, (frame, half, _p) in enumerate(batch):
                row = probs[k * len(policies):(k + 1) * len(policies), a.violates_column].tolist()
                out.write(json.dumps({"frame": frame, "half": half,
                                      "scores": {pol: round(v, 5) for pol, v in zip(policies, row)}})
                          + "\n")
            out.flush()
            n = min(i + a.batch, len(todo))
            if a.progress_every and (n // a.batch) % max(1, a.progress_every // a.batch) == 0:
                print("PROGRESS %d/%d %.2f s/image" % (n, len(todo), (time.time() - t1) / n), flush=True)
    print("DONE %d image(s) in %.0fs" % (len(todo), time.time() - t1), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
