// Techno performer regressions, run headlessly against the real worklet code:
//   node tests/techno_test.js
// Drives the AudioWorkletProcessor with simulated typing and checks the build-up,
// tempo, drop, idle stop, and that the output never clips.
const fs = require('fs');
const path = require('path');
require(path.join(__dirname, '..', 'Klonk.spoon', 'performer', 'mini.js'));   // the worklet scope loads mini.js first
const src = fs.readFileSync(path.join(__dirname, '..', 'Klonk.spoon', 'performer', 'techno-worklet.js'), 'utf8');

global.sampleRate = 44100;
let last, Proc;
global.AudioWorkletProcessor = class { constructor() { this.port = { postMessage: (m) => { last = m; } }; } };
global.registerProcessor = (_, cls) => { Proc = cls; };
eval(src);

let checks = 0;
const same = (a, b, label) => { checks++; if (a !== b) throw new Error(`${label}: expected ${b}, got ${a}`); };
const truthy = (a, label) => same(!!a, true, label);

const p = new Proc();
const block = 128 / sampleRate;
let peak = 0, energy = 0, frames = 0;
function run(seconds) {
    for (let i = 0, n = Math.round(seconds / block); i < n; i++) {
        const L = new Float32Array(128), R = new Float32Array(128);
        p.process([], [[L, R]]);
        for (const x of L) { peak = Math.max(peak, Math.abs(x)); energy += x * x; frames++; }
    }
}
const status = () => { p.message({ type: 'status' }); return last; };
const levelDb = () => { const db = 10 * Math.log10(energy / Math.max(1, frames) + 1e-12); energy = 0; frames = 0; return db; };

run(0.5);
same(levelDb() < -100, true, 'silent before typing');
same(status().running, false, 'idle before typing');

let ms = 0;
const seen = new Set();
for (let i = 1; i <= 36; i++) {
    ms += 180; p.message({ type: 'key', ms }); run(0.18);
    seen.add(status().intensity);
}
for (const level of [1, 2, 3, 4]) truthy(seen.has(level), `build reaches layer ${level}`);
const s = status();
same(s.intensity, 4, 'a long sentence ends at the riser');
truthy(s.bpm >= 118 && s.bpm <= 128, `the tempo stays in the dance range (got ${s.bpm})`);

p.message({ type: 'pow' });
run(0.05);
same(status().dropBars, 2, 'POW starts a two-bar drop');
same(status().keys, 0, 'POW resets the sentence');
run(4.0);
same(status().dropBars, 0, 'the drop ends after two bars');
same(status().intensity, 0, 'after the drop the next sentence builds from the kick');

run(12);
same(status().running, false, 'four quiet bars stop the groove');
levelDb(); run(0.5);
same(levelDb() < -100, true, 'silent after stopping');

p.message({ type: 'key', ms: ms += 5000 });
run(0.3);
same(status().running, true, 'a new keystroke restarts the kick');
p.message({ type: 'break' }); run(3);
truthy(status().running, 'a comma break keeps the groove alive');
p.message({ type: 'stop' }); run(0.2);
same(status().running, false, 'stop silences immediately');

