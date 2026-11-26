// Klonk techno groovebox: the sequencer and every drum voice, running in the audio
// thread (AudioWorkletProcessor) so timing counts samples, not page timers.
const LEVELS = [0, 4, 10, 18, 28];          // keystrokes in the sentence for each layer (the riser starts at the last)

// The groove is a mini-notation program (mini.js, loaded into this scope first):
// one bar per line, each line unlocked by that many keystrokes in the sentence.
// This default reproduces the original groove; the settings editor can replace it.
const DEFAULT_PATTERN = [
    '0  : bd*4',
    '4  : [~ oh]*4',
    '10 : ~ cp ~ cp',
    '10 : [~ hh]*8',
    '18 : [~ a1 a1 a1] [~ a1 <a1 c2> a1] [~ a1 a1 a1] [~ a1 a2 a1]',
].join('\n');
const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
const noise = () => Math.random() * 2 - 1;

class SVF {                                    // Zavalishin TPT state-variable filter
    constructor() { this.ic1 = 0; this.ic2 = 0; this.set(1000, 0.7); }
    set(fc, q) {
        const g = Math.tan(Math.PI * clamp(fc, 20, sampleRate * 0.45) / sampleRate), k = 1 / q;
        this.k = k; this.a1 = 1 / (1 + g * (g + k)); this.a2 = g * this.a1; this.a3 = g * this.a2;
    }
    run(x) {
        const v3 = x - this.ic2, v1 = this.a1 * this.ic1 + this.a2 * v3, v2 = this.ic2 + this.a2 * this.ic1 + this.a3 * v3;
        this.ic1 = 2 * v1 - this.ic1; this.ic2 = 2 * v2 - this.ic2;
        this.low = v2; this.band = v1; this.high = x - this.k * v1 - v2;
        return this;
    }
}

class Kick {
    constructor(vel, big) { this.t = 0; this.ph = 0; this.vel = vel; this.len = big ? 0.9 : 0.56; this.lo = big ? 38 : 44; }   // deep and round: thump
    tick(dt) {
        const t = this.t; this.t += dt;
        const f = this.lo + 110 * Math.exp(-t / 0.028);
        this.ph += 2 * Math.PI * f * dt;
        const click = t < 0.003 ? noise() * 0.5 * (1 - t / 0.003) : 0;
        return this.vel * (Math.sin(this.ph) * Math.exp(-t / (this.len * 0.42)) + click);
    }
    get done() { return this.t > this.len * 2.2; }
}
class Hat {
    constructor(vel, open) { this.t = 0; this.vel = vel; this.dec = open ? 0.09 : 0.018; this.f = new SVF(); this.f.set(8200, 0.8); }
    tick(dt) { this.t += dt; return this.vel * this.f.run(noise()).high * Math.exp(-this.t / this.dec); }
    get done() { return this.t > this.dec * 6; }
}
class Clap {
    constructor(vel) { this.t = 0; this.vel = vel; this.f = new SVF(); this.f.set(1250, 1.4); }
    tick(dt) {
        const t = this.t; this.t += dt;
        let env = Math.exp(-t / 0.11);
        for (const b of [0, 0.011, 0.022]) if (t >= b && t < b + 0.008) env = Math.max(env, Math.exp(-(t - b) / 0.004) * 1.4);
        return this.vel * this.f.run(noise()).band * env * 2.2;
    }
    get done() { return this.t > 0.6; }
}
class Snare {
    constructor(vel) { this.t = 0; this.ph = 0; this.vel = vel; this.f = new SVF(); this.f.set(1900, 0.9); }
    tick(dt) {
        const t = this.t; this.t += dt; this.ph += 2 * Math.PI * 190 * dt;
        return this.vel * (this.f.run(noise()).band * 1.6 * Math.exp(-t / 0.06) + Math.sin(this.ph) * 0.5 * Math.exp(-t / 0.03));
    }
    get done() { return this.t > 0.35; }
}
class Shaker {
    constructor(vel) { this.t = 0; this.vel = vel; this.f = new SVF(); this.f.set(6500 + Math.random() * 2500, 0.9); }
    tick(dt) { this.t += dt; return this.vel * this.f.run(noise()).high * Math.exp(-this.t / 0.012); }
    get done() { return this.t > 0.08; }
}
class Rim {
    constructor(vel) { this.t = 0; this.ph = 0; this.vel = vel; this.f = new SVF(); this.f.set(2400, 4); }
    tick(dt) { const t = this.t; this.t += dt; this.ph += 2 * Math.PI * 1700 * dt; return this.vel * (this.f.run(noise()).band * 2 + Math.sin(this.ph) * 0.4) * Math.exp(-t / 0.012); }
    get done() { return this.t > 0.08; }
}
class Cowbell {
    constructor(vel) { this.t = 0; this.a = 0; this.b = 0; this.vel = vel; this.f = new SVF(); this.f.set(2600, 2); }
    tick(dt) {
        const t = this.t; this.t += dt; this.a = (this.a + 540 * dt) % 1; this.b = (this.b + 800 * dt) % 1;
        const sq = (this.a < 0.5 ? 1 : -1) + (this.b < 0.5 ? 1 : -1);
        return this.vel * this.f.run(sq).band * Math.exp(-t / 0.09) * 1.5;
    }
    get done() { return this.t > 0.5; }
}
class Bass {
    constructor(hz, vel, filter) { this.t = 0; this.ph = 0; this.hz = hz; this.vel = vel; this.f = filter; }
    tick(dt) {
        const t = this.t; this.t += dt; this.ph = (this.ph + this.hz * dt) % 1;
        const saw = this.ph * 2 - 1;
        const env = Math.min(1, t / 0.003) * Math.exp(-t / 0.13);
        return this.vel * env * this.f.run(saw).low;
    }
    get done() { return this.t > 0.6; }
}
class Stab {                                    // dub chord stab: slow attack, long ring, shared filter
    constructor(hz, vel, filter) { this.t = 0; this.ph = 0; this.hz = hz; this.vel = vel; this.f = filter; }
    tick(dt) {
        const t = this.t; this.t += dt; this.ph = (this.ph + this.hz * dt) % 1;
        const saw = this.ph * 2 - 1, tri = 1 - 4 * Math.abs(this.ph - 0.5);
        const env = Math.min(1, t / 0.05) * Math.exp(-t / 0.6);
        return this.vel * env * this.f.run(saw * 0.55 + tri * 0.5).low;
    }
    get done() { return this.t > 2.2; }
}

