#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "numpy",
#   "opencv-python-headless>=4.8",
#   "scenedetect>=0.6.4",
#   "open_clip_torch",
#   "torch",
#   "pillow",
#   "silero-vad",
# ]
# ///
"""
backdrop_reel.py - find the backdrop-worthy shots in a film, for Klonk's video desktop.

The video analogue of slice_recording.py: one long recording in, the few moments
worth keeping out. Stages are resumable; each writes into a work directory and is
skipped when its output already exists.

  plan   SOURCE --work DIR   probe the source, print a manifest with predictions
  proxy  SOURCE --work DIR   540p SDR proxy (HDR is tone-mapped), frame-accurate to source
  shots         --work DIR   shot boundaries (PySceneDetect AdaptiveDetector)
  score         --work DIR   per-shot sensors: letterbox, crop window, faces, CLIP shot
                             scale, motion; hard rejects with reasons; score the rest
  sheet         --work DIR   contact sheet (index.html + thumbs + hover previews) for
                             human picking; exports picks.json
  run    SOURCE --work DIR   all of the above in order

Shot times are measured on the proxy, which keeps the source frame rate, so they
apply unchanged to the 4K source when the reel is built.

Movie-derived output is for personal use; it never belongs in the klonk repo.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# Apple's own video backdrops are 3840x2160; render the same shape and let the macOS viewer fill
# or letterbox at display time (captain, 2026-11-30). Was 2880/1864, one Mac's panel.
DEFAULT_ASPECT = 3840 / 2160
MIN_SHOT_SECONDS = 1.5               # source seconds; x4 slowdown = 6 s on screen
FACE_REJECT_FRAC = 0.02               # any face covering >2% of the active frame
SAMPLE_FRACS = (0.15, 0.5, 0.85)
MOTION_GAP = 3                        # frames between motion-pair samples
PREVIEW_TOP_N = 300
CACHE = Path.home() / ".cache" / "klonk-backdrops"
YUNET_URL = ("https://github.com/opencv/opencv_zoo/raw/main/models/"
             "face_detection_yunet/face_detection_yunet_2023mar.onnx")

WIDE = [
    "an extreme wide shot of a vast landscape",
    "a wide establishing shot of a city at night",
    "a wide shot of a huge building or monumental architecture",
    "an aerial view from high above",
    "a wide shot of a dramatic sky with clouds",
    "a vast empty desert or plain stretching to the horizon",
    "a wide shot of the sea or a lake",
    "a misty countryside landscape with trees",
    "a vehicle or spacecraft flying through a vast space",
    "a grand interior hall seen from far away",
]
PEOPLE = [
    "a close-up of a person's face",
    "a medium shot of a person from the waist up",
    "two people talking to each other",
    "a group of people in a room",
    "a person standing in the center of the frame",
]
OTHER = [
    "text, titles or credits on a black screen",
    "a blurry, almost black frame",
    "a close-up of an object or a hand",
]
AESTHETIC = ["a breathtaking, beautifully lit cinematic frame",
             "a plain, ordinary, badly lit frame"]


# --------------------------------------------------------------------------- utils
def event(work: Path, name: str, **kv):
    kv = {"event": name, "t": round(time.time(), 1), **kv}
    print("EVENT " + name + " " + " ".join(f"{k}={v}" for k, v in kv.items()
                                           if k not in ("event", "t")), flush=True)
    with open(work / "events.jsonl", "a") as fh:
        fh.write(json.dumps(kv) + "\n")


def probe(path: str) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=codec_name,width,height,avg_frame_rate,color_transfer,color_primaries"
         ":format=duration", "-of", "json", path],
        check=True, capture_output=True, text=True).stdout
    j = json.loads(out)
    s, f = j["streams"][0], j["format"]
    num, den = (int(x) for x in s["avg_frame_rate"].split("/"))
    hdr = s.get("color_transfer") in ("smpte2084", "arib-std-b67")
    return {"codec": s["codec_name"], "width": s["width"], "height": s["height"],
            "fps": num / den if den else 0.0, "duration": float(f["duration"]),
            "transfer": s.get("color_transfer", "unknown"), "hdr": hdr}


def load_meta(work: Path) -> dict:
    return json.loads((work / "meta.json").read_text())


def fmt_tc(sec: float) -> str:
    h, rem = divmod(int(sec), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}"


# --------------------------------------------------------------------------- plan
def cmd_plan(source: str, work: Path, aspect: float) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    p = probe(source)
    meta = {"source": os.path.abspath(source), "probe": p, "aspect": aspect}
    (work / "meta.json").write_text(json.dumps(meta, indent=2))
    # Measured on futhark (RTX 4070, NVDEC): 4K HDR tone-map ~4.3x realtime;
    # HD SDR is decode-bound and much faster.
    speed = 4.3 if p["hdr"] or p["height"] > 1600 else 15.0
    print("MANIFEST")
    print(f"  source:     {source}")
    print(f"  video:      {p['codec']} {p['width']}x{p['height']} "
          f"{p['fps']:.3f} fps {p['transfer']} ({'HDR' if p['hdr'] else 'SDR'})"
          f", {p['duration']/60:.1f} min")
    print(f"  strategy:   proxy 540p{' + hable tone-map' if p['hdr'] else ''}; "
          f"AdaptiveDetector shots; YuNet faces + CLIP ViT-L/14 shot scale")
    print(f"  target:     crop to fill {aspect:.3f}:1")
    print(f"  predicted:  proxy ~{p['duration']/speed/60:.0f} min; "
          f"~{p['duration']/5:.0f} shots (5 s mean); "
          f"~5-15% survive hard rejects")
    event(work, "plan.finish", hdr=p["hdr"], duration=round(p["duration"]))
    return meta


# --------------------------------------------------------------------------- proxy
def cmd_proxy(source: str, work: Path):
    out = work / "proxy.mp4"
    if out.exists():
        print(f"proxy exists: {out}")
        return
    meta = load_meta(work) if (work / "meta.json").exists() else cmd_plan(
        source, work, DEFAULT_ASPECT)
    if meta["probe"]["hdr"]:
        pre = ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"]
        vf = ("scale_cuda=960:540:format=p010le,hwdownload,format=p010le,"
              "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
              "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
    else:
        pre = ["-hwaccel", "cuda"]
        vf = "scale=-2:540,format=yuv420p"
    part = work / "proxy.part.mp4"
    total = meta["probe"]["duration"]
    predicted = total / (4.3 if meta["probe"]["hdr"] or meta["probe"]["height"] > 1600 else 15.0)
    load = os.getloadavg()[0]
    event(work, "proxy.start", predicted_s=round(predicted), load=round(load, 1),
          cores=os.cpu_count())
    t0 = time.time()
    # -progress makes a long encode observable: percent-complete events every
    # ~10% and a stall detector (no media-time advance for 120 s).
    proc = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
         "-progress", "pipe:1", "-stats_period", "5",
         *pre, "-i", source, "-map", "0:v:0", "-vf", vf, "-an",
         "-c:v", "h264_nvenc", "-preset", "p4", "-cq", "23", "-g", "24", str(part)],
        stdout=subprocess.PIPE, text=True)
    next_mark, last_t, last_change = 0.1, -1.0, time.time()
    for line in proc.stdout:
        if not line.startswith("out_time_us="):
            continue
        try:
            media_t = int(line.split("=", 1)[1]) / 1e6
        except ValueError:
            continue
        now = time.time()
        if media_t > last_t:
            last_t, last_change = media_t, now
        elif now - last_change > 120:
            event(work, "proxy.stall", media_s=round(media_t), wall_s=round(now - t0))
            last_change = now
        if media_t / total >= next_mark:
            el = now - t0
            event(work, "proxy.progress", pct=round(100 * media_t / total),
                  speed=round(media_t / el, 2), eta_s=round(el * (total / media_t - 1)),
                  load=round(os.getloadavg()[0], 1))
            next_mark += 0.1
    if proc.wait() != 0:
        event(work, "proxy.finish", status="failed", exit=proc.returncode)
        sys.exit(f"proxy encode failed (exit {proc.returncode}); partial at {part}")
    part.rename(out)
    actual = time.time() - t0
    event(work, "proxy.finish", status="ok", seconds=round(actual),
          predicted_s=round(predicted), ratio=round(actual / predicted, 2),
          start_load=round(load, 1))


# --------------------------------------------------------------------------- shots
def cmd_shots(work: Path):
    out = work / "shots.json"
    if out.exists():
        print(f"shots exist: {out}")
        return
    from scenedetect import AdaptiveDetector, SceneManager, open_video
    event(work, "shots.start")
    t0 = time.time()
    video = open_video(str(work / "proxy.mp4"))
    sm = SceneManager()
    sm.auto_downscale = True
    sm.add_detector(AdaptiveDetector(min_scene_len=12))
    sm.detect_scenes(video, show_progress=False)
    fps = float(video.frame_rate)
    shots = [{"id": i, "f0": a.get_frames(), "f1": b.get_frames(),
              "t0": a.get_frames() / fps, "t1": b.get_frames() / fps}
             for i, (a, b) in enumerate(sm.get_scene_list(start_in_scene=True))]
    out.write_text(json.dumps({"fps": fps, "shots": shots}))
    durs = sorted(s["t1"] - s["t0"] for s in shots)
    event(work, "shots.finish", seconds=round(time.time() - t0), count=len(shots),
          median_s=round(durs[len(durs) // 2], 2) if durs else 0,
          ge_min=sum(d >= MIN_SHOT_SECONDS for d in durs))


# --------------------------------------------------------------------------- score
def active_rect(gray, thresh=22):
    """Bounds of the picture inside letterbox/pillarbox bars, or None if too dark."""
    import numpy as np
    rows = np.where(gray.max(axis=1) > thresh)[0]
    cols = np.where(gray.max(axis=0) > thresh)[0]
    if len(rows) < gray.shape[0] * 0.3 or len(cols) < gray.shape[1] * 0.3:
        return None
    return [int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1]


def crop_window(gray, rect, aspect):
    """Crop-to-fill window inside rect, slid horizontally toward visual detail."""
    import cv2
    import numpy as np
    x0, y0, x1, y1 = rect
    aw, ah = x1 - x0, y1 - y0
    if aw / ah <= aspect:                       # taller than target: trim top/bottom
        ch = aw / aspect
        cy = y0 + (ah - ch) / 2
        return [x0, cy, aw, ch]
    cw = ah * aspect
    region = gray[y0:y1, x0:x1].astype("float32")
    energy = np.abs(cv2.Sobel(region, cv2.CV_32F, 1, 0)) + \
        np.abs(cv2.Sobel(region, cv2.CV_32F, 0, 1))
    colsum = energy.sum(axis=0)
    win = int(round(cw))
    csum = np.concatenate([[0], np.cumsum(colsum)])
    sums = csum[win:] - csum[:-win]
    best = float(np.argmax(sums)) if len(sums) else (aw - cw) / 2
    center = (aw - cw) / 2
    left = 0.5 * best + 0.5 * center            # lean toward detail, never hug an edge
    return [x0 + left, y0, cw, ah]


def refit_crop(crop, rect, aspect):
    """A crop scored for another aspect, refitted to `aspect`: same centre (which carries the
    detail-weighted choice), largest window of that shape inside the picture rect."""
    cx, cy, cw, ch = crop
    if abs(cw / ch - aspect) < 0.01 * aspect:
        return crop
    x0, y0, x1, y1 = rect
    aw, ah = x1 - x0, y1 - y0
    w, h = (aw, aw / aspect) if aw / ah <= aspect else (ah * aspect, ah)
    mx, my = cx + cw / 2, cy + ch / 2
    left = min(max(mx - w / 2, x0), x1 - w)
    top = min(max(my - h / 2, y0), y1 - h)
    return [round(left, 1), round(top, 1), round(w, 1), round(h, 1)]


def cmd_score(work: Path):
    out = work / "scores.json"
    if out.exists():
        print(f"scores exist: {out}")
        return
    import cv2
    import numpy as np
    import open_clip
    import torch
    from PIL import Image

    meta = load_meta(work)
    aspect = meta["aspect"]
    sj = json.loads((work / "shots.json").read_text())
    fps, shots = sj["fps"], sj["shots"]
    thumbs = work / "sheet" / "thumbs"
    thumbs.mkdir(parents=True, exist_ok=True)

    models = CACHE / "models"
    models.mkdir(parents=True, exist_ok=True)
    yunet_path = models / "face_detection_yunet_2023mar.onnx"
    if not yunet_path.exists():
        urllib.request.urlretrieve(YUNET_URL, yunet_path)

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    model, _, preprocess = open_clip.create_model_and_transforms(
        "ViT-L-14", pretrained="laion2b_s32b_b82k", device=dev)
    model.eval()
    tok = open_clip.get_tokenizer("ViT-L-14")
    prompts = WIDE + PEOPLE + OTHER
    with torch.no_grad():
        tf = model.encode_text(tok(prompts).to(dev))
        tf = tf / tf.norm(dim=-1, keepdim=True)
        af = model.encode_text(tok(AESTHETIC).to(dev))
        af = af / af.norm(dim=-1, keepdim=True)
    nW, nP = len(WIDE), len(PEOPLE)

    # Which proxy frames we need: three samples per long-enough shot, plus a
    # partner a few frames later for motion.
    need: dict[int, list] = {}
    feats = {}
    for s in shots:
        dur = s["t1"] - s["t0"]
        feats[s["id"]] = {"id": s["id"], "t0": s["t0"], "t1": s["t1"],
                          "dur": dur, "samples": [], "reject": []}
        if dur < MIN_SHOT_SECONDS:
            feats[s["id"]]["reject"].append("short")
            continue
        n = s["f1"] - s["f0"]
        for k, frac in enumerate(SAMPLE_FRACS):
            f = s["f0"] + int(n * frac)
            need.setdefault(f, []).append(("s", s["id"], k))
            need.setdefault(f + MOTION_GAP, []).append(("m", s["id"], k))

    event(work, "score.start", shots=len(shots), sampled=sum(
        1 for f in feats.values() if not f["reject"]), frames=len(need))
    t0 = time.time()
    cap = cv2.VideoCapture(str(work / "proxy.mp4"))
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    face = cv2.FaceDetectorYN.create(str(yunet_path), "", (W, H), 0.75, 0.3, 50)
    pending_motion = {}
    clip_batch = []                     # (shot_id, k, PIL image)
    embeds: dict[int, list] = {}        # shot_id -> CLIP image vectors, one per sample

    def flush_clip():
        if not clip_batch:
            return
        with torch.no_grad():
            x = torch.stack([preprocess(im) for _, _, im in clip_batch]).to(dev)
            f = model.encode_image(x)
            f = f / f.norm(dim=-1, keepdim=True)
            p = (100.0 * f @ tf.T).softmax(dim=-1).cpu().numpy()
            a = (100.0 * f @ af.T).softmax(dim=-1).cpu().numpy()
        fv = f.float().cpu().numpy()
        for (sid, k, _), pi, ai, vi in zip(clip_batch, p, a, fv):
            embeds.setdefault(sid, []).append(vi)
            smp = feats[sid]["samples"][k]
            smp["wide"] = float(pi[:nW].sum())
            smp["people"] = float(pi[nW:nW + nP].sum())
            smp["other"] = float(pi[nW + nP:].sum())
            smp["text"] = float(pi[nW + nP])
            smp["aesthetic"] = float(ai[0])
            smp["best_prompt"] = prompts[int(pi.argmax())]
        clip_batch.clear()

    last = max(need) if need else -1
    idx = 0
    # Checkpoints, so a GPU preemption costs seconds, not the stage: taken on a proxy
    # keyframe (the proxy is encoded -g 24, so a seek there is exact) when no motion
    # pair is half-measured. State = feats + CLIP vectors (JSON), and each finished
    # shot's mid-frame gray (needed by crop_window) in one npz chunk per checkpoint.
    ck_dir = work / "score.ckpt"
    ck_dir.mkdir(exist_ok=True)
    ck_file, ck_every_s, ck_last = ck_dir / "state.json", 60.0, time.time()
    if ck_file.exists():
        st = json.loads(ck_file.read_text())
        for sid, fe in st["feats"].items():
            feats[int(sid)].update(fe)
        for ch in sorted(ck_dir.glob("chunk-*.npz")):
            with np.load(ch) as z:
                for key in z.files:
                    kind, sid = key.split("_")
                    if kind == "g":
                        feats[int(sid)]["_gray_mid"] = z[key]
                    else:
                        embeds[int(sid)] = list(z[key].astype(np.float32))
        cap.set(cv2.CAP_PROP_POS_FRAMES, st["idx"])
        got = int(cap.get(cv2.CAP_PROP_POS_FRAMES))
        if got != st["idx"]:
            sys.exit(f"score resume: seek landed on frame {got}, wanted {st['idx']}; "
                     f"delete {ck_dir} to rescore from the start")
        idx = st["idx"]
        event(work, "score.resume", frame=idx, of=last, shots_done=len(embeds))
    gray_new: dict[int, object] = {}
    emb_saved: set = set(embeds)

    def checkpoint(at: int):
        # Only shots whose every sample is in: a shot straddling the checkpoint keeps
        # adding vectors, so it is saved in a later chunk (a later chunk wins on load).
        done = [k for k, vs in embeds.items() if k not in emb_saved
                and len(vs) >= len(SAMPLE_FRACS)]
        arrs = {f"g_{k}": v for k, v in gray_new.items()}
        arrs.update({f"e_{k}": np.stack(embeds[k]).astype(np.float16) for k in done})
        if arrs:
            np.savez_compressed(ck_dir / f"chunk-{at:07d}.npz", **arrs)
        gray_new.clear()
        emb_saved.update(done)
        state = {"idx": at,
                 "feats": {str(k): {kk: vv for kk, vv in fe.items() if kk != "_gray_mid"}
                           for k, fe in feats.items() if fe["samples"]}}
        tmp = ck_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(state))
        os.replace(tmp, ck_file)

    while idx <= last:
        if (idx % 24 == 0 and not pending_motion and idx > 0
                and time.time() - ck_last >= ck_every_s):
            flush_clip()
            checkpoint(idx)
            ck_last = time.time()
        if idx not in need:
            if not cap.grab():
                break
            idx += 1
            continue
        ok, frame = cap.read()
        if not ok:
            break
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        for role, sid, k in need[idx]:
            fe = feats[sid]
            if role == "s":
                while len(fe["samples"]) <= k:
                    fe["samples"].append({})
                smp = fe["samples"][k]
                rect = active_rect(gray)
                smp["rect"] = rect
                smp["luma"] = float(gray.mean() / 255)
                lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB).reshape(-1, 3).mean(0)
                smp["lab"] = [round(float(v), 1) for v in lab]
                r = rect or [0, 0, W, H]
                face.setInputSize((W, H))
                _, dets = face.detect(frame)
                area = 0.0
                if dets is not None:
                    area = float(sum(d[2] * d[3] for d in dets))
                smp["face_frac"] = area / max(1, (r[2] - r[0]) * (r[3] - r[1]))
                smp["faces"] = 0 if dets is None else int(len(dets))
                act = frame[r[1]:r[3], r[0]:r[2]]
                clip_batch.append((sid, k, Image.fromarray(
                    cv2.cvtColor(act, cv2.COLOR_BGR2RGB))))
                if k == 1:
                    th = cv2.resize(act, (480, max(1, int(480 * act.shape[0] / act.shape[1]))),
                                    interpolation=cv2.INTER_AREA)
                    cv2.imwrite(str(thumbs / f"{sid:05d}.jpg"), th,
                                [cv2.IMWRITE_JPEG_QUALITY, 82])
                    fe["_gray_mid"] = gray
                    gray_new[sid] = gray
                pending_motion[(sid, k)] = cv2.resize(gray, (240, 135))
            else:
                prev = pending_motion.pop((sid, k), None)
                if prev is None:
                    continue
                cur = cv2.resize(gray, (240, 135))
                flow = cv2.calcOpticalFlowFarneback(prev, cur, None, 0.5, 3, 15, 3, 5, 1.2, 0)
                g = np.median(flow.reshape(-1, 2), axis=0)
                local = np.linalg.norm(flow - g, axis=2).mean()
                scale = 960 / 240 / MOTION_GAP          # px per frame at 960 wide
                smp = feats[sid]["samples"][k]
                smp["global"] = [float(g[0] * scale), float(g[1] * scale)]
                smp["local"] = float(local * scale)
        if len(clip_batch) >= 64:
            flush_clip()
        idx += 1
    flush_clip()
    cap.release()

    # Film-level fallback frame shape for shots too dark to measure.
    rects = [tuple(s["rect"]) for f in feats.values() for s in f["samples"]
             if s.get("rect")]
    mode_rect = list(max(set(rects), key=rects.count)) if rects else [0, 0, W, H]

    for fe in feats.values():
        sm = [s for s in fe["samples"] if "wide" in s]
        if fe["reject"] or not sm:
            if not fe["reject"]:
                fe["reject"].append("unread")
            fe.pop("_gray_mid", None)
            continue
        rs = [s["rect"] for s in sm if s.get("rect")]
        rect = ([min(r[0] for r in rs), min(r[1] for r in rs),
                 max(r[2] for r in rs), max(r[3] for r in rs)] if rs else mode_rect)
        fe["rect"] = rect
        fe["active_aspect"] = (rect[2] - rect[0]) / (rect[3] - rect[1])
        gm = fe.pop("_gray_mid", None)
        fe["crop"] = [round(v, 1) for v in crop_window(gm, rect, aspect)] if gm is not None \
            else [rect[0], rect[1], rect[2] - rect[0], rect[3] - rect[1]]
        mean = lambda key: float(np.mean([s.get(key, 0.0) for s in sm]))
        fe["wide"], fe["people"], fe["text"] = mean("wide"), mean("people"), mean("text")
        fe["aesthetic"] = mean("aesthetic")
        fe["face_frac"] = max(s.get("face_frac", 0.0) for s in sm)
        fe["luma"] = mean("luma")
        gl = [s["global"] for s in sm if "global" in s]
        fe["pan"] = float(np.mean([math.hypot(*g) for g in gl])) if gl else 0.0
        fe["shake"] = float(np.std([g[0] for g in gl]) + np.std([g[1] for g in gl])) if gl else 0.0
        fe["local"] = mean("local")
        fe["lab_in"], fe["lab_out"] = sm[0]["lab"], sm[-1]["lab"]
        fe["best_prompt"] = sm[len(sm) // 2].get("best_prompt")
        for s in fe["samples"]:
            s.pop("best_prompt", None)

    result = list(feats.values())
    speech = load_speech(work)
    for fe in result:
        apply_rules(fe, "v1", speech)
    result.sort(key=lambda f: -(f.get("score") or -1))
    # One CLIP image vector per sampled shot (mean of its samples, renormalized), so
    # grouping and text-theme search later need no model pass over the film again.
    if embeds:
        ids = sorted(embeds)
        vec = np.stack([np.mean(embeds[i], axis=0) for i in ids])
        vec /= np.linalg.norm(vec, axis=1, keepdims=True)
        np.savez_compressed(work / "embeddings.npz", ids=np.array(ids),
                            vectors=vec.astype(np.float16), model="ViT-L-14/laion2b_s32b_b82k")
    out.write_text(json.dumps({"meta": meta, "fps": fps, "frame": [W, H],
                               "mode_rect": mode_rect, "rules": "v1",
                               "min_shot": MIN_SHOT_SECONDS, "shots": result}))
    shutil.rmtree(work / "score.ckpt", ignore_errors=True)
    event(work, "score.finish", seconds=round(time.time() - t0), rules="v1",
          **reject_counts(result))


# --------------------------------------------------------------------------- rules
# Rules turn stored sensor readings into rejects and a score. They are separate
# from the expensive frame pass so a rule change re-runs in a second and can be
# evaluated against the captain's picks (eval) before it is adopted.
#   v1: any visible face >2% or CLIP "people" > "wide" rejects.
#   v2: the anti-pattern is DIALOGUE (speech on the center channel while a face
#       is visible), not people. Faces/people only lower the score; voice-over
#       on a faceless landscape (Barry Lyndon's narrator) is kept.
DIALOGUE_SPEECH_FRAC = 0.25
DIALOGUE_FACE_FRAC = 0.003


def reject_counts(shots) -> dict:
    reasons = {}
    for f in shots:
        for r in f["reject"]:
            reasons[r] = reasons.get(r, 0) + 1
    return {"candidates": sum(1 for f in shots if not f["reject"]),
            **{f"reject_{k}": v for k, v in sorted(reasons.items())}}


def load_speech(work: Path):
    p = work / "speech.json"
    return json.loads(p.read_text())["segments"] if p.exists() else None


def speech_frac(fe, segments) -> float:
    dur = fe["t1"] - fe["t0"]
    if dur <= 0 or not segments:
        return 0.0
    ov = sum(max(0.0, min(fe["t1"], b) - max(fe["t0"], a)) for a, b in segments)
    return min(1.0, ov / dur)


def apply_rules(fe, version: str, speech):
    fe["reject"] = [r for r in fe["reject"] if r in ("short", "unread")]
    if "wide" not in fe:
        fe["score"] = None
        return
    steady = 1.0 / (1.0 + fe["local"] + 2.0 * fe["shake"])
    if fe["text"] > 0.5:
        fe["reject"].append("text")
    if version == "v1":
        if fe["face_frac"] > FACE_REJECT_FRAC:
            fe["reject"].append("face")
        if fe["people"] > fe["wide"]:
            fe["reject"].append("people")
        fe["score"] = round(0.55 * fe["wide"] + 0.20 * fe["aesthetic"]
                            + 0.15 * min(fe["dur"] / 10.0, 1.0) + 0.10 * steady, 4)
        return
    if speech is None:
        sys.exit("rules v2 needs speech.json: run the speech stage first")
    sp = speech_frac(fe, speech)
    fe["speech"] = round(sp, 3)
    if sp > DIALOGUE_SPEECH_FRAC and fe["face_frac"] > DIALOGUE_FACE_FRAC:
        fe["reject"].append("dialogue")
    face_pen = min(fe["face_frac"] / 0.05, 1.0)
    fe["score"] = round(0.50 * fe["wide"] + 0.20 * fe["aesthetic"]
                        + 0.15 * min(fe["dur"] / 10.0, 1.0) + 0.10 * steady
                        + 0.05 * (1.0 - sp) - 0.15 * face_pen - 0.10 * fe["people"], 4)


def cmd_rules(work: Path, version: str):
    p = work / "scores.json"
    sc = json.loads(p.read_text())
    speech = load_speech(work)
    for fe in sc["shots"]:
        apply_rules(fe, version, speech)
    sc["shots"].sort(key=lambda f: -(f.get("score") or -1))
    sc["rules"] = version
    p.write_text(json.dumps(sc))
    event(work, "rules.finish", rules=version, **reject_counts(sc["shots"]))


# --------------------------------------------------------------------------- speech
def cmd_speech(work: Path):
    """Speech segments from the center channel (where film mixes put dialogue)."""
    out = work / "speech.json"
    if out.exists():
        print(f"speech exists: {out}")
        return
    import numpy as np
    import torch
    from silero_vad import get_speech_timestamps, load_silero_vad

    meta = load_meta(work)
    src = meta["source"]
    streams = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
         "stream=index,channels,channel_layout", "-of", "json", src],
        check=True, capture_output=True, text=True).stdout)["streams"]
    # Prefer a lossy surround track (fast decode) with a center channel; else first.
    surround = [s for s in streams if (s.get("channels") or 0) >= 6]
    pick = min(surround, key=lambda s: s["channels"]) if surround else streams[0]
    af = "pan=mono|c0=FC" if surround else "pan=mono|c0=0.5*c0+0.5*c1"
    event(work, "speech.start", stream=pick["index"], layout=pick.get("channel_layout"))
    t0 = time.time()
    raw = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", src,
         "-map", f"0:{pick['index']}", "-af", f"{af},aresample=16000", "-ac", "1",
         "-f", "s16le", "-"], check=True, capture_output=True).stdout
    wav = torch.from_numpy(np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0)
    model = load_silero_vad()
    ts = get_speech_timestamps(wav, model, sampling_rate=16000, threshold=0.5,
                               min_speech_duration_ms=250, min_silence_duration_ms=300,
                               return_seconds=True)
    segs = [[round(t["start"], 2), round(t["end"], 2)] for t in ts]
    out.write_text(json.dumps({"stream": pick["index"], "filter": af, "segments": segs}))
    event(work, "speech.finish", seconds=round(time.time() - t0), segments=len(segs),
          speech_s=round(sum(b - a for a, b in segs)))


# --------------------------------------------------------------------------- main


# --------------------------------------------------------------------------- sheet
SHEET_HTML = r"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__ - backdrop picks</title>
<style>
:root{--bg:#0d0e10;--card:#17191c;--ink:#e6e3dc;--dim:#8b8a86;--pick:#d9a441;--rej:#7a3b32}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:13px/1.4 -apple-system,BlinkMacSystemFont,"Helvetica Neue",sans-serif}
header{position:sticky;top:0;z-index:5;background:rgba(13,14,16,.94);backdrop-filter:blur(8px);
padding:12px 20px;display:flex;gap:16px;align-items:center;flex-wrap:wrap;border-bottom:1px solid #26282c}
h1{font-size:15px;margin:0;font-weight:600}h1 small{color:var(--dim);font-weight:400;margin-left:8px}
nav button,.act{background:#202226;color:var(--ink);border:1px solid #2f3237;border-radius:6px;
padding:5px 10px;font:inherit;cursor:pointer}nav button.on{background:var(--ink);color:#111}
.act.primary{background:var(--pick);color:#111;border-color:var(--pick)}
.stat{color:var(--dim)}.spacer{flex:1}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px;padding:18px 20px}
.card{background:var(--card);border-radius:8px;overflow:hidden;cursor:pointer;
outline:2px solid transparent;transition:outline-color .12s}
.card.picked{outline-color:var(--pick)}
.frame{position:relative;background:#000;aspect-ratio:var(--ar);overflow:hidden}
.frame img,.frame video{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.frame video{opacity:0;transition:opacity .2s}.card:hover .frame video.ok{opacity:1}
.crop{position:absolute;border:1px solid rgba(255,255,255,.55);box-shadow:0 0 0 999px rgba(0,0,0,.45);pointer-events:none}
.badge{position:absolute;top:6px;left:6px;background:rgba(0,0,0,.65);padding:1px 6px;border-radius:4px;font-size:11px}
.pickmark{position:absolute;top:6px;right:6px;background:var(--pick);color:#111;font-weight:700;
padding:1px 7px;border-radius:4px;font-size:11px;display:none}.picked .pickmark{display:block}
.meta{padding:7px 9px;display:flex;flex-wrap:wrap;gap:4px 10px;color:var(--dim);font-size:11.5px}
.meta b{color:var(--ink);font-weight:500}.why{color:#d0897c}
.bar{height:3px;background:#26282c}.bar i{display:block;height:100%;background:var(--pick)}
</style></head><body>
<header><h1>__TITLE__<small>__SUB__</small></h1>
<nav id="tabs"></nav><span class="stat" id="stat"></span><span class="spacer"></span>
<label class="stat"><input type="checkbox" id="showcrop" checked> crop window</label>
<button class="act" id="auto">Select machine picks</button>
<button class="act" id="mine">Select your ranges</button>
<button class="act" id="clear">Clear picks</button>
<button class="act primary" id="export">Export picks.json</button></header>
<main id="grid"></main>
<script>
const D=__DATA__;const KEY="klonk-backdrop-picks:v2:"+D.slug;
const TRUTH=new Set(D.truth||[]);
const AUTO=new Set(D.auto||[]);
let picks=new Set(JSON.parse(localStorage.getItem(KEY)||JSON.stringify([...AUTO])));let tab="candidates";
const fw=D.frame[0],fh=D.frame[1];
function save(){localStorage.setItem(KEY,JSON.stringify([...picks]));stat()}
function tabs(){const r={};D.shots.forEach(s=>s.reject.forEach(x=>r[x]=(r[x]||0)+1));
 const t=[["candidates",D.shots.filter(s=>!s.reject.length).length],["picked",null],
  ...Object.entries(r).filter(([k])=>k!=="short"&&k!=="unread").map(([k,v])=>["reject:"+k,v])];
 const n=document.getElementById("tabs");n.innerHTML="";
 t.forEach(([k,v])=>{const b=document.createElement("button");b.textContent=k.replace("reject:","rejected: ")+(v!=null?" ("+v+")":"");
  if(k===tab)b.className="on";b.onclick=()=>{tab=k;tabs();render()};n.appendChild(b)})}
function stat(){document.getElementById("stat").textContent=picks.size+" picked · "+
 D.shots.filter(s=>picks.has(s.id)).reduce((a,s)=>a+s.dur,0).toFixed(0)+" s of source"}
function list(){if(tab==="candidates")return D.shots.filter(s=>!s.reject.length);
 if(tab==="picked")return D.shots.filter(s=>picks.has(s.id)).sort((a,b)=>a.t0-b.t0);
 const r=tab.slice(7);return D.shots.filter(s=>s.reject.includes(r)).sort((a,b)=>(b.wide||0)-(a.wide||0))}
function card(s){const c=document.createElement("div");c.className="card"+(picks.has(s.id)?" picked":"");
 const [x0,y0,x1,y1]=s.rect,aw=x1-x0,ah=y1-y0,cr=s.crop;
 const pct=v=>(100*v).toFixed(2)+"%";
 const id=String(s.id).padStart(5,"0");
 c.innerHTML=`<div class="frame" style="--ar:${aw}/${ah}"><img loading="lazy" src="thumbs/${id}.jpg">
 ${D.previews.includes(s.id)?`<video muted loop playsinline preload="none" src="previews/${id}.mp4"></video>`:""}
 <div class="crop" style="left:${pct((cr[0]-x0)/aw)};top:${pct((cr[1]-y0)/ah)};width:${pct(cr[2]/aw)};height:${pct(cr[3]/ah)}"></div>
 <span class="badge">${s.tc} · ${s.dur.toFixed(1)} s${TRUTH.has(s.id)?" · yours":""}</span><span class="pickmark">PICK</span></div>
 <div class="bar"><i style="width:${pct(Math.max(0,Math.min(1,s.score||0)))}"></i></div>
 <div class="meta"><span>score <b>${(s.score||0).toFixed(2)}</b></span><span>wide <b>${((s.wide||0)*100).toFixed(0)}%</b></span>
 <span>people <b>${((s.people||0)*100).toFixed(0)}%</b></span><span>face <b>${((s.face_frac||0)*100).toFixed(1)}%</b></span>
 ${s.speech!=null?`<span>speech <b>${(s.speech*100).toFixed(0)}%</b></span>`:""}<span>${(s.active_aspect||0).toFixed(2)}:1</span><span>pan <b>${(s.pan||0).toFixed(1)}</b></span>
 ${s.reject.length?`<span class="why">${s.reject.join(", ")}</span>`:""}</div>`;
 const v=c.querySelector("video");
 if(v){c.onmouseenter=()=>{v.play().then(()=>v.classList.add("ok")).catch(()=>{})};
  c.onmouseleave=()=>{v.pause();v.classList.remove("ok")}}
 c.onclick=()=>{picks.has(s.id)?picks.delete(s.id):picks.add(s.id);c.classList.toggle("picked");save()};
 return c}
function render(){const g=document.getElementById("grid");g.innerHTML="";list().forEach(s=>g.appendChild(card(s)))}
document.getElementById("showcrop").onchange=e=>document.body.classList.toggle("nocrop",!e.target.checked);
document.head.insertAdjacentHTML("beforeend","<style>.nocrop .crop{display:none}</style>");
document.getElementById("clear").onclick=()=>{picks.clear();save();render()};
document.getElementById("auto").onclick=()=>{picks=new Set(AUTO);save();render()};
document.getElementById("mine").onclick=()=>{picks=new Set(TRUTH);save();render()};
document.getElementById("export").onclick=()=>{
 const out={film:D.title,source:D.source,aspect:D.aspect,fps:D.fps,frame:D.frame,
  picks:D.shots.filter(s=>picks.has(s.id)).sort((a,b)=>a.t0-b.t0).map(s=>({id:s.id,t0:s.t0,t1:s.t1,
   rect:s.rect,crop:s.crop,lab_in:s.lab_in,lab_out:s.lab_out,score:s.score}))};
 const blob=new Blob([JSON.stringify(out,null,2)],{type:"application/json"});
 const a=document.createElement("a");a.href=URL.createObjectURL(blob);a.download=D.slug+"-picks.json";a.click()};
tabs();render();stat();
</script></body></html>"""


