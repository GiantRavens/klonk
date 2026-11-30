"""
backdrop_resolve.py - build a Klonk backdrop reel in DaVinci Resolve from segments.json.

The Resolve half of backdrop_reel.py. futhark finds and cuts the shots; Resolve
does what it is best at: color-managed HDR->SDR, crop-to-fill, Speed Warp slow
motion, dissolves, and the render.

Run inside Resolve's scripting MCP (run_script_unsafe), which pre-injects
`resolve`:

    OPTS = {"spec": "/path/to/work/<slug>/segments.json",
            "timeline": "trial 1", "action": "build"}        # or "render" / "status"
    exec(open(".../klonk/tools/backdrop_resolve.py").read())

Each call must finish inside the MCP's 60 s limit, so the render is started by
one call and polled by later ones ("status", which never switches projects).

Edit decisions (all in timeline frames):
  - every clip at 100/FACTOR % speed, Speed Warp (Metal) motion estimation
  - long shots trimmed to their middle MAX_PLAY_S of playback
  - consecutive shots join with a short centered Cross Dissolve; when the color
    jump between the outgoing and incoming frame is large (CIE76 dE on the stored
    Lab means), a Dip To Color Dissolve (through black) instead
  - the reel fades up from black and down to black, so Klonk's loop restarts
    through black rather than cutting
  - the dissolve frames come from INSIDE each clip (handles are trimmed from the
    shot itself); past the shot's cut is the neighbouring shot of the film
"""
import json
import math
import os
import time

O = dict(OPTS)  # noqa: F821  (injected by the caller)
FACTOR = float(O.get("factor", 4))
TL_FPS = str(O.get("fps", "47.952"))
TL_W, TL_H = int(O.get("width", 3840)), int(O.get("height", 2160))   # Apple's backdrop size
MAX_PLAY_S = float(O.get("max_play", 15.0))
DISSOLVE_S = float(O.get("dissolve", 1.0))
DIP_S = float(O.get("dip", 1.5))
DIP_DE = float(O.get("dip_de", 40.0))
EDGE_FADE_S = float(O.get("edge_fade", 1.0))

spec_path = O["spec"]
base = os.path.dirname(spec_path)
spec = json.load(open(spec_path))
# Framing: "fill" crops each shot to the screen (crop_src, the default); "letterbox" fits the
# whole source frame and keeps the film's own aspect, bars above and below (A/B 2026-11-29).
FRAME = spec.get("frame") or O.get("frame", "fill")
pm = resolve.GetProjectManager()  # noqa: F821
proj_name = f"klonk backdrop - {spec['slug']}"
# A project's frame rate is fixed once it holds media, so another rate gets its own project.
if TL_FPS != "47.952":
    proj_name += f" {TL_FPS}p"
render_dir = os.path.join(base, "renders")
result = {"project": proj_name}


