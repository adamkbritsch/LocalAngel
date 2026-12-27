"""THE PINS — single source of truth for every external dependency Discretion needs.

Mirrors Visionary's engine/versions.py. Preflight gates on these; never weaken a pin to make a
machine pass, install the right build instead.
"""

import os
import shutil
import sys

# External binaries. Hardcoded Homebrew paths on macOS, exactly as Visionary does — launchd gives the
# server a minimal PATH, so a `which` lookup finds nothing at runtime.
#
# LINUX (the ROG Ally worker host, 2026-12-26): launchd does not exist and neither does
# /opt/homebrew. Bazzite's system ffmpeg (9.x, /usr/bin) carries zscale, tonemap and libx265
# out of the box, so it is used as-is; the rest come from linuxbrew. The engine runs as a
# systemd user service, which gets a clean-but-real PATH, yet the paths are still pinned here
# so a shell alias or a stale ~/.profile can never change what the engine runs.
_IS_LINUX = sys.platform == "linux"


def _linux_tool(name):
    """Where a linuxbrew tool lives on Linux, checked in order: the service's PATH (systemd
    supplies a real one, and it wins if Adam ever moves these), the two linuxbrew prefixes
    (~/.linuxbrew is a symlink on Bazzite; the second spelling covers an install for another
    user), and finally /usr/bin in case Bazzite ever ships the tool itself."""
    found = shutil.which(name)
    if found:
        return found
    for prefix in (os.path.expanduser("~/.linuxbrew/bin"),
                   "/home/linuxbrew/.linuxbrew/bin", "/usr/bin"):
        candidate = os.path.join(prefix, name)
        if os.path.exists(candidate):
            return candidate
    return os.path.join("/home/linuxbrew/.linuxbrew/bin", name)   # preflight reports it missing


# THE SOUND'S FILTERS, by name, because the list above them was checking the wrong things: it
# asked for `drawbox` and `sendcmd` and never for `drawtext`, so when Homebrew's ffmpeg dropped
# the text filter (2026-12-14) the setup check stayed green and the first covered stretch of the
# first render died (found 2026-12-27). The picture needs no filter at all now (framepipe), so
# none is asked for; the mutes and the gate that listens to them need every one of these.
AUDIO_FILTERS = ("volume", "channelsplit", "join", "pan", "aformat", "asetnsamples",
                 "aselect", "astats", "ametadata", "aresample")

if _IS_LINUX:
    FFMPEG = "/usr/bin/ffmpeg"
    FFPROBE = "/usr/bin/ffprobe"
    X265 = _linux_tool("x265")
    DOVI_TOOL = _linux_tool("dovi_tool")
    MKVMERGE = _linux_tool("mkvmerge")
    MKVEXTRACT = _linux_tool("mkvextract")
    WHISPER_CLI = _linux_tool("whisper-cli")

    # ffmpeg is NOT installed via brew here (system build), so preflight checks the rest.
    BREW_TOOLS = ("x265", "dovi_tool", "mkvmerge")
    BREW_INSTALL_HINT = ("system ffmpeg 9.x with zscale/tonemap, plus: "
                         "brew install x265 dovi_tool mkvtoolnix whisper-cpp")
    # scale_vt and hevc_videotoolbox are the VideoToolbox pair — they exist on macOS only.
    REQUIRED_FILTERS = ("zscale", "tonemap", "scale", "select", "cropdetect") + AUDIO_FILTERS
    REQUIRED_ENCODERS = ("libx265", "eac3")
else:
    FFMPEG = "/opt/homebrew/bin/ffmpeg"
    FFPROBE = "/opt/homebrew/bin/ffprobe"
    X265 = "/opt/homebrew/bin/x265"
    DOVI_TOOL = "/opt/homebrew/bin/dovi_tool"
    MKVMERGE = "/opt/homebrew/bin/mkvmerge"
    MKVEXTRACT = "/opt/homebrew/bin/mkvextract"
    WHISPER_CLI = "/opt/homebrew/bin/whisper-cli"

    BREW_TOOLS = ("ffmpeg", "ffprobe", "x265", "dovi_tool", "mkvmerge")
    BREW_INSTALL_HINT = "brew install ffmpeg x265 dovi_tool mkvtoolnix whisper-cpp"

    # ffmpeg features Discretion cannot run without. Checked by name against `-filters` /
    # `-encoders`, because a Homebrew rebuild can silently drop one (Visionary lost libboost
    # out of mkvmerge this way).
    REQUIRED_FILTERS = ("zscale", "tonemap", "scale_vt", "select", "cropdetect") + AUDIO_FILTERS
    REQUIRED_ENCODERS = ("libx265", "hevc_videotoolbox", "eac3")

REQUIRED_BSFS = ("hevc_mp4toannexb",)


def tool_path(name):
    """Where a BREW_TOOLS entry should live on THIS machine, for preflight. The old code
    hardcoded /opt/homebrew/bin and would have called every Ally tool missing."""
    if _IS_LINUX:
        return _linux_tool(name)
    return os.path.join("/opt/homebrew/bin", name)

# The worker venv. Models are fetched at first run and NEVER vendored — nudenet's weights carry
# license='AGPL-3.0 License' inside their own ONNX metadata_props (verified 2026-09-22).
WORKER_PYTHON = "3.13"

# Dolby Vision. P7 dual-layer is converted to 8.1 (x265 has no enhancement-layer encoder).
# P5 is REFUSED: its base layer is IPTPQc2, so a BT.2020 "black" triple is not black in P5 and the
# mask would be the wrong colour (user-dictated 2026-09-22).
DV_PROFILE_OUT = "8.1"
DV_PROFILES_SUPPORTED = (8, 7)
DV_PROFILES_REFUSED = (5,)

# Peak ceiling, inherited from Visionary's measured SHIELD direct-play limit.
DV_STREAM_CEILING_MBPS = 80
TRUEHD_HEADROOM_MBPS = 8
DEFAULT_PEAK_MBPS = 50

# Queue. A CONSTANT, not a setting (user-dictated 2026-09-22) — the same call Visionary made for
# WARMUP_VIDEOS. Discretion is not an appliance; five hand-picked films is the unit of work.
MAX_QUEUE = 5

# Visionary coexistence.
VISIONARY_BASE = "http://127.0.0.1:8765"
DISCRETION_PORT = 8766
YIELD_LEASE_SECONDS = 900          # TTL so a crashed Discretion can never wedge Visionary's queue