def make_preview(work: Path, s: dict) -> int:
    """5 s hover preview of a shot from the proxy, cropped to its active picture (CPU)."""
    prev = work / "sheet" / "previews"
    prev.mkdir(parents=True, exist_ok=True)
    x0, y0, x1, y1 = s["rect"]
    dur = min(5.0, s["t1"] - s["t0"] - 0.2)
    start = s["t0"] + max(0.1, (s["t1"] - s["t0"] - dur) / 2)
    tmp = prev / f"{s['id']:05d}.part.mp4"
    r = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
         "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(work / "proxy.mp4"),
         "-vf", f"crop={x1-x0}:{y1-y0}:{x0}:{y0},scale=480:-2", "-an",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "27",
         "-movflags", "+faststart", str(tmp)], capture_output=True)
    if r.returncode == 0:
        tmp.rename(prev / f"{s['id']:05d}.mp4")
    return r.returncode


def cmd_sheet(work: Path, top_n: int):
    sc = json.loads((work / "scores.json").read_text())
    sheet = work / "sheet"
    prev = sheet / "previews"
    prev.mkdir(parents=True, exist_ok=True)
    shots = [s for s in sc["shots"] if "rect" in s]
    cands = [s for s in shots if not s["reject"]][:top_n]
    # Hover previews also for the strongest rejects, so the reject rules can be audited.
    audit = sorted([s for s in shots if s["reject"]], key=lambda s: -(s.get("wide") or 0))[:60]
    todo = [s for s in cands + audit if not (prev / f"{s['id']:05d}.mp4").exists()]
    event(work, "sheet.start", previews=len(todo))
    t0 = time.time()

    with ThreadPoolExecutor(4) as ex:
        codes = list(ex.map(lambda s: make_preview(work, s), todo))
    meta = sc["meta"]
    title = Path(meta["source"]).stem
    previews = sorted(int(p.stem) for p in prev.glob("*.mp4") if ".part" not in p.name)
    data = {"title": title, "slug": work.name, "source": meta["source"],
            "aspect": meta["aspect"], "fps": sc["fps"], "frame": sc["frame"],
            "previews": previews,
            "shots": [{k: s.get(k) for k in ("id", "t0", "t1", "dur", "rect", "crop",
                       "active_aspect", "wide", "people", "face_frac", "aesthetic",
                       "pan", "score", "reject", "lab_in", "lab_out", "speech")}
                      | {"tc": fmt_tc(s["t0"])} for s in shots]}
    tp = work / "truth.json"
    data["truth"] = []
    if tp.exists():
        rngs = json.loads(tp.read_text())["ranges"]
        data["truth"] = [s["id"] for s in shots if any(
            min(s["t1"], b) - max(s["t0"], a) > 0.5 * (s["t1"] - s["t0"]) for a, b in rngs)]
    data["auto"] = [s["id"] for s in machine_picks(sc, work)]
    n_c = sum(1 for s in shots if not s["reject"])
    sub = (f"{len(sc['shots'])} shots · {n_c} candidates · crop to "
           f"{meta['aspect']:.2f}:1 · hover to preview, click to pick")
    html = (SHEET_HTML.replace("__TITLE__", title).replace("__SUB__", sub)
            .replace("__DATA__", json.dumps(data)))
    (sheet / "index.html").write_text(html)
    event(work, "sheet.finish", seconds=round(time.time() - t0),
          previews_ok=codes.count(0), previews_failed=len(codes) - codes.count(0),
          path=str(sheet / "index.html"))


