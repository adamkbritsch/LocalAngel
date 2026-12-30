# The describing model

This folder IS the model that writes the "AI summaries": the one sentence under a black
screen's reason that says what is happening behind it (`engine/describe.py`,
`worker/lib/run_describe.py`). It is part of LocalAngel (user-dictated 2026-12-27: "have the
model itself in the repo, so it's a part of expurgate") and is opened with `local_files_only`,
so a render never reaches the network.

- Which model, which revision, and every file's size and checksum: `MODEL.json`.
- Licence: Apache-2.0, as its publisher states (see `MODEL.json` for the source).
- In git: the manifest and the small files (configuration, tokenizer, chat template).
- Not in git: the weights (`*.safetensors`, 8.9 GB). GitHub refuses any file over 100 MB.

A fresh checkout gets the weights once:

    cd ~/discretion/worker/lib && ../.venv/bin/python fetch_describer.py

`--check` verifies without fetching. `--pin <repo>` is the only way the model is changed: it
downloads that model, hashes every file and rewrites `MODEL.json`.