class Impact {                                  // POW: crash, sub drop, and a big kick
    constructor(vel) { this.t = 0; this.ph = 0; this.vel = vel; this.f = new SVF(); this.f.set(5200, 0.6); this.kick = new Kick(1, true); }
    tick(dt) {
        const t = this.t; this.t += dt;
        this.ph += 2 * Math.PI * (34 + 30 * Math.exp(-t / 0.25)) * dt;
        const crash = this.f.run(noise()).high * Math.exp(-t / 0.75) * 0.55;
        const sub = Math.sin(this.ph) * Math.exp(-t / 0.7) * 0.8;
        return this.vel * (crash + sub + this.kick.tick(dt));
    }
    get done() { return this.t > 3.5; }
}
class Scratch {
    constructor() { this.t = 0; this.f = new SVF(); }
    tick(dt) {
        const t = this.t; this.t += dt;
        this.f.set(700 + 1600 * Math.abs(Math.sin(t * 2 * Math.PI * 9)), 3);
        return this.f.run(noise()).band * 0.9 * Math.sin(Math.PI * clamp(t / 0.2, 0, 1));
    }
    get done() { return this.t > 0.2; }
}

class Sample {                                  // one sampled drum hit, linearly interpolated
    constructor(data, vel, rate) { this.d = data; this.pos = 0; this.vel = vel; this.rate = rate; }
    tick() {
        const k = this.pos | 0, f = this.pos - k;
        this.pos += this.rate;
        if (k + 1 >= this.d.length) return 0;
        return this.vel * (this.d[k] * (1 - f) + this.d[k + 1] * f);
    }
    get done() { return this.pos + 1 >= this.d.length; }
}

class Comb {                                    // one damped feedback comb; four make the small room
    constructor(ms) { this.buf = new Float32Array(Math.max(1, Math.round(ms / 1000 * sampleRate))); this.i = 0; this.lp = 0; }
    tick(x) {
        const y = this.buf[this.i];
        this.lp += (y - this.lp) * 0.35;
        this.buf[this.i] = x + this.lp * 0.5;
        this.i = (this.i + 1) % this.buf.length;
        return y;
    }
}