# --------------------------------------------------------------------------- pick
# The machine selection. v2 scores are bimodal: a cluster of wide shots above
# ~0.6 and a mass of people shots at 0.1-0.4. CLIP wide >= 0.5 sits exactly in
# that gap on both test films (Blade Runner 64, Barry Lyndon 47), so it is the
# rule rather than a score cutoff that would drift with the weights.
PICK_WIDE = 0.5


def pick_export(sc: dict, shots: list, title: str, slug: str) -> dict:
    meta = sc["meta"]
    return {"film": title, "slug": slug, "source": meta["source"], "aspect": meta["aspect"],
            "fps": sc["fps"], "frame": sc["frame"],
            "picks": [{k: s.get(k) for k in ("id", "t0", "t1", "rect", "crop", "lab_in",
                                             "lab_out", "score")}
                      for s in sorted(shots, key=lambda s: s["t0"])]}


# Studio and distributor logos open most films (M&C 2026-11-29: Miramax's Manhattan waterfront
# was picked as a "wide" shot at 26 s). They run 15-20 s each, two to four of them, between black
# gaps; measured logo sequences ended by 66 s (M&C, Blade Runner, Barry Lyndon, Dune). Nothing that
# starts before film_start is picked. A film with a longer run of logos, or one that opens on its
# best shot, sets meta.json "film_start" (seconds) by hand.
HEAD_GUARD_S = 90.0


