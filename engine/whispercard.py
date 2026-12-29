#!/usr/bin/python3
"""whisper on the NVIDIA card of the machine films are made on.

whisper.cpp comes from Homebrew there and saw only the handheld's own graphics chip: its program brings
Homebrew's copies of the system's libraries, and NVIDIA's driver will not start among those ("Could
not get 'vkCreateInstance'"). Found 2026-12-29 by loading the same library from other programs: started by
the system's own loader, with Homebrew's search path left out, the very same whisper finds the card.

MEASURED that day on 60 cuts of Drive (21 minutes): 19 to 35 times as fast as the film plays against 11 on the
own chip, 868 against 869 of the subtitles' 1,009 words heard, the same word ending at the same instant
to 0.02 s. The two write different things only over music and radio, where nobody is understood. At most
3.3 GB of the card. ONE AT A TIME: the 60 cuts took one whisper 37 s, shared out over two 43 s, over three 56 s.

NEVER AT THE COST OF A LISTEN: no card, no driver, somebody else on the card or a run that failed there,
and it is heard as before (asr._listen)."""
import os
import subprocess

import card

ICD = "/usr/share/vulkan/icd.d/nvidia_icd.x86_64.json"
LOADER = "/lib64/ld-linux-x86-64.so.2"
LIBRARIES = ("opt/whisper.cpp/lib", "opt/ggml/lib")     # beside Homebrew's bin
CARD_MIB = 3600
_ASKED = {}


def command(cmd, icd=ICD, loader=LOADER):
    """The same whisper command, run on the card; None where that cannot be."""
    if not cmd or not os.path.isabs(cmd[0]):
        return None
    home = os.path.dirname(os.path.dirname(cmd[0]))
    libraries = [os.path.join(home, d) for d in LIBRARIES]
    if not all(os.path.exists(p) for p in [icd, loader, cmd[0]] + libraries):
        return None
    return ["/usr/bin/env", "VK_DRIVER_FILES=" + icd, loader, "--inhibit-rpath", "", "--library-path",
            ":".join(libraries)] + list(cmd)


def ready(cmd, run=subprocess.run, free=card.free_mib, env=None, asked=None, command=command):
    """Is there a card, and does THIS whisper find it? whisper is asked once, the card every time: it
    hangs on a cable. A machine told to hide its cards (CUDA_VISIBLE_DEVICES empty) has none."""
    env, asked = os.environ if env is None else env, _ASKED if asked is None else asked
    if env.get("CUDA_VISIBLE_DEVICES", "0").strip() in ("", "-1"):
        return False
    probe = command(list(cmd[:1]) + ["--help"])
    if probe is None or free() is None:
        return False
    if cmd[0] not in asked:
        try:
            r = run(probe, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                    universal_newlines=True, timeout=30)
            asked[cmd[0]] = any(l.startswith("ggml_vulkan: 0 = NVIDIA") for l in (r.stderr or "").splitlines())
        except (OSError, subprocess.SubprocessError):
            return False
    return asked[cmd[0]]
