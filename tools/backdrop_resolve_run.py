#!/usr/bin/env python3
"""
backdrop_resolve_run.py - drive backdrop_resolve.py from a shell, no MCP needed.

Run it on the machine where DaVinci Resolve Studio is open (external scripting
needs Studio, with Preferences > System > General > External scripting using:
Local). It connects to the running Resolve, runs one action of backdrop_resolve.py,
and prints one line: RESULT {json}.

    backdrop_resolve_run.py build  --spec DIR/segments.json --timeline full
    backdrop_resolve_run.py render --spec DIR/segments.json
    backdrop_resolve_run.py status --spec DIR/segments.json
    backdrop_resolve_run.py wait   --spec DIR/segments.json [--poll 600]

`render` renders the project's current timeline (the one `build` just made).
`wait` polls until the newest render job is Complete, Failed or Cancelled and
exits 0 only for Complete. `build` exits non-zero unless every segment became a
timeline clip with its speed applied and every join got its transition.

Extra builder options (factor, fps, width, height, max_play, dissolve, dip,
dip_de, edge_fade, media, render_codec, quality = render bitrate in kbit/s, default 40000)
pass through as --opt key=value. A non-default fps renders in its own project ("... 23.976p"),
so pass the same --opt fps to render, status and wait.
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
API_PATHS = {
    "darwin": ("/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting",
               "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so"),
    "linux": ("/opt/resolve/Developer/Scripting", "/opt/resolve/libs/Fusion/fusionscript.so"),
    "win32": (r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting",
              r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll"),
}


def connect():
    api, lib = API_PATHS.get(sys.platform, API_PATHS["linux"])
    os.environ.setdefault("RESOLVE_SCRIPT_API", api)
    os.environ.setdefault("RESOLVE_SCRIPT_LIB", lib)
    sys.path.append(os.path.join(os.environ["RESOLVE_SCRIPT_API"], "Modules"))
    import DaVinciResolveScript as dvr
    r = dvr.scriptapp("Resolve")
    if r is None:
        sys.exit("RESOLVE_UNREACHABLE: is Resolve Studio open with external scripting set to Local?")
    return r


def run_action(resolve, opts: dict) -> dict:
    g = {"resolve": resolve, "OPTS": opts, "__name__": "backdrop_resolve"}
    exec(open(os.path.join(HERE, "backdrop_resolve.py")).read(), g)
    return dict(g["result"])


def check_build(res: dict, n_segments: int) -> list:
    log = res.get("log", [])
    clips = [e for e in log if "error" not in e]
    problems = [f"{e['id']}: {e['error']}" for e in log if "error" in e]
    problems += [f"{e['id']}: speed not applied" for e in clips if not e.get("speed_ok")]
    problems += [f"{e['id']}: {e['transition']}" for e in clips
                 if str(e.get("transition", "")).startswith("FAILED")]
    if len(clips) != n_segments:
        problems.append(f"{len(clips)} clips placed of {n_segments} segments")
    if sum(1 for e in clips if e.get("transition")) != max(len(clips) - 1, 0):
        problems.append("a join is missing its transition")
    return problems


def summarize(res: dict) -> dict:
    out = {k: v for k, v in res.items() if k != "log"}
    if "log" in res:
        kinds = {}
        for e in res["log"]:
            k = e.get("transition")
            if k:
                kinds[k] = kinds.get(k, 0) + 1
        out["clips"] = sum(1 for e in res["log"] if "error" not in e)
        out["transitions"] = kinds
        # Resolve's GetItemListInTrack counts transitions as items; "items" is not "clips".
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["build", "render", "status", "wait", "stop", "busy"])
    ap.add_argument("--spec", help="segments.json of the reel (not needed for busy)")
    ap.add_argument("--timeline", default="reel")
    ap.add_argument("--poll", type=float, default=600)
    ap.add_argument("--opt", action="append", default=[], help="builder option key=value")
    a = ap.parse_args()
    opts = {"spec": a.spec, "timeline": a.timeline}
    for kv in a.opt:
        k, _, v = kv.partition("=")
        opts[k] = v
    resolve = connect()

    if a.action == "busy":
        # Resolve-wide and read-only: never opens a project, so it is safe to ask while
        # another reel renders (status/build/render switch to the reel's own project).
        p = resolve.GetProjectManager().GetCurrentProject()
        busy = bool(p and p.IsRenderingInProgress())
        print("RESULT " + json.dumps({"project": p.GetName() if p else None, "rendering": busy}))
        sys.exit(0)
    if not a.spec:
        ap.error(f"{a.action} needs --spec")

    if a.action == "wait":
        while True:
            try:
                res = run_action(resolve, {**opts, "action": "status"})
            except RuntimeError as e:
                if "RESOLVE_BUSY" not in str(e):
                    raise
                # Another reel's project is rendering, so ours is not; look again later.
                print(f"WAIT {time.strftime('%H:%M:%S')} {e}", flush=True)
                time.sleep(a.poll)
                continue
            jobs = res.get("jobs") or []
            job = jobs[-1] if jobs else {}
            st = job.get("JobStatus")
            print(f"WAIT {time.strftime('%H:%M:%S')} {job.get('name')} {st} "
                  f"{job.get('CompletionPercentage')}% eta_min="
                  f"{round((job.get('EstimatedTimeRemainingInMs') or 0) / 60000)}", flush=True)
            if st in ("Complete", "Failed", "Cancelled") or not jobs:
                print("RESULT " + json.dumps(job))
                sys.exit(0 if st == "Complete" else 1)
            time.sleep(a.poll)

    res = run_action(resolve, {**opts, "action": a.action})
    print("RESULT " + json.dumps(summarize(res), default=str))
    if a.action == "build":
        n = len(json.load(open(a.spec))["segments"])
        problems = check_build(res, n)
        if problems:
            print("BUILD_PROBLEMS " + json.dumps(problems))
            sys.exit(1)
    if a.action == "render" and not res.get("started"):
        sys.exit(1)


if __name__ == "__main__":
    main()