def film_start(work: Path) -> float:
    """Read the live meta.json, not scores.json's copy, so a hand-set film_start applies at once."""
    return float(json.loads((work / "meta.json").read_text()).get("film_start", HEAD_GUARD_S))


def machine_picks(sc: dict, work: Path) -> list:
    t = film_start(work)
    return [s for s in sc["shots"] if not s["reject"] and (s.get("wide") or 0) >= PICK_WIDE
            and s["t0"] >= t]


def cmd_pick(work: Path):
    sc = json.loads((work / "scores.json").read_text())
    sel = machine_picks(sc, work)
    out = pick_export(sc, sel, Path(sc["meta"]["source"]).stem, work.name)
    (work / "machine-picks.json").write_text(json.dumps(out, indent=2))
    src = sum(s["t1"] - s["t0"] for s in sel)
    head = [s["id"] for s in sc["shots"] if not s["reject"] and (s.get("wide") or 0) >= PICK_WIDE
            and s["t0"] < film_start(work)]
    event(work, "pick.finish", rules=sc.get("rules"), wide_min=PICK_WIDE, shots=len(sel),
          source_s=round(src), film_start=film_start(work), dropped_head=head)


# --------------------------------------------------------------------------- segments
# Cut each picked shot out of the SOURCE, frame-accurate, for the Resolve build.
# No handles beyond the shot: past a cut is the neighbouring shot, and a dissolve
# into it would flash unrelated footage. The build keeps its dissolve frames
# inside each clip instead (at 4x, a 1 s dissolve costs 0.125 s of source a side).
GUARD_FRAMES = 2                      # trim off the cut-detector's +-1 frame slop


