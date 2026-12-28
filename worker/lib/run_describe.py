"""Worker entry point: say in one sentence what is happening in a few frames of a film.

Same seam as the other workers: files on disk plus line markers on stdout.
Markers: PROGRESS <n>/<total>, DESCRIPTIONS <path>, ERR <reason>.

WHY (user, 2026-12-27: "add a recognition ai that puts text on the black frames explaining
what's going on, just a small model that's barely an ai"). The engine blacks a scene out and
says why; this says what is behind the black, from a few small frames of the scene and the
reason it was filtered (engine/describe.py builds the question and screens the answer; nothing
here decides what may reach a frame).

THE MODEL IS A FOLDER IN THE REPO (worker/describer, user-dictated the same day: "have the model
itself in the repo, so it's a part of expurgate") and is opened with local_files_only: this
worker never reaches the network. Which model it is, is the folder's business, not this
file's: anything transformers opens as an image-text-to-text model with a chat template runs
here unchanged (user, the same day: "the model can be big enough for that machine").

Input (--spec): {"model": folder, "max_new_tokens": n, "items": [{"id",
"images": [path, ...], "question": text}]}. Output (--out): {"schema", "model", "device",
"results": [{"id", "text"}]}. An item whose pictures cannot be opened is left out, not failed:
one unreadable frame must not cost a film every other line.
"""

import argparse
import json
import os
import sys

SCHEMA = 1

MAX_NEW_TOKENS = 64


def pick_device(cuda, mps):
    """PURE. Where the model runs: a graphics card, Apple's, else the processor."""
    if cuda:
        return "cuda"
    if mps:
        return "mps"
    return "cpu"


def answer_only(text):
    """PURE. The model's own words. A chat template gives back the whole exchange on some
    versions; everything up to the last "Assistant:" is the question."""
    text = (text or "").strip()
    mark = text.rfind("Assistant:")
    if mark >= 0:
        text = text[mark + len("Assistant:"):]
    return " ".join(text.split())


def pick_dtype(device):
    """PURE. The name of the number format the weights are held in. Half the size on a graphics
    chip (a 2-billion-weight model is 4 GB instead of 8); a processor has no fast half floats."""
    return {"cuda": "bfloat16", "mps": "float16"}.get(device, "float32")


def load(model_dir, device):
    import torch
    from transformers import AutoModelForImageTextToText, AutoProcessor
    processor = AutoProcessor.from_pretrained(model_dir, local_files_only=True)
    model = AutoModelForImageTextToText.from_pretrained(
        model_dir, local_files_only=True, dtype=getattr(torch, pick_dtype(device)))
    return processor, model.to(device).eval()


def describe(processor, model, device, images, question, max_new_tokens):
    import torch
    content = ([{"type": "image", "image": im} for im in images]
               + [{"type": "text", "text": question}])
    inputs = processor.apply_chat_template(
        [{"role": "user", "content": content}], tokenize=True, add_generation_prompt=True,
        return_dict=True, return_tensors="pt").to(device)
    with torch.no_grad():
        ids = model.generate(**inputs, max_new_tokens=int(max_new_tokens), do_sample=False)
    new = ids[:, inputs["input_ids"].shape[1]:]
    return answer_only(processor.batch_decode(new, skip_special_tokens=True)[0])


def main(argv=None):
    ap = argparse.ArgumentParser(description="Expurgate describing worker")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--device", default=None, help="cuda | mps | cpu (default: the best there is)")
    a = ap.parse_args(argv)
    try:
        with open(a.spec) as f:
            spec = json.load(f)
    except (OSError, ValueError) as e:
        print("ERR describe spec unreadable: %s" % e, flush=True)
        return 1
    model_dir = spec.get("model") or ""
    if not os.path.isdir(model_dir):
        print("ERR no describing model at %s" % model_dir, flush=True)
        return 1
    items = [i for i in spec.get("items") or [] if i.get("images") and i.get("question")]
    try:
        import torch
        from PIL import Image
        device = a.device or pick_device(torch.cuda.is_available(),
                                         torch.backends.mps.is_available())
        try:
            processor, model = load(model_dir, device)
        except RuntimeError as e:
            # A graphics card another program has filled (the Ally's local AI holds most of
            # its 16 GB while a chat is open) is not a reason to describe nothing.
            if device == "cpu":
                raise
            print("NOTE %s could not take the model (%s); using the processor" % (
                device, str(e)[:120]), flush=True)
            device = "cpu"
            processor, model = load(model_dir, device)
    except Exception as e:  # noqa: BLE001 — whatever stops the model loading is the report
        print("ERR could not load the describing model: %s" % str(e)[:300], flush=True)
        return 1
    results = []
    total = len(items)
    print("PROGRESS 0/%d" % total, flush=True)
    for n, item in enumerate(items, 1):
        try:
            images = [Image.open(p).convert("RGB") for p in item["images"]]
        except (OSError, ValueError):
            print("PROGRESS %d/%d" % (n, total), flush=True)
            continue
        try:
            text = describe(processor, model, device, images, item["question"],
                            spec.get("max_new_tokens") or MAX_NEW_TOKENS)
        except Exception as e:  # noqa: BLE001 — a model that fails mid-film fails the job
            print("ERR the describing model failed on %s: %s" % (item.get("id"), str(e)[:300]),
                  flush=True)
            return 1
        results.append({"id": item.get("id"), "text": text})
        print("PROGRESS %d/%d" % (n, total), flush=True)
    part = a.out + ".part"
    with open(part, "w") as f:
        json.dump({"schema": SCHEMA, "model": os.path.basename(os.path.normpath(model_dir)),
                   "device": device, "results": results}, f)
    os.replace(part, a.out)
    print("DESCRIPTIONS %s" % a.out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
