#!/usr/bin/env python3
"""The drum-kit audition bench: hear every GeneralUser GS drum kit playing the
DJ booth's real grooves, to pick kits (and hunt clunkers) by ear.

    python3 tools/drum_bench.py            # render (first run), serve, open

Renders all seven GM kits (not just the shipped three) into
~/.cache/klonk/drum-bench/, builds a one-page sequencer over them, serves it
locally, and opens the browser. Re-render after changing levels: --rerender.
Ship a chosen kit by adding it to KITS in tools/build_drums.py, rebuilding
techno-samples.js, and naming it in a pattern's "kit :" line.
"""
import http.server
import json
import os
import socketserver
import subprocess
import sys
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import instruments as I                                     # noqa: E402
from generate import write_wav                              # noqa: E402
from build_drums import LEVELS, NOTES, TRIMS, VELS                 # noqa: E402  (one balance, bench and ship)

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
BENCH = os.path.expanduser("~/.cache/klonk/drum-bench")
KITS = {"standard": 0, "room": 8, "power": 16, "electronic": 24, "tr-808": 25, "jazz": 32, "brush": 40}
SETS = ["techno-build", "classic-house", "block-party", "reggaeton", "dub-techno", "big-beat", "acid-rave"]
PORT = 8743

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Klonk kit audition</title>
<style>
body{margin:auto;background:#141519;color:#e8e9ee;font:15px/1.5 -apple-system,system-ui,sans-serif;padding:28px 20px;max-width:880px}
h1{font-size:24px;margin:0 0 4px}p{color:#9a9db0;margin:4px 0 18px}
h2{font-size:13px;text-transform:uppercase;letter-spacing:.6px;color:#9a9db0;margin:22px 0 8px}
.chips{display:flex;flex-wrap:wrap;gap:8px}
button{font:inherit;border:1px solid #33353f;border-radius:999px;background:#1d1f26;color:#cdd0da;padding:7px 15px;cursor:pointer}
button:hover{background:#262935}
button[aria-pressed=true]{background:#2d3f6b;border-color:#5b82d8;color:#fff;font-weight:600}
#play{border-radius:10px;padding:10px 26px;font-weight:700;background:#3a66c4;border-color:#3a66c4;color:#fff;margin-top:22px}
.pads{display:grid;grid-template-columns:repeat(8,1fr);gap:8px;max-width:560px}
.pads button{border-radius:9px;padding:12px 0;font:600 13px ui-monospace,Menlo,monospace}
#status{color:#9a9db0;font-size:13px;margin-top:10px;min-height:20px}
</style></head><body>
<h1>Klonk kit audition</h1>
<p>Real sampled percussion from GeneralUser GS. Pick a kit and a groove; the bench plays the set's actual pattern (swing, accents, bass) at the middle of its tempo range. The shipped kits are tr-808, electronic, and power; the rest are here for comparison shopping.</p>
<h2>Kit</h2><div class="chips" id="kits"></div>
<h2>Groove</h2><div class="chips" id="grooves"></div>
<button id="play">Play</button>
<div id="status">Pick a kit to load its sounds.</div>
<h2>Single hits (current kit)</h2><div class="pads" id="pads"></div>
<script>__MINI__</script>
<script>
'use strict';
const KITS=__KITS__,NAMES=__NAMES__,GROOVES=__GROOVES__;
const $=id=>document.getElementById(id);
let ctx,kit=null,groove='block-party',buffers={},playing=false,timer=null,bar=0,nextBar=0,prog=null;
function ensureCtx(){if(!ctx)ctx=new (window.AudioContext||window.webkitAudioContext)({latencyHint:'interactive'});if(ctx.state==='suspended')ctx.resume();return ctx}
async function loadKit(k){
 ensureCtx();kit=k;buffers={};status('Loading '+k+'…');
 const jobs=[];
 for(const n of NAMES)for(const v of ['g','n','a'])
  jobs.push(fetch('kits/'+k+'/'+n+'-'+v+'.wav').then(r=>r.arrayBuffer()).then(b=>ctx.decodeAudioData(b)).then(buf=>{buffers[n+'-'+v]=buf}));
 await Promise.all(jobs);status(k+' loaded.');paint();
}
function hit(name,vel,when){
 const v=vel>1.05?'a':vel<0.95?'g':'n';
 const buf=buffers[name+'-'+v];if(!buf)return;
 const src=ctx.createBufferSource();src.buffer=buf;
 const g=ctx.createGain();g.gain.value=0.9;
 const pan=ctx.createStereoPanner();
 pan.pan.value={hh:0.22,oh:-0.18,rim:-0.25,cb:0.25}[name]??(name==='sh'?(Math.random()-0.5)*0.6:(Math.random()-0.5)*0.12);
 src.connect(g);g.connect(pan);pan.connect(ctx.destination);
 src.start(when);
}
function bass(midi,vel,when){
 const o=ctx.createOscillator();o.type='sawtooth';o.frequency.value=440*Math.pow(2,(midi-69)/12);
 const f=ctx.createBiquadFilter();f.type='lowpass';f.frequency.value=460;f.Q.value=5;
 const g=ctx.createGain();g.gain.setValueAtTime(0.0001,when);
 g.gain.exponentialRampToValueAtTime(0.3*vel,when+0.004);
 g.gain.exponentialRampToValueAtTime(0.0001,when+0.3);
 o.connect(f);f.connect(g);g.connect(ctx.destination);o.start(when);o.stop(when+0.35);
}
function scheduleBar(at,barLen,n){
 const sw=prog.swing||50;
 for(const line of prog.lines){
  for(const e of Mini.cycleEvents(line.tree,n)){
   let t=e.start;
   if(sw>50){const s16=t*16,i16=Math.round(s16);if(Math.abs(s16-i16)<0.02&&(i16&1)===1)t=(i16-1+sw/50)/16}
   const when=at+t*barLen+(prog.feel==='classic'?0:(Math.random()*2-1)*0.003);
   const m=Mini.noteToMidi(e.v);
   if(m!==null)bass(m,e.vel||1,when);else hit(e.v,e.vel||1,when);
  }
 }
}
function tick(){
 const bpm=prog.bpm?(prog.bpm.lo+prog.bpm.hi)/2:124,barLen=240/bpm;
 while(nextBar<ctx.currentTime+0.15){scheduleBar(nextBar,barLen,bar);bar++;nextBar+=barLen}
}
function start(){
 if(!kit||!prog)return;
 ensureCtx();playing=true;bar=0;nextBar=ctx.currentTime+0.08;
 timer=setInterval(tick,30);$('play').textContent='Stop';
}
function stop(){playing=false;clearInterval(timer);$('play').textContent='Play'}
function setGroove(s){groove=s;prog=Mini.parseProgram(GROOVES[s]);bar=0;paint()}
function status(t){$('status').textContent=t}
function paint(){
 for(const b of $('kits').children)b.setAttribute('aria-pressed',String(b.dataset.k===kit));
 for(const b of $('grooves').children)b.setAttribute('aria-pressed',String(b.dataset.g===groove));
}
for(const k of KITS){const b=document.createElement('button');b.textContent=k;b.dataset.k=k;b.onclick=()=>loadKit(k);$('kits').append(b)}
for(const s in GROOVES){const b=document.createElement('button');b.textContent=s;b.dataset.g=s;b.onclick=()=>setGroove(s);$('grooves').append(b)}
for(const n of NAMES){const b=document.createElement('button');b.textContent=n;b.onclick=()=>{if(kit){ensureCtx();hit(n,1,ctx.currentTime)}};$('pads').append(b)}
setGroove('block-party');
$('play').onclick=()=>playing?stop():start();
</script></body></html>"""


def render():
    for kit, program in KITS.items():
        d = os.path.join(BENCH, "kits", kit)
        os.makedirs(d, exist_ok=True)
        for name, midi in NOTES.items():
            for layer, (vel, scale) in VELS.items():
                path = os.path.join(d, f"{name}-{layer}.wav")
                if os.path.exists(path) and "--rerender" not in sys.argv:
                    continue
                tail = 0.9 if name in ("oh", "cb") else 0.45
                write_wav(path, I.gm(program, [(0, midi, 0.1, vel)],
                                     level=LEVELS[name] * scale * TRIMS.get((kit, name), 1.0), drums=True, tail=tail))
        print(f"  {kit} ready")


def build_page():
    mini = open(os.path.join(ROOT, "Klonk.spoon", "performer", "mini.js")).read()
    grooves = {s: open(os.path.join(ROOT, "Klonk.spoon", "sounds", s, "pattern.txt")).read() for s in SETS}
    page = PAGE.replace("__MINI__", mini).replace("__KITS__", json.dumps(list(KITS)))
    page = page.replace("__NAMES__", json.dumps(list(NOTES))).replace("__GROOVES__", json.dumps(grooves))
    open(os.path.join(BENCH, "index.html"), "w").write(page)


def main():
    os.makedirs(BENCH, exist_ok=True)
    render()
    build_page()
    os.chdir(BENCH)
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", PORT), http.server.SimpleHTTPRequestHandler) as httpd:
        url = f"http://localhost:{PORT}/"
        print(f"bench at {url}  (Ctrl-C to stop)")
        webbrowser.open(url)
        httpd.serve_forever()


if __name__ == "__main__":
    main()