REEL_FACTOR = 4.0                     # must match backdrop_resolve.py's factor / max_play / dissolve
REEL_MAX_PLAY_S = 15.0
REEL_DISSOLVE_S = 1.0


def reel_seconds(p: dict, fps: float) -> float:
    """On-screen seconds this pick will take in the Resolve reel."""
    src = p["t1"] - p["t0"] - 2 * GUARD_FRAMES / fps
    return min(src * REEL_FACTOR, REEL_MAX_PLAY_S)


def budget_picks(picks: list, budget_s: float, fps: float) -> tuple[list, float]:
    """Best-scoring picks that fit a reel of budget_s on screen, back in film order.
    Each join's dissolve overlaps its two shots, so it is subtracted once per join."""
    chosen, total = [], 0.0
    for p in sorted(picks, key=lambda p: -(p.get("score") or 0)):
        d = reel_seconds(p, fps) - (REEL_DISSOLVE_S if chosen else 0.0)
        if total + d <= budget_s:
            chosen.append(p)
            total += d
    return sorted(chosen, key=lambda p: p["t0"]), total


def cmd_segments(work: Path, limit: int | None, picks_file: Path | None,
                 budget_min: float | None = None, spec_name: str = "segments.json",
                 frame: str = "fill", aspect: float = DEFAULT_ASPECT):
    sc = json.loads((work / "scores.json").read_text())
    meta, pr = sc["meta"], sc["meta"]["probe"]
    pf = picks_file or work / "machine-picks.json"
    picks = json.loads(pf.read_text())["picks"]
    if limit:
        picks = sorted(sorted(picks, key=lambda p: -(p.get("score") or 0))[:limit],
                       key=lambda p: p["t0"])
    if budget_min:
        n_all = len(picks)
        picks, reel_s = budget_picks(picks, budget_min * 60, pr["fps"])
        event(work, "segments.budget", budget_min=budget_min, picks_in=n_all,
              picks_out=len(picks), reel_s=round(reel_s, 1))
    seg_dir = work / "segments"
    seg_dir.mkdir(exist_ok=True)
    fps = pr["fps"]
    k = pr["width"] / sc["frame"][0]                  # proxy px -> source px
    if pr["hdr"]:
        venc = ["-c:v", "hevc_nvenc", "-profile:v", "main10", "-pix_fmt", "p010le",
                "-color_primaries", "bt2020", "-color_trc", "smpte2084",
                "-colorspace", "bt2020nc"]
    else:
        venc = ["-c:v", "hevc_nvenc", "-pix_fmt", "yuv420p"]
    venc += ["-preset", "p6", "-rc", "vbr", "-cq", "14", "-b:v", "0", "-tag:v", "hvc1"]
    event(work, "segments.start", shots=len(picks), picks=pf.name)
    t0w = time.time()
    out, failed = [], 0
    for p in picks:
        a = p["t0"] + GUARD_FRAMES / fps
        b = p["t1"] - GUARD_FRAMES / fps
        nframes = int(round((b - a) * fps))
        f = seg_dir / f"{p['id']:05d}.mov"
        if not f.exists():
            tmp = seg_dir / f"{p['id']:05d}.part.mov"
            r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                                "-ss", f"{a:.4f}", "-i", meta["source"], "-map", "0:v:0",
                                "-frames:v", str(nframes), *venc, "-an", str(tmp)],
                               capture_output=True, text=True)
            if r.returncode != 0:
                failed += 1
                event(work, "segments.fail", id=p["id"], err=r.stderr.strip()[-200:])
                continue
            tmp.rename(f)
        got = int(subprocess.run(
            ["ffprobe", "-v", "error", "-count_packets", "-select_streams", "v:0",
             "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", str(f)],
            capture_output=True, text=True).stdout.strip().split(",")[0] or 0)
        cx, cy, cw, ch = refit_crop(p["crop"], p.get("rect") or [0, 0, *sc["frame"]], aspect)
        out.append({"id": p["id"], "file": f.name, "src_t0": round(a, 4), "src_t1": round(b, 4),
                    "frames": got, "frames_expected": nframes, "fps": fps,
                    "src_w": pr["width"], "src_h": pr["height"], "hdr": pr["hdr"],
                    "crop_src": [round(cx * k), round(cy * k), round(cw * k), round(ch * k)],
                    "lab_in": p.get("lab_in"), "lab_out": p.get("lab_out"),
                    "score": p.get("score")})
    (work / spec_name).write_text(json.dumps(
        {"film": Path(meta["source"]).stem, "slug": work.name, "aspect": round(aspect, 4),
         "fps": fps, "frame": frame, "segments": out}, indent=2))
    short = [s["id"] for s in out if s["frames"] != s["frames_expected"]]
    event(work, "segments.finish", seconds=round(time.time() - t0w), ok=len(out),
          failed=failed, frame_mismatch=len(short),
          source_s=round(sum(s["src_t1"] - s["src_t0"] for s in out), 1))


