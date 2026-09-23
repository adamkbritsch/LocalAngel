# Measured on this machine

All figures from a 60-second 4K Dolby Vision excerpt (1456 frames, HEVC Main 10, PQ/BT.2020,
24000/1001, DV P8.1) on the M3 Max, 2026-09-22. Treat them as floors — the machine was not idle.

## Pass 1 extraction, stage by stage

| # | Chain | Wall | x realtime |
|---|---|---|---|
| 1 | decode only (`-hwaccel videotoolbox`, frames downloaded) | 8.8 s | 6.8x |
| 2 | decode + `scale_vt` to 720p, no tonemap | 6.3 s | 9.5x |
| 3 | + tonemap at 720p, EVERY frame | **34.9 s** | 1.7x |
| 4 | + x264 proxy encode | 37.2 s | 1.6x |
| 5 | tonemap at 360p, SAMPLED only (stride 12) | **5.3 s** | 11.3x |
| 6 | proxy via `h264_videotoolbox` instead of x264 | 33.2 s | 1.8x |
| 7 | proxy 480p full rate + x264 | 24.9 s | 2.4x |
| 8 | proxy 480p full rate (repeat) | 25.0 s | 2.4x |
| 9 | proxy 480p at half rate (12 fps) | 12.6 s | 4.8x |
| 10 | proxy 360p at half rate (12 fps) | 10.4 s | 5.8x |

## What this says

**The CPU tonemap at full frame rate is ~85% of the cost.** There is no libplacebo in this ffmpeg,
so tonemapping is CPU zimg and scales with pixel count x frame count.

- The **encode is nearly free**: x264 adds 2.3 s on top of the tonemap (3 -> 4), and swapping to
  hardware `h264_videotoolbox` SAVES only 1.7 s (4 -> 6). Encoder choice is not the lever.
- **`-hwaccel_output_format videotoolbox_vld` matters**: it keeps frames as GPU surfaces so
  `select` discards them before any download. That is why row 5 (11.3x) beats row 1 (6.8x) despite
  doing strictly more work — row 1 downloads all 1456 frames.
- **Inference sampling alone is cheap** (row 5, 11.3x) and matches the independently measured
  12.16x. The proxy is the entire reason Pass 1 costs more than that.
- **Decimating the proxy halves it** (7 -> 9), because tonemap cost is linear in frames. The proxy
  is for human scrubbing and needs no frame-index fidelity, so unlike the inference branch it MAY
  be decimated. The inference branch may never be — the `fps` filter destroys frame identity.

## Projection to a 115-minute film (extraction stage only)

| Proxy choice | Extraction |
|---|---|
| none (inference only) | ~10 min |
| 720p full rate | ~71 min |
| 480p full rate | ~48 min |
| 480p at 12 fps | ~24 min |
| 360p at 12 fps | ~20 min |

## Correction

An earlier estimate of "~9.5 min for decode + tonemap + sample + proxy" was wrong: the 12.16x
benchmark it came from did NOT include a proxy. Extraction with a proxy is 2-7x that, depending on
the proxy chosen.

## The shipped chain, verified end to end

`select mod 2` -> `scale_vt` 480p -> tonemap once -> split -> [proxy x264] + [`select mod 6` ->
640x360 JPEG], on the same 60-second excerpt:

| Property | Result |
|---|---|
| Wall clock | 14.8 s for 61.7 s of video = **4.2x realtime** (up from 1.5x) |
| Inference frames | 122, indices 0, 12, 24 ... 1452 — exactly every 12th source frame |
| Proxy | 854x480, 11.996 fps, 728 packets (= 1456 / 2) |
| Proxy duration | **61.73 s** against a 61.71 s source — the timeline is preserved |
| Output size | 2.1 MB of frames + 4.0 MB of proxy, per minute of film |

The duration check is the one that matters most: the benchmark variant used `setpts=0.5*PTS`,
which halves the proxy's duration and would have made every coverage-strip position point at the
wrong moment. The shipped graph sets no pts at all.

Projected for a 115-minute film: **~27 min** of extraction, ~240 MB of frames, ~460 MB of proxy.