def lab_de(a, b):
    # OpenCV 8-bit Lab: L in 0..255 (x100/255), a,b offset by 128.
    if not a or not b:
        return 0.0
    la, lb = a[0] * 100 / 255, b[0] * 100 / 255
    return math.sqrt((la - lb) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def open_project():
    p = pm.GetCurrentProject()
    if p and p.GetName() == proj_name:
        return p, False
    # Never switch away from a project that is rendering. Resolve refuses the
    # LoadProject anyway, and the fallback CreateProject then fails with a
    # misleading "CreateProject failed" (seen 2026-11-28 when a wait on a
    # finished reel polled while the next reel rendered).
    if p and p.IsRenderingInProgress():
        raise RuntimeError(f"RESOLVE_BUSY: '{p.GetName()}' is rendering; not switching to '{proj_name}'")
    # Saving "Untitled Project" asks for a name in a dialog; headless (futhark
    # -nogui) nobody answers it and the API call blocks forever. Only save a
    # project that already has a name.
    if p and p.GetName() != "Untitled Project":
        pm.SaveProject()
    p = pm.LoadProject(proj_name)
    if p:
        # Resolution is set at creation; a project made at another size (2880x1864 before
        # 2026-11-30) is moved to this one, or the run stops rather than render the old size.
        want = {"timelineResolutionWidth": str(TL_W), "timelineResolutionHeight": str(TL_H),
                "timelineOutputResolutionWidth": str(TL_W), "timelineOutputResolutionHeight": str(TL_H)}
        for k, v in want.items():
            if p.GetSetting(k) != v and not p.SetSetting(k, v):
                raise RuntimeError(f"RESOLUTION_LOCKED: {proj_name} {k}={p.GetSetting(k)}, wanted {v}")
        return p, False
    media = O.get("media")                    # project media folder; Resolve's default when unset
    p = pm.CreateProject(proj_name, media) if media else pm.CreateProject(proj_name)
    if not p:
        raise RuntimeError("CreateProject failed")
    for k, v in {"timelineFrameRate": TL_FPS,
                 "timelineResolutionWidth": str(TL_W), "timelineResolutionHeight": str(TL_H),
                 "timelineOutputResolutionWidth": str(TL_W),
                 "timelineOutputResolutionHeight": str(TL_H)}.items():
        p.SetSetting(k, v)
    # Color managed: each clip's input space comes from its own metadata
    # (Rec.2100 PQ for UHD Blu-ray remuxes), a wide-gamut working space, and a
    # tone-mapped Rec.709 Gamma 2.4 output for an SDR desktop.
    p.SetSetting("colorScienceMode", "davinciYRGBColorManagedv2")
    p.SetSetting("isAutoColorManage", "0")
    p.SetSetting("rcmPresetMode", "Custom")
    p.SetSetting("colorSpaceTimeline", "DaVinci WG/Intermediate")
    p.SetSetting("colorSpaceOutput", "Rec.709 Gamma 2.4")
    p.SetSetting("colorSpaceInputToneMapping", "DaVinci")
    p.SetSetting("colorSpaceOutputToneMapping", "DaVinci")
    p.SetSetting("imageRetimeInterpolation", "opticalFlow")
    p.SetSetting("imageMotionEstimationMode", "speedWarpBetter")
    return p, True


def build():
    p, created = open_project()
    result["created"] = created
    s = p.GetSetting()
    result["color"] = {k: s.get(k) for k in (
        "colorScienceMode", "colorSpaceInput", "colorSpaceTimeline", "colorSpaceOutput",
        "colorSpaceInputToneMapping", "colorSpaceOutputToneMapping", "timelineFrameRate",
        "timelineResolutionWidth", "timelineResolutionHeight")}
    mp = p.GetMediaPool()
    by_name = {c.GetName(): c for c in (mp.GetRootFolder().GetClipList() or [])}
    want = [os.path.join(base, "segments", sg["file"]) for sg in spec["segments"]]
    missing = [w for w in want if os.path.basename(w) not in by_name]
    if missing:
        for c in mp.ImportMedia(missing) or []:
            by_name[c.GetName()] = c
    tl_name = O.get("timeline", "trial")
    tl = mp.CreateEmptyTimeline(f"{tl_name} {time.strftime('%H%M%S')}")
    p.SetCurrentTimeline(tl)
    tl_fps = float(TL_FPS)
    dis = int(round(DISSOLVE_S * tl_fps))
    dip = int(round(DIP_S * tl_fps))
    edge = int(round(EDGE_FADE_S * tl_fps))
    log, prev = [], None
    for i, sg in enumerate(spec["segments"]):
        clip = by_name.get(sg["file"])
        if clip is None:
            log.append({"id": sg["id"], "error": "not imported"})
            continue
        src_fps = float(clip.GetClipProperty("FPS"))
        n = int(clip.GetClipProperty("Frames") or sg["frames"])
        per_src = tl_fps / src_fps * FACTOR          # timeline frames per source frame
        de = lab_de(prev["lab_out"], sg["lab_in"]) if prev else 0.0
        trans = dip if (prev and de > DIP_DE) else dis
        handle = int(math.ceil(trans / 2 / per_src)) + 1   # source frames kept beyond the edit
        lo, hi = handle, n - 1 - handle
        max_src = int(MAX_PLAY_S * tl_fps / per_src)
        if hi - lo + 1 > max_src:                     # keep the middle of long shots
            mid = (lo + hi) // 2
            lo, hi = mid - max_src // 2, mid - max_src // 2 + max_src - 1
        item = mp.AppendToTimeline([{"mediaPoolItem": clip, "startFrame": lo,
                                     "endFrame": hi, "mediaType": 1, "trackIndex": 1}])
        item = item[0] if item else None
        if item is None:
            log.append({"id": sg["id"], "error": "append failed"})
            continue
        sp_ok = item.SetSpeed({"Percentage": 100.0 / FACTOR, "RippleTimeline": True})
        item.SetProperty("RetimeProcess", resolve.RETIME_OPTICAL_FLOW)  # noqa: F821
        item.SetProperty("MotionEstimation", resolve.MOTION_EST_SPEED_WARP_BETTER)  # noqa: F821
        # Crop-to-fill. Resolve first fits the source into the timeline
        # ("scale entire image to fit"), then Zoom/Pan/Tilt act in timeline px.
        sw, sh = sg["src_w"], sg["src_h"]
        fit = min(TL_W / sw, TL_H / sh)
        cx, cy, cw, ch = sg["crop_src"]
        z = max(TL_W / (fit * cw), TL_H / (fit * ch))
        pan = (sw / 2 - (cx + cw / 2)) * fit * z
        tilt = ((cy + ch / 2) - sh / 2) * fit * z
        if FRAME == "letterbox":                # whole frame, fitted: no zoom, centred
            z, pan, tilt = 1.0, 0.0, 0.0
        item.SetProperty("ZoomGang", True)
        item.SetProperty("ZoomX", z)
        item.SetProperty("ZoomY", z)
        item.SetProperty("Pan", pan)
        item.SetProperty("Tilt", tilt)
        entry = {"id": sg["id"], "src": [lo, hi], "speed_ok": bool(sp_ok),
                 "dur": item.GetDuration(), "zoom": round(z, 3), "pan": round(pan, 1),
                 "tilt": round(tilt, 1), "de": round(de, 1)}
        if prev is not None:
            kind = "Dip To Color Dissolve" if de > DIP_DE else "Cross Dissolve"
            t = item.AddTransition({"type": kind, "category": "simple", "position": "start",
                                    "alignment": "center", "duration": trans})
            if t is None and kind != "Cross Dissolve":
                kind = "Cross Dissolve (dip fallback)"
                t = item.AddTransition({"type": "Cross Dissolve", "category": "simple",
                                        "position": "start", "alignment": "center",
                                        "duration": trans})
            entry["transition"] = kind if t is not None else "FAILED " + kind
        log.append(entry)
        prev = {"item": item, "lab_out": sg["lab_out"]}
    items = tl.GetItemListInTrack("video", 1) or []
    if items:
        items[0].SetFades({"FadeIn": edge})
        items[-1].SetFades({"FadeOut": edge})
    pm.SaveProject()
    result.update({"timeline": tl.GetName(), "items": len(items),
                   "frames": tl.GetEndFrame() - tl.GetStartFrame(),
                   "seconds": round((tl.GetEndFrame() - tl.GetStartFrame()) / tl_fps, 1),
                   "log": log})


def render():
    p, _ = open_project()
    tl = p.GetCurrentTimeline()
    os.makedirs(render_dir, exist_ok=True)
    resolve.OpenPage("deliver")  # noqa: F821
    fmt_ok = p.SetCurrentRenderFormatAndCodec(O.get("render_format", "mov"),
                                              O.get("render_codec", "H265"))
    name = f"{spec['slug']} - {tl.GetName()}"
    ok = p.SetRenderSettings({"SelectAllFrames": True, "TargetDir": render_dir,
                              "CustomName": name, "FormatWidth": TL_W, "FormatHeight": TL_H,
                              "FrameRate": float(TL_FPS), "ExportVideo": True,
                              "ExportAudio": False, "VideoQuality": int(O.get("quality", 40000))})
    job = p.AddRenderJob()
    started = p.StartRendering([job])
    result.update({"format_ok": fmt_ok, "settings_ok": ok, "job": job, "started": started,
                   "file": os.path.join(render_dir, name + ".mov"), "t0": time.time()})


def status():
    # Read-only: never LoadProject. A poll that switched projects landed in the middle of another
    # session's work in Resolve (2026-11-29). Report the jobs only while our project is current.
    p = pm.GetCurrentProject()
    cur = p.GetName() if p else None
    result["current_project"] = cur
    if cur != proj_name:
        result["waiting"] = f"Resolve is on {cur!r}, not {proj_name!r}"
        return
    jobs = p.GetRenderJobList() or []
    result["jobs"] = [{"id": j.get("JobId"), "name": j.get("OutputFilename"),
                       **(p.GetRenderJobStatus(j.get("JobId")) or {})} for j in jobs]
    result["rendering"] = p.IsRenderingInProgress()


def stop():
    p, _ = open_project()
    was = p.IsRenderingInProgress()
    p.StopRendering()
    result.update({"was_rendering": was, "rendering": p.IsRenderingInProgress()})


{"build": build, "render": render, "status": status, "stop": stop}[O.get("action", "build")]()