# --------------------------------------------------------------------------- embed / theme
# Themes are reels you name in words ("spinners flying through the city", "crowded
# street markets"). Every shot that is long enough is ranked by CLIP against the words,
# so a theme reaches shots the wide-shot pick rule never keeps (crowds are "people").
CLIP_MODEL = ("ViT-L-14", "laion2b_s32b_b82k")
THEME_BASELINE = ["a frame from a movie", "a scene from a film", "a still image from a motion picture"]
THEME_TEMPLATES = ["{}", "a film still of {}", "a cinematic shot of {}"]


def load_clip():
    import open_clip
    import torch
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    model, _, pre = open_clip.create_model_and_transforms(CLIP_MODEL[0], pretrained=CLIP_MODEL[1],
                                                          device=dev)
    model.eval()
    return model, pre, open_clip.get_tokenizer(CLIP_MODEL[0]), dev


def cmd_embed(work: Path):
    """CLIP vector per shot -> embeddings.npz. The score stage writes it as it scores;
    for films scored before that, this embeds the sheet thumbnails instead."""
    out = work / "embeddings.npz"
    if out.exists():
        print(f"embeddings exist: {out}")
        return
    import numpy as np
    import torch
    from PIL import Image
    sc = json.loads((work / "scores.json").read_text())
    thumbs = work / "sheet" / "thumbs"
    ids = [s["id"] for s in sc["shots"] if "short" not in s["reject"]
           and (thumbs / f"{s['id']:05d}.jpg").exists()]
    event(work, "embed.start", shots=len(ids), source="thumbs")
    t0 = time.time()
    model, pre, _, dev = load_clip()
    vecs = []
    with torch.no_grad():
        for i in range(0, len(ids), 32):
            x = torch.stack([pre(Image.open(thumbs / f"{j:05d}.jpg").convert("RGB"))
                             for j in ids[i:i + 32]]).to(dev)
            f = model.encode_image(x).float()
            vecs.append((f / f.norm(dim=-1, keepdim=True)).cpu().numpy())
    np.savez_compressed(out, ids=np.array(ids), vectors=np.concatenate(vecs).astype(np.float16),
                        model="/".join(CLIP_MODEL), source="thumbs")
    event(work, "embed.finish", seconds=round(time.time() - t0), shots=len(ids), device=dev)