// The riser must not hang: typing on at full build, it fades within four bars.
const q = new Proc(); let t2 = 0;
const runQ = (sec) => { for (let i = 0, n = Math.round(sec / block); i < n; i++) { const L = new Float32Array(128), R = new Float32Array(128); q.process([], [[L, R]]); } };
for (let i = 1; i <= 40; i++) { t2 += 180; q.message({ type: 'key', ms: t2 }); runQ(0.18); }
truthy(q.riserGain > 0.03, `riser audible during the build (gain ${q.riserGain.toFixed(3)})`);
truthy(q.riserFc <= 6000.5, `riser stays below 6 kHz (got ${q.riserFc.toFixed(0)})`);
for (let i = 1; i <= 40; i++) { t2 += 180; q.message({ type: 'key', ms: t2 }); runQ(0.18); }
truthy(q.riserGain < 0.01, `riser eases away when no drop comes (gain ${q.riserGain.toFixed(3)})`);
truthy(peak < 1.0, `output never clips (peak ${peak.toFixed(2)})`);
// Patterns: record what fires, tagged with its bar, and count whole bars exactly.
function record(proc, bars) {
    const fired = [];
    const orig = proc.fire.bind(proc);
    proc.fire = (v) => { fired.push({ bar: proc.bar, v }); orig(v); };
    const len = 240 / proc.bpm;
    for (let i = 0, n = Math.ceil(bars * len / block); i < n; i++) { const L = new Float32Array(128), R = new Float32Array(128); proc.process([], [[L, R]]); }
    proc.fire = orig;
    return fired;
}
const count = (fired, bar, v) => fired.filter((e) => e.bar === bar && e.v === v).length;
const d = new Proc();
d.message({ type: 'key', ms: 100 });
let fired = record(d, 1.5);
same(count(fired, 0, 'bd'), 4, 'default pattern: four kicks in the first bar');
same(fired.some((e) => e.v === 'cp'), false, 'claps wait for their unlock');
for (let i = 0; i < 12; i++) d.message({ type: 'key', ms: 200 + i * 150 });
const next = d.bar + 1;
fired = record(d, 2);
same(count(fired, next, 'cp'), 2, 'claps join at ten keystrokes');
const c = new Proc();
c.message({ type: 'program', lines: globalThis.Mini.parseProgram('0 : bd(3,8)\n0 : cb*2').lines });
c.message({ type: 'key', ms: 100 });
fired = record(c, 1.5);
same(count(fired, 0, 'bd'), 3, 'a custom Euclidean kick replaces the groove');
same(count(fired, 0, 'cb'), 2, 'cowbell plays');
c.message({ type: 'key', ms: 300 }); c.message({ type: 'break' });
const breakBar = c.bar + 1;
fired = record(c, 2);
same(count(fired, breakBar, 'bd'), 0, 'a comma break drops the kick for a bar');
same(count(fired, breakBar, 'cb'), 2, 'the break keeps the rest of the groove');

// A program's bpm directive moves the whole tempo range (block-party breaks live
// at 90-104, not in the techno band), and clearing the program restores both the
// default groove and the default band.
const b = new Proc();
const slow = globalThis.Mini.parseProgram('bpm : 90 104\n0 : bd ~ ~ bd');
b.message({ type: 'program', lines: slow.lines, bpm: slow.bpm });
let bms = 0;
for (let i = 1; i <= 12; i++) { bms += 120; b.message({ type: 'key', ms: bms }); }   // fast typing -> top of the range
b.message({ type: 'status' });
truthy(last.bpm >= 90 && last.bpm <= 104, `bpm directive holds the tempo in 90-104 (got ${last.bpm})`);
for (let i = 1; i <= 8; i++) { bms += 700; b.message({ type: 'key', ms: bms }); }    // slow typing -> bottom of the range
const lo = b.target;
truthy(lo >= 90 && lo <= 97, `slow typing sinks toward the low end (target ${lo.toFixed(1)})`);
b.message({ type: 'program', lines: null, bpm: null });
truthy(b.bpmLo === 118 && b.bpmHi === 128, 'an empty program restores the default band');
b.message({ type: 'key', ms: bms += 200 });
fired = record(b, 1.2);
same(count(fired, b.bar, 'bd') > 0 || fired.some((e) => e.v === 'bd'), true, 'an empty program restores the default kicks');

// Swing delays every other sixteenth; accents raise a voice's velocity; the
// classic feel turns off humanize, pan, and room so techno-build stays exact.
const w = new Proc();
const swung = globalThis.Mini.parseProgram('swing : 66\nfeel : classic\n0 : [~ hh ~ ~] ~ ~ ~');
w.message({ type: 'program', lines: swung.lines, bpm: swung.bpm, swing: swung.swing, feel: swung.feel });
w.message({ type: 'key', ms: 100 });
{
    const L = new Float32Array(128), R = new Float32Array(128);
    w.process([], [[L, R]]);                                    // first block lays out the bar
}
const hhAt = w.queue.concat([{ v: 'none' }]).find((q) => q.v === 'hh');
truthy(hhAt, 'swung hat queued');
const sixteenths = hhAt.at / w.samplesPerStep();
truthy(Math.abs(sixteenths - 1.32) < 0.05, `swing 66 lands the off-sixteenth at 1.32 (got ${sixteenths.toFixed(2)})`);

