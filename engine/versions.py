"""THE PINS — single source of truth for every external dependency Discretion needs.

Mirrors Visionary's engine/versions.py. Preflight gates on these; never weaken a pin to make a
machine pass, install the right build instead.
"""

# External binaries. Hardcoded Homebrew paths, exactly as Visionary does — launchd gives the
# server a minimal PATH, so a `which` lookup finds nothing at runtime.
FFMPEG = "/opt/homebrew/bin/ffmpeg"
FFPROBE = "/opt/homebrew/bin/ffprobe"
X265 = "/opt/homebrew/bin/x265"
DOVI_TOOL = "/opt/homebrew/bin/dovi_tool"
MKVMERGE = "/opt/homebrew/bin/mkvmerge"
MKVEXTRACT = "/opt/homebrew/bin/mkvextract"
WHISPER_CLI = "/opt/homebrew/bin/whisper-cli"

BREW_TOOLS = ("ffmpeg", "ffprobe", "x265", "dovi_tool", "mkvmerge")
BREW_INSTALL_HINT = "brew install ffmpeg x265 dovi_tool mkvtoolnix whisper-cpp"

# ffmpeg features Discretion cannot run without. Checked by name against `-filters` / `-encoders`,
# because a Homebrew rebuild can silently drop one (Visionary lost libboost out of mkvmerge this way).
REQUIRED_FILTERS = ("zscale", "tonemap", "scale_vt", "drawbox", "sendcmd", "select", "cropdetect")
REQUIRED_ENCODERS = ("libx265", "hevc_videotoolbox", "eac3")
REQUIRED_BSFS = ("hevc_mp4toannexb",)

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