def theme_slug(query: str) -> str:
    return "-".join("".join(c if c.isalnum() else " " for c in query.lower()).split())[:40]


def cmd_theme(work: Path, query: str, name: str | None, top: int, allow_dialogue: bool,
              min_margin: float = 0.0, fill: str | None = None, budget_min: float = 6.0):
    """Rank every shot against QUERY; write themes/<name>/picks.json + index.html."""
    import numpy as np
    import torch
    if not query:
        sys.exit("theme needs --query")
    name = name or theme_slug(query)
    sc = json.loads((work / "scores.json").read_text())
    shots = {s["id"]: s for s in sc["shots"]}
    emb = np.load(work / "embeddings.npz")
    ids, vec = [int(i) for i in emb["ids"]], emb["vectors"].astype(np.float32)
    model, _, tok, dev = load_clip()

    def text_vec(lines):
        with torch.no_grad():
            t = model.encode_text(tok(lines).to(dev)).float()
            t = t / t.norm(dim=-1, keepdim=True)
            m = t.mean(0)
            return (m / m.norm()).cpu().numpy()
    base = text_vec(THEME_BASELINE)
    keep_out = {"short", "text"} | (set() if allow_dialogue else {"dialogue"})

    def rank(words):
        # Margin over a generic "film frame" prompt: how much MORE the shot looks like
        # the words than like any movie frame. Raw cosine is dominated by "it's a film".
        margin = vec @ text_vec([tpl.format(words) for tpl in THEME_TEMPLATES]) - vec @ base
        r = [(float(m), i) for m, i in zip(margin, ids) if not (set(shots[i]["reject"]) & keep_out)]
        return sorted(r, reverse=True)
    ranked = rank(query)
    # A shot that looks LESS like the theme than like any film frame never joins it.
    hits = [h for h in ranked[:top] if h[0] > min_margin]
    role = {i: "core" for _, i in hits}
    # FILL (optional): a broader mood query tops the reel up to budget_min. Core shots
    # rank above every fill shot (score 1 + margin), so the budget always keeps them all.
    if fill:
        for m, i in rank(fill)[:top]:
            if i not in role and m > min_margin:
                hits.append((m, i))
                role[i] = "fill"
    tdir = work / "themes" / name
    tdir.mkdir(parents=True, exist_ok=True)
    sel = []
    for m, i in hits:
        s = dict(shots[i])
        # budget_picks keeps the highest scores first: every core shot outranks every fill.
        s["score"] = round(1.0 + m if role[i] == "core" else m, 4)
        sel.append(s)
    out = pick_export(sc, sel, Path(sc["meta"]["source"]).stem, work.name)
    for pk in out["picks"]:
        pk["role"] = role[pk["id"]]
    out.update({"theme": query, "fill": fill, "theme_name": name, "allow_dialogue": allow_dialogue,
                "core": sum(1 for r in role.values() if r == "core"),
                "fill_shots": sum(1 for r in role.values() if r == "fill")})
    (tdir / "picks.json").write_text(json.dumps(out, indent=2))
    missing = [shots[i] for _, i in hits
               if not (work / "sheet" / "previews" / f"{i:05d}.mp4").exists()]
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(lambda s: make_preview(work, s), missing))
    reel, reel_s = budget_picks(sel, budget_min * 60, sc["fps"])
    in_reel = {p["id"] for p in reel}
    cards = []
    for rank, (m, i) in enumerate(hits, 1):
        s = shots[i]
        vid = (f'<video muted loop playsinline preload="none" src="../../sheet/previews/{i:05d}.mp4"></video>'
               if (work / "sheet" / "previews" / f"{i:05d}.mp4").exists() else "")
        cards.append(f'<div class="c{" r" if i in in_reel else ""}"><div class="f">'
                     f'<img loading="lazy" src="../../sheet/thumbs/{i:05d}.jpg">{vid}</div>'
                     f'<span>{role[i].upper()} #{rank} · {m:+.3f} · {fmt_tc(s["t0"])} · {s["t1"]-s["t0"]:.1f}s'
                     f'{" · " + ",".join(s["reject"]) if s["reject"] else ""}</span></div>')
    (tdir / "index.html").write_text(
        "<!doctype html><meta charset=utf-8><title>" + query + "</title><style>"
        "body{background:#111;color:#ccc;font:13px system-ui;margin:18px}h1{font-size:18px}"
        ".g{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:8px}"
        ".c{background:#1b1b1b;border-radius:4px;padding:4px;border:2px solid transparent}"
        ".c.r{border-color:#d9a441}.f{position:relative}.f img,.f video{width:100%;display:block;border-radius:3px}"
        ".f video{position:absolute;inset:0;height:100%;object-fit:cover;opacity:0}.c:hover video{opacity:1}"
        "span{display:block;padding:3px 2px;color:#999}</style>"
        f"<h1>{work.name}: “{query}”</h1><p>{len(hits)} best matches of {len(ranked)} shots, ranked by "
        f"margin over a generic film frame. Gold border: the {len(reel)} shots of a {budget_min:g}-minute reel "
        f"({reel_s/60:.1f} min). Hover to play.</p><div class=g>" + "".join(cards) + "</div>"
        "<script>document.querySelectorAll('.c').forEach(c=>{const v=c.querySelector('video');"
        "if(v){c.onmouseenter=()=>v.play();c.onmouseleave=()=>v.pause()}})</script>")
    event(work, "theme.finish", theme=repr(query), theme_name=name, ranked=len(ranked), top=len(hits),
          margin_top=round(hits[0][0], 3) if hits else None,
          margin_at_top=round(hits[-1][0], 3) if hits else None,
          reel_shots=len(reel), reel_core=sum(1 for p in reel if role[p["id"]] == "core"),
          reel_s=round(reel_s), previews_made=len(missing), path=str(tdir / "index.html"))