class Techno extends AudioWorkletProcessor {
    constructor() {
        super();
        this.dt = 1 / sampleRate;
        this.voices = []; this.bassVoices = [];
        this.swing = 50; this.feel = 'modern';   // a program's swing/feel directives replace these
        this.kit = null; this.bank = null; this.bankRate = 44100;   // sampled kits arrive in a 'bank' message
        this.bassKit = null; this.basses = null;                    // sampled bass notes ("bass :" directive)
        this.leadKit = null; this.leads = null;                     // sampled lead notes ("lead :" directive)
        this.roomL = [new Comb(24.7), new Comb(36.1)];   // different tunings per side: a stereo room
        this.roomR = [new Comb(29.3), new Comb(41.9)];
        this.running = false; this.bpm = 124; this.target = 124;
        this.bpmLo = 118; this.bpmHi = 128;          // a program's "bpm : lo hi" line replaces these
        this.step = 0; this.toStep = 0; this.bar = 0;
        this.keys = 0; this.ioi = 0.3; this.lastKeyMs = 0; this.lastKeyAt = 0; this.now = 0;
        this.idleBars = 0; this.dropBars = 0; this.breakBars = 0; this.breakPending = false; this.riseBars = 0; this.fresh = true;
        this.held = false; this.volume = 0.7; this.duck = 0; this.energy = 0;
        this.bassFilter = new SVF(); this.cutoff = 300; this.cutoffTarget = 300;
        this.riser = new SVF(); this.riserGain = 0; this.riserFc = 300; this.riserTime = 0;
        this.program = globalThis.Mini ? globalThis.Mini.parseProgram(DEFAULT_PATTERN).lines : [];
        this.queue = []; this.barPos = 0;
        this.port.onmessage = (e) => this.message(e.data);
    }
    get intensity() {
        if (this.dropBars > 0) return 4;
        let i = 0; for (let k = 0; k < LEVELS.length; k++) if (this.keys >= LEVELS[k]) i = k;
        return i;
    }
    message(m) {
        if (m.type === 'program') {
            this.program = m.lines || (globalThis.Mini ? globalThis.Mini.parseProgram(DEFAULT_PATTERN).lines : []);
            this.bpmLo = m.bpm ? m.bpm.lo : 118; this.bpmHi = m.bpm ? m.bpm.hi : 128;
            this.swing = m.swing || 50; this.feel = m.feel || 'modern'; this.kit = m.kit || null; this.bassKit = m.bass || null; this.leadKit = m.lead || null;
            this.target = clamp(this.target, this.bpmLo, this.bpmHi);
            if (!this.running) this.bpm = this.target;                   // between grooves, jump; mid-groove, ease at the bar
            this.port.postMessage({ type: 'program', lines: this.program.length });
        }
        else if (m.type === 'key') {
            const dt = (m.ms - this.lastKeyMs) / 1000;
            if (this.lastKeyMs && dt < 2.5) this.ioi = this.ioi * 0.75 + clamp(dt, 0.08, 0.8) * 0.25;
            this.lastKeyMs = m.ms; this.lastKeyAt = this.now; this.idleBars = 0;
            // Typing speed sweeps the program's tempo range: a dance pulse, not a caffeine rush.
            this.target = this.bpmLo + (this.bpmHi - this.bpmLo) * clamp((0.45 - this.ioi) / 0.35, 0, 1);
            this.keys++;
            // The per-keystroke tick: the kit's ghost shaker when one is loaded
            // (a synthesized hiss sticks out next to sampled drums), else synthesis.
            const drums = this.kit && this.bank && this.bank[this.kit];
            if (drums && drums.sh && drums.sh.g) {
                this.addVoice(new Sample(drums.sh.g, 0.7 + Math.random() * 0.3,
                    (this.bankRate / sampleRate) * (0.97 + Math.random() * 0.06)), (Math.random() - 0.5) * 0.5, 0.1);
            } else this.addVoice(new Shaker(0.16 + Math.random() * 0.08), (Math.random() - 0.5) * 0.5, 0.1);
            if (!this.running) { this.running = true; this.step = 0; this.toStep = 0; this.bar = 0; this.fresh = true; this.bpm = this.target; }
        } else if (m.type === 'pow') {
            const size = 0.55 + 0.45 * (this.intensity / 4);
            this.addVoice(new Impact(size), 0, 0.25);
            this.dropBars = this.intensity >= 2 ? 2 : 1;
            this.keys = 0; this.riseBars = 0; this.idleBars = 0; this.lastKeyAt = this.now;
            this.running = true; this.bar = 0; this.fresh = false;            // POW is the new downbeat (step 0)
            this.step = 1; this.toStep = this.samplesPerStep(); this.startBar(true);
            this.duck = 1;
        } else if (m.type === 'break') { this.breakPending = true; this.lastKeyAt = this.now; }
        else if (m.type === 'scratch') { this.addVoice(new Scratch(), 0, 0.15); this.lastKeyAt = this.now; }
        else if (m.type === 'bank') { this.bank = m.kits || null; this.basses = m.basses || null; this.leads = m.leads || null; this.bankRate = m.rate || 44100; }
        else if (m.type === 'held') { this.held = m.on; }
        else if (m.type === 'volume') { this.volume = m.v; }
        else if (m.type === 'stop') { this.running = false; this.voices = []; this.bassVoices = []; this.keys = 0; this.dropBars = 0; this.riserGain = 0; }
        else if (m.type === 'status') {
            this.port.postMessage({ type: 'status', running: this.running, bpm: +this.bpm.toFixed(1), intensity: this.intensity,
                keys: this.keys, bar: this.bar, step: this.step, dropBars: this.dropBars, voices: this.voices.length + this.bassVoices.length,
                time: this.now, pos: this.barPos / (this.samplesPerStep() * 16),   // fraction through the bar, for the editor's playhead
                levelDb: +(10 * Math.log10(this.energy + 1e-12)).toFixed(1) });
        }
    }
    samplesPerStep() { return sampleRate * 60 / this.bpm / 4; }
    barLine() {
        this.bar++;
        this.bpm += (this.target - this.bpm) * 0.25;              // ease tempo changes in gently at the bar
        if (this.dropBars > 0) { this.dropBars--; if (this.dropBars === 0) this.keys = 0; }
        this.breakBars = this.breakPending ? 1 : 0; this.breakPending = false;   // comma: the next bar drops the kick
        if (this.intensity === 4 && this.dropBars === 0) this.riseBars++; else this.riseBars = 0;
        const quietBars = (this.now - this.lastKeyAt) * this.bpm / 240;
        if (quietBars >= 1 && this.dropBars === 0) {
            this.idleBars++;
            const lvl = Math.max(0, this.intensity - 1);
            this.keys = Math.min(this.keys, LEVELS[lvl]);
            if (this.idleBars >= 4) this.running = false;
        }
    }
    // Lay out this bar's pattern events, in samples from the bar line. Swing
    // delays every other sixteenth to its pair's swing%; the modern feel adds
    // ±3 ms of wobble to everything except the downbeat, which stays nailed.
    startBar(skipDownbeat) {
        const bar = this.samplesPerStep() * 16, drop = this.dropBars > 0, brk = this.breakBars > 0;
        this.queue = []; this.barPos = 0;
        const sw = this.swing, human = this.feel !== 'classic';
        for (const line of this.program) {
            if (!drop && this.keys < line.unlock) continue;
            for (const e of globalThis.Mini.cycleEvents(line.tree, this.bar)) {
                if (skipDownbeat && e.start === 0 && e.v === 'bd') continue;   // POW's impact is the downbeat kick
                if (brk && (e.v === 'bd' || globalThis.Mini.noteToMidi(e.v) !== null)) continue;   // a break drops kick and bass
                let t = e.start;
                if (sw > 50) {
                    const s16 = t * 16, i16 = Math.round(s16);
                    if (Math.abs(s16 - i16) < 0.02 && (i16 & 1) === 1) t = (i16 - 1 + sw / 50) / 16;
                }
                let at = t * bar;
                if (human && t > 0) at += (Math.random() * 2 - 1) * 0.003 * sampleRate;
                this.queue.push({ at: Math.max(0, at), v: e.v, vel: e.vel || 1 });
            }
        }
        this.queue.sort((x, y) => x.at - y.at);
    }
    // Voices carry a stereo place and a room send; the classic feel pins
    // everything center, dry, and at written velocity — the tight machine mix.
    addVoice(o, pan, send) {
        if (this.feel === 'classic') { pan = 0; send = 0; }
        const t = (clamp(pan, -1, 1) + 1) * Math.PI / 4;
        this.voices.push({ o, gl: Math.cos(t) * 1.414, gr: Math.sin(t) * 1.414, send });
    }
    fire(v, vel) {
        const g = (vel || 1) * (this.feel === 'classic' ? 1 : 0.92 + Math.random() * 0.16);
        const r = () => Math.random() - 0.5;
        // A sampled kit (the pattern's "kit :" directive) voices the drums; the
        // velocity layer carries the dynamics, so only the human jitter scales
        // here. Anything the kit lacks falls through to the synthesized voice.
        const drums = this.kit && this.bank && this.bank[this.kit];
        if (drums && drums[v]) {
            const layer = drums[v][(vel || 1) > 1.05 ? 'a' : (vel || 1) < 0.95 ? 'g' : 'n'] || drums[v].n;
            if (layer) {
                const human = this.feel === 'classic' ? 1 : 0.96 + Math.random() * 0.08;
                const rate = (this.bankRate / sampleRate) * (this.feel === 'classic' ? 1 : 0.985 + Math.random() * 0.03);
                const pans = { bd: 0, sd: 0.16, cp: 0.2, hh: 0.22, oh: -0.18, sh: 0.6, rim: -0.25, cb: 0.25 };
                const sends = { bd: 0, sd: 0.5, cp: 0.6, hh: 0.1, oh: 0.3, sh: 0.1, rim: 0.35, cb: 0.2 };
                const pan = (v === 'sd' || v === 'cp' || v === 'sh') ? r() * pans[v] : pans[v];
                this.addVoice(new Sample(layer, human, rate), pan, sends[v]);
                if (v === 'bd') this.duck = 1;
                return;
            }
        }
        switch (v) {
            case 'bd': this.addVoice(new Kick(0.95 * g, false), 0, 0); this.duck = 1; break;
            case 'sd': case 'sn': this.addVoice(new Snare(0.3 * g), r() * 0.16, 0.5); break;
            case 'cp': this.addVoice(new Clap(0.5 * g), r() * 0.2, 0.6); break;
            case 'hh': this.addVoice(new Hat(0.14 * g, false), 0.22, 0.1); break;
            case 'oh': this.addVoice(new Hat(0.32 * g, true), -0.18, 0.3); break;
            case 'sh': this.addVoice(new Shaker(0.2 * g), r() * 0.6, 0.1); break;
            case 'rim': this.addVoice(new Rim(0.3 * g), -0.25, 0.35); break;
            case 'cb': this.addVoice(new Cowbell(0.22 * g), 0.25, 0.2); break;
            default: {
                const m = globalThis.Mini.noteToMidi(v);
                if (m === null) break;
                // With a lead chosen, c3 (MIDI 48) and up is the lead's register:
                // melody over the ducked bass, with a little room on it.
                const lk = m >= 48 && this.leadKit && this.leads && this.leads[this.leadKit];
                if (lk) {
                    const src = Math.max(48, Math.min(84, 48 + 3 * Math.round((m - 48) / 3)));
                    if (lk[src]) {
                        const rate = Math.pow(2, (m - src) / 12) * (this.bankRate / sampleRate);
                        this.addVoice(new Sample(lk[src], 0.8 * (vel || 1), rate), (Math.random() - 0.5) * 0.24, 0.3);
                        break;
                    }
                }
                // Sampled bass (the "bass :" directive): nearest rendered note,
                // repitched. It shares the bassVoices path, so the sidechain
                // duck still makes room for the kick. No directive, or a style
                // the bank lacks, keeps the synth squelch bass (acid's voice).
                // "bass : stab" is a synthesized style, not a bank: a dub
                // chord stab, root plus a quieter fifth, still through the
                // held-key filter so the bloom survives.
                if (this.bassKit === 'stab') {
                    const hz = 440 * Math.pow(2, (m - 69) / 12);
                    this.bassVoices.push(new Stab(hz, 0.5 * (vel || 1), this.bassFilter));
                    this.bassVoices.push(new Stab(hz * 1.5, 0.28 * (vel || 1), this.bassFilter));
                    break;
                }
                const bk = this.bassKit && this.basses && this.basses[this.bassKit];
                if (bk) {
                    const src = Math.max(26, Math.min(50, 26 + 2 * Math.round((m - 26) / 2)));
                    const data = bk[src];
                    if (data) {
                        const rate = Math.pow(2, (m - src) / 12) * (this.bankRate / sampleRate);
                        this.bassVoices.push(new Sample(data, 0.9 * (vel || 1), rate));
                        break;
                    }
                }
                this.bassVoices.push(new Bass(440 * Math.pow(2, (m - 69) / 12), 0.55 * (vel || 1), this.bassFilter));
            }
        }
    }
    trigger(s) {
        if (s === 0) {
            if (this.fresh) this.fresh = false; else this.barLine();
            if (this.running) this.startBar(false);
        }
        if (!this.running) return;
        const I = this.intensity, drop = this.dropBars > 0;
        if (I === 4 && !drop) {                                     // the build: snare roll under the riser
            const every = this.riseBars >= 2 ? 1 : this.riseBars === 1 ? 2 : 4;
            if (s % every === 0) this.addVoice(new Snare(0.18 + 0.06 * Math.min(3, this.riseBars) + s * 0.006), (Math.random() - 0.5) * 0.2, 0.5);
        }
    }
    process(inputs, outputs) {
        const out = outputs[0], L = out[0], R = out[1] || out[0];
        const I = this.intensity;
        this.cutoffTarget = 260 + 260 * I + (this.held ? 1400 : 0) + (this.dropBars > 0 ? 900 : 0);
        this.cutoff += (this.cutoffTarget - this.cutoff) * 0.08;
        // Resonance follows the squelch: gentle while the filter sits low and
        // closed (a high Q there is a boomy honk), biting when keys open it.
        this.bassFilter.set(this.cutoff, this.held ? 5.5 : this.bassKit === 'stab' ? 1.8 : 3.2);
        // The riser is a broad low-passed noise whoosh: 300 Hz to 6 kHz over two bars,
        // then, if no drop comes, it eases away by bar four instead of hanging there.
        const rising = I === 4 && this.dropBars === 0 && this.running;
        this.riserTime = rising ? this.riserTime + L.length / sampleRate : 0;
        const bar = 240 / this.bpm, sweep = Math.min(1, this.riserTime / (2 * bar));
        const fadeAway = clamp((this.riserTime - 3 * bar) / bar, 0, 1);
        this.riserFc = 300 * Math.pow(20, sweep);
        this.riserGain += ((rising ? 0.11 * sweep * (1 - fadeAway) : 0) - this.riserGain) * 0.02;
        this.riser.set(this.riserFc, 0.7);
        for (let i = 0; i < L.length; i++) {
            this.now += this.dt;
            if (this.running) {
                this.toStep -= 1;
                if (this.toStep <= 0) { this.trigger(this.step); this.step = (this.step + 1) % 16; this.toStep += this.samplesPerStep(); }
                while (this.queue.length && this.queue[0].at <= this.barPos) { const q = this.queue.shift(); this.fire(q.v, q.vel); }
                this.barPos += 1;
            }
            let mixL = 0, mixR = 0, bass = 0, send = 0;
            for (let v = this.voices.length - 1; v >= 0; v--) {
                const e = this.voices[v], x = e.o.tick(this.dt);
                mixL += x * e.gl; mixR += x * e.gr; send += x * e.send;
                if (e.o.done) this.voices.splice(v, 1);
            }
            for (let v = this.bassVoices.length - 1; v >= 0; v--) { const x = this.bassVoices[v]; bass += x.tick(this.dt); if (x.done) this.bassVoices.splice(v, 1); }
            this.duck *= 0.9993;                                   // sidechain pump: bass ducks under each kick
            const bassOut = bass * (1 - 0.8 * this.duck);
            mixL += bassOut; mixR += bassOut;
            if (this.riserGain > 0.001) { const rs = this.riser.run(noise()).low * this.riserGain; mixL += rs; mixR += rs; }
            // The small room behind snares, claps, and open hats (fed per-voice by
            // `send`) takes the dry drum-machine edge off; the classic feel sends nothing.
            mixL += (this.roomL[0].tick(send) + this.roomL[1].tick(send)) * 0.14;
            mixR += (this.roomR[0].tick(send) + this.roomR[1].tick(send)) * 0.14;
            const preL = Math.tanh(mixL * 0.9), preR = Math.tanh(mixR * 0.9);
            const mono = (preL + preR) * 0.5;
            this.energy = this.energy * 0.9995 + mono * mono * 0.0005;    // pre-volume level, ~50 ms window
            L[i] = preL * this.volume; R[i] = preR * this.volume;
        }
        return true;
    }
}
registerProcessor('klonk-techno', Techno);
