-- Layered ambience: scene parsing, the player's layering, volume, events, and stop.
-- Run from the repo root: lua tests/ambience_test.lua
local passed = 0
local function same(a, b, label)
  assert(a == b, ("%s: expected %s, got %s"):format(label, tostring(b), tostring(a)))
  passed = passed + 1
end

local tmp = os.tmpname(); os.remove(tmp); os.execute("mkdir -p " .. tmp)
local function write(name, text) local f = assert(io.open(tmp .. "/" .. name, "w")); f:write(text); f:close() end

-- hs stubs: sounds record what is done to them; timers are fired by hand.
local sounds, timers, logs = {}, {}, {}
hs = {
  printf = function(fmt, ...) logs[#logs + 1] = fmt:format(...) end,
  fs = { attributes = function(p, field)
    local f = io.open(p, "r"); if not f then return nil end; f:close()
    return field == "mode" and "file" or { mode = "file" }
  end },
  sound = { getByFile = function(path)
    local s = { path = path, vol = nil, playing = false, looped = false, at = 0 }
    function s:loopSound(v) self.looped = v end
    function s:volume(v) self.vol = v end
    function s:duration() return 60 end
    function s:currentTime(t) self.at = t end
    function s:play() self.playing = true; return true end
    function s:isPlaying() return self.playing end
    function s:stop() self.playing = false end
    sounds[#sounds + 1] = s
    return s
  end },
  timer = { doAfter = function(t, fn)
    local timer = { after = t, fn = fn, stopped = false }
    function timer:stop() self.stopped = true end
    timers[#timers + 1] = timer
    return timer
  end },
}

local obj = {}
function obj:_ambientFile(name, audioOnly)   -- the library: rain and forest files, a "loop" scene
  if name == "rain" or name == "forest" then return "/lib/" .. name .. ".mp3" end
  if name == "loop" and not audioOnly then return "/lib/loop.scene" end
end
local M = dofile("Klonk.spoon/ambience.lua")(obj)

-- Parsing
local scene = assert(M.parse("# comment\nbed rain 0.8\n\nbed forest   0.5  # trailing\nevent owl.wav 0.7\nevery 20 60\n"))
same(#scene.beds, 2, "two beds"); same(scene.beds[1].ref, "rain", "bed name")
same(scene.beds[2].gain, 0.5, "bed gain"); same(scene.events[1].ref, "owl.wav", "event ref")
same(scene.every[1], 20, "every low"); same(scene.every[2], 60, "every high")
same(M.parse("bed rain").beds[1].gain, 1, "gain defaults to 1")
same(M.parse("bed rain 7").beds[1].gain, 1, "gain clamped to 1")
same(M.parse("event owl.wav 0.5"), nil, "a scene without a bed is refused")
same(M.parse("bed rain\nevery 9 3"), nil, "every must increase")
same(M.parse("bed rain\nlouder please"), nil, "unknown words are refused")
same(M.parse("bed rain").every[1], 15, "default event gap")
local _, why = M.parse("bed rain\n\n# note\n\nlouder")
same(why, "line 5: expected bed, event, or every", "error line counts blank lines")

-- Player: beds loop at volume x gain from a random point; events fire and rearm.
write("owl.wav", "x")
write("woods.scene", "bed rain 0.8\nbed forest 0.5\nbed missing 1\nbed loop 1\nevent owl.wav 0.7\nevery 10 20\n")
local p = assert(obj:_ambientPlayer(tmp .. "/woods.scene", true))
same(#p.beds, 2, "missing and scene refs are skipped, not fatal")
same(#logs, 2, "each skipped bed is logged")
p:volume(0.5); p:play()
same(sounds[1].vol, 0.4, "bed volume is master x gain")
same(sounds[2].vol, 0.25, "second bed volume")
same(sounds[1].looped and sounds[2].looped, true, "beds loop")
same(sounds[1].playing and sounds[2].playing, true, "beds play")
same(sounds[1].at >= 0 and sounds[1].at <= 60, true, "beds start from a random point")
same(#timers, 1, "an event is scheduled")
same(timers[1].after >= 10 and timers[1].after <= 20, true, "event gap within every range")
timers[1].fn()
local owl = sounds[#sounds]
same(owl.path, tmp .. "/owl.wav", "event resolves beside the scene")
same(owl.playing, true, "event plays")
same(owl.vol >= 0.5 * 0.7 * 0.6 and owl.vol <= 0.5 * 0.7, true, "event volume varies within bounds")
same(#timers, 2, "the next event is scheduled")
timers[2].fn()
same(owl.playing, true, "first one-shot still playing when the second fires")
same(#p.oneShots, 2, "both overlapping one-shots are held")
owl.playing = false; timers[3].fn()
same(#p.oneShots, 2, "finished one-shots are released")
local last = sounds[#sounds]
p:stop()
same(timers[4].stopped, true, "stop cancels the pending event")
same(sounds[1].playing or sounds[2].playing or last.playing, false, "stop silences beds and events")
same(#p.oneShots, 0, "stop releases the one-shots")
timers[4].fn()
same(#timers, 4, "a late timer after stop schedules nothing")

-- Plain files still get a plain looping hs.sound; an invalid scene gives nil.
local plain = obj:_ambientPlayer("/lib/rain.mp3", true)
same(plain.looped, true, "plain file loops")
write("bad.scene", "every 5 9\n")
same(obj:_ambientPlayer(tmp .. "/bad.scene", true), nil, "invalid scene plays nothing")

-- Every bundled scene parses and names only bundled ambient sounds.
local bundled = {}
for f in io.popen("ls Klonk.spoon/ambient"):lines() do bundled[f:match("^(.+)%.") or f] = f end
for f in io.popen("ls Klonk.spoon/ambient/*.scene"):lines() do
  local text = assert(io.open(f)):read("*a")
  local s = assert(M.parse(text), f .. " parses")
  for _, b in ipairs(s.beds) do
    same(bundled[b.ref] ~= nil and not bundled[b.ref]:match("%.scene$"), true, f .. " bed " .. b.ref .. " is a bundled sound")
  end
end

os.execute("rm -rf " .. tmp)
print(("ambience tests: %d passed"):format(passed))