const a = new Proc();
const acc = globalThis.Mini.parseProgram('feel : classic\n0 : bd^*1');
a.message({ type: 'program', lines: acc.lines, bpm: null, swing: null, feel: acc.feel });
a.fire('bd', 1.35);
truthy(a.voices[0].o.vel > 1.2, `accent raises the kick velocity (got ${a.voices[0].o.vel.toFixed(2)})`);
truthy(Math.abs(a.voices[0].gl - a.voices[0].gr) < 1e-9, 'classic feel stays centered');
same(a.voices[0].send, 0, 'classic feel sends nothing to the room');
a.message({ type: 'program', lines: acc.lines, bpm: null, swing: null, feel: 'modern' });
a.fire('cp', 1);
truthy(a.voices[1].send > 0, 'modern feel sends claps to the room');

// A sampled kit (the "kit :" directive plus a delivered bank) voices the drums;
// a missing kit or drum falls back to the synthesized voice; bass stays synth.
const k = new Proc();
const kitProg = globalThis.Mini.parseProgram('kit : power\n0 : bd a1');
k.message({ type: 'bank', rate: 44100, kits: { power: { bd: { n: new Float32Array(256).fill(0.5) } } } });
k.message({ type: 'program', lines: kitProg.lines, bpm: null, swing: null, feel: 'classic', kit: kitProg.kit });
k.fire('bd', 1);
truthy(k.voices[0].o.d instanceof Float32Array, 'kit drum plays the sample');
same(k.duck, 1, 'a sampled kick still pumps the sidechain');
k.fire('sd', 1);
truthy(k.voices[1].o.f !== undefined, 'a drum the kit lacks falls back to synthesis');
k.fire('a1', 1);
same(k.bassVoices.length, 1, 'bass notes stay synthesized under a kit');
k.message({ type: 'program', lines: kitProg.lines, bpm: null, swing: null, feel: 'classic', kit: 'missing-kit' });
k.fire('bd', 1);
truthy(!(k.voices[2].o.d instanceof Float32Array), 'an unknown kit falls back to synthesis');

// Sampled bass: the "bass :" directive plays the nearest rendered note repitched,
// through the same ducked path; no directive keeps the synth squelch bass.
const sb = new Proc();
sb.message({ type: 'bank', rate: 44100, kits: {}, basses: { fingered: { 40: new Float32Array(512).fill(0.4), 42: new Float32Array(512).fill(0.4) } } });
sb.message({ type: 'program', lines: kitProg.lines, bpm: null, swing: null, feel: 'classic', kit: null, bass: 'fingered' });
sb.fire('e2', 1);                                              // e2 = MIDI 40, exact grid note
truthy(sb.bassVoices[0].d instanceof Float32Array, 'sampled bass plays from the bank');
truthy(Math.abs(sb.bassVoices[0].rate - 1) < 1e-9, 'an exact grid note plays unpitched');
sb.fire('f2', 1);                                              // MIDI 41 -> nearest grid note is 42
truthy(Math.abs(sb.bassVoices[1].rate - Math.pow(2, -1 / 12)) < 1e-9, 'a between note repitches from its neighbor');
sb.message({ type: 'program', lines: kitProg.lines, bpm: null, swing: null, feel: 'classic', kit: null, bass: null });
sb.fire('e2', 1);
truthy(!(sb.bassVoices[2].d instanceof Float32Array), 'no bass directive keeps the synth bass');
sb.message({ type: 'program', lines: kitProg.lines, bpm: null, swing: null, feel: 'classic', kit: null, bass: 'stab' });
const before = sb.bassVoices.length;
sb.fire('a2', 1);
same(sb.bassVoices.length - before, 2, 'a stab fires root and fifth');
truthy(Math.abs(sb.bassVoices[before + 1].hz / sb.bassVoices[before].hz - 1.5) < 1e-9, 'the second stab partial is a fifth up');
// A lead instrument: with "lead :" set, c3 and up plays the sampled lead
// (a pattern voice, not a bass voice); below c3 stays on the bass path.
const ld = new Proc();
ld.message({ type: 'bank', rate: 44100, kits: {}, basses: {}, leads: { piano: { 57: new Float32Array(256).fill(0.3) } } });
ld.message({ type: 'program', lines: kitProg.lines, bpm: null, swing: null, feel: 'classic', kit: null, bass: null, lead: 'piano' });
ld.fire('a3', 1);                                              // a3 = MIDI 57, on the grid
truthy(ld.voices.length === 1 && ld.voices[0].o.d instanceof Float32Array, 'lead notes play the sampled instrument');
same(ld.bassVoices.length, 0, 'a lead note is not a bass voice');
ld.fire('a2', 1);
same(ld.bassVoices.length, 1, 'below c3 stays on the bass');
console.log(`techno tests: ${checks} passed`);