# --------------------------------------------------------------------------- eval
def parse_tc(s: str) -> float:
    parts = [float(p) for p in s.strip().split(":")]
    sec = 0.0
    for p in parts:
        sec = sec * 60 + p
    return sec


def parse_ranges(spec: str, open_tail: float) -> list[list[float]]:
    """'3:16-4:16,7:40-8:45,16:19-' -> [[196,256],[460,525],[979,1069]]."""
    out = []
    for chunk in spec.split(","):
        a, _, b = chunk.strip().partition("-")
        t0 = parse_tc(a)
        out.append([t0, parse_tc(b) if b.strip() else t0 + open_tail])
    return out


def cmd_eval(work: Path, spec: str | None, open_tail: float):
    """Score the scorer against the captain's hand-picked time ranges.

    A shot counts as captain-picked when most of it lies inside a range. Reports
    recall (picked shots that survived the hard rejects), each miss with its
    reason, and the candidate rank of each hit. Ranges persist in truth.json and
    seed the contact sheet's picks.
    """
    tp = work / "truth.json"
    if spec:
        tp.write_text(json.dumps({"ranges": parse_ranges(spec, open_tail), "spec": spec}))
    if not tp.exists():
        sys.exit("no ranges: pass --ranges once to create truth.json")
    ranges = json.loads(tp.read_text())["ranges"]
    sc = json.loads((work / "scores.json").read_text())
    shots = sc["shots"]
    cands = [s for s in shots if not s["reject"]]
    rank = {s["id"]: i + 1 for i, s in enumerate(cands)}

    def inside(s):
        for a, b in ranges:
            ov = min(s["t1"], b) - max(s["t0"], a)
            if ov > 0.5 * (s["t1"] - s["t0"]):
                return True
        return False

    truth = sorted((s for s in shots if inside(s)), key=lambda s: s["t0"])
    hits = [s for s in truth if not s["reject"]]
    long_truth = [s for s in truth if "short" not in s["reject"]]
    min_shot = sc.get("min_shot", 3.0)
    print(f"RULES  {sc.get('rules', 'v1')}")
    print(f"TRUTH  {len(truth)} shots in {len(ranges)} ranges "
          f"({sum(b - a for a, b in ranges):.0f} s); {len(long_truth)} are >= {min_shot:g} s")
    for s in truth:
        status = f"rank {rank[s['id']]:>4}/{len(cands)}" if not s["reject"] else \
            "REJECT " + ",".join(s["reject"])
        extra = "" if "wide" not in s else (
            f" wide {s['wide']:.2f} people {s['people']:.2f} face {s['face_frac']*100:.1f}%"
            f" score {s['score']:.2f}")
        print(f"  {fmt_tc(s['t0'])} {s['t1']-s['t0']:5.1f}s #{s['id']:<5} {status}{extra}")
    recall = len(hits) / len(long_truth) if long_truth else 0.0
    ranks = sorted(rank[s["id"]] for s in hits)
    median_rank = ranks[len(ranks) // 2] if ranks else None
    event(work, "eval.finish", rules=sc.get("rules", "v1"), min_shot=min_shot, truth=len(truth), eligible=len(long_truth), hits=len(hits),
          recall=round(recall, 3), median_rank=median_rank, candidates=len(cands))


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["plan", "proxy", "shots", "score", "sheet", "run",
                                      "eval", "speech", "rules", "pick", "segments",
                                      "embed", "theme"])
    ap.add_argument("--rules", dest="rules_version", choices=["v1", "v2"], default="v2",
                    help="rules: which reject/score rules to apply (default %(default)s)")
    ap.add_argument("--ranges", help="eval: hand-picked ranges, e.g. '3:16-4:16,16:19-'")
    ap.add_argument("--open-tail", type=float, default=90.0,
                    help="eval: length assumed for an open range like '16:19-'")
    ap.add_argument("source", nargs="?")
    ap.add_argument("--work", required=True, type=Path)
    ap.add_argument("--aspect", type=float, default=DEFAULT_ASPECT,
                    help="display aspect to crop-fill (default %(default).3f)")
    ap.add_argument("--top", type=int, default=PREVIEW_TOP_N,
                    help="hover previews for the top N candidates")
    ap.add_argument("--min-shot", type=float, default=MIN_SHOT_SECONDS,
                    help="score: shortest source shot considered, seconds (default %(default)s)")
    ap.add_argument("--limit", type=int, help="segments: only the top N picks (a trial reel)")
    ap.add_argument("--picks", type=Path, help="segments: picks file (default machine-picks.json)")
    ap.add_argument("--query", help="theme: what the reel is OF, in words")
    ap.add_argument("--name", help="theme: folder name under themes/ (default from the query)")
    ap.add_argument("--fill", help="theme: broader mood query that tops the reel up around the core")
    ap.add_argument("--min-margin", type=float, default=0.0,
                    help="theme: keep shots at least this much closer to the theme than to a film frame")
    ap.add_argument("--allow-dialogue", action="store_true",
                    help="theme: keep shots with dialogue (rejected by default)")
    ap.add_argument("--frame", choices=["fill", "letterbox"], default="fill",
                    help="segments: reel framing for the Resolve build; fill crops each shot to the "
                         "screen, letterbox keeps the film's whole frame with bars")
    ap.add_argument("--spec-name", default="segments.json",
                    help="segments: name of the spec written beside segments/ (one per reel)")
    ap.add_argument("--budget", type=float, metavar="MIN",
                    help="segments: keep the best picks that fit a reel of MIN minutes on screen")
    a = ap.parse_args()
    globals()["MIN_SHOT_SECONDS"] = a.min_shot
    a.work.mkdir(parents=True, exist_ok=True)
    if a.stage in ("plan", "proxy", "run") and not a.source:
        ap.error(f"{a.stage} needs SOURCE")
    if a.stage == "plan":
        cmd_plan(a.source, a.work, a.aspect)
    if a.stage in ("proxy", "run"):
        if not (a.work / "meta.json").exists():
            cmd_plan(a.source, a.work, a.aspect)
        cmd_proxy(a.source, a.work)
    if a.stage in ("shots", "run"):
        cmd_shots(a.work)
    if a.stage in ("score", "run"):
        cmd_score(a.work)
    if a.stage in ("sheet", "run"):
        cmd_sheet(a.work, a.top)
    if a.stage == "segments":
        cmd_segments(a.work, a.limit, a.picks, a.budget, a.spec_name, a.frame, a.aspect)
    if a.stage == "embed":
        cmd_embed(a.work)
    if a.stage == "theme":
        cmd_theme(a.work, a.query, a.name, a.top if a.top != PREVIEW_TOP_N else 60, a.allow_dialogue,
                  a.min_margin, a.fill, a.budget or 6.0)
    if a.stage == "pick":
        cmd_pick(a.work)
    if a.stage == "speech":
        cmd_speech(a.work)
    if a.stage == "rules":
        cmd_rules(a.work, a.rules_version)
    if a.stage == "eval":
        cmd_eval(a.work, a.ranges, a.open_tail)


if __name__ == "__main__":
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            sys.exit(f"missing {tool}")
    main()
