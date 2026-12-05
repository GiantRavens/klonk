-- The ambient mix, end to end below the Settings page: the real dispatcher
-- (settings.lua), the real mix engine (init.lua), the real scene player
-- (ambience.lua) and the real bundled library on disk. Only Hammerspoon itself
-- is stubbed, at its lowest level (hs.sound, hs.fs, hs.timer, hs.settings).
-- Run from the repository root: lua tests/ambient_mix_test.lua
local saved, sounds, mtime, reloads = {}, {}, 100, 0
local function exists(path) local f = io.open(path, "r"); if f then f:close() end; return f ~= nil end
local unplayable = {}
hs = {
  settings = { get = function(k) return saved[k] end, set = function(k, v) saved[k] = v end },
  battery = { powerSource = function() return "AC Power" end },
  printf = function() end,
  reload = function() reloads = reloads + 1 end,
  timer = { doAfter = function(_, fn) return { fn = fn, stop = function() end } end,
    doEvery = function(_, fn) return { fn = fn, stop = function() end } end },
  fs = {
    attributes = function(path, field)
      if not exists(path) then return nil end
      if field == "modification" then return mtime end
      return { mode = "file" }
    end,
    dir = function(dir)
      local names, i = {}, 0
      local p = io.popen('ls -a "' .. dir .. '"')
      for line in p:lines() do names[#names + 1] = line end
      p:close()
      return function() i = i + 1; return names[i] end
    end,
  },
  sound = { getByFile = function(path)
    if not exists(path) or unplayable[path] then return nil end
    local s = { path = path, vol = nil, playing = false, looped = false, stops = 0 }
    function s:loopSound(v) self.looped = v end
    function s:volume(v) if v ~= nil then self.vol = v end; return self.vol end
    function s:duration() return 60 end
    function s:currentTime() end
    function s:play() self.playing = true; return true end
    function s:isPlaying() return self.playing end
    function s:stop() self.playing = false; self.stops = self.stops + 1 end
    sounds[#sounds + 1] = s
    return s
  end },
}
local k = dofile("Klonk.spoon/init.lua")
local realRefresh = k._refresh
function k:_refresh() end
k.ambientDirs = { "Klonk.spoon/ambient" }

local checks = 0
local function ok(cond, label) checks = checks + 1; assert(cond, label) end
local function same(a, b, label) ok(a == b, label .. ": expected " .. tostring(b) .. ", got " .. tostring(a)) end
local function count(t) local n = 0; for _ in pairs(t) do n = n + 1 end; return n end
local function act(action, value)
  local good, err = pcall(function() return k:_settingsAction(action, value) end)
  return good, err
end
-- Is this layer sounding? A plain file is one hs.sound; a scene is a player
-- whose beds are hs.sounds.
local function sounding(player)
  if player.isPlaying then return player:isPlaying() end
  if #player.beds == 0 then return false end
  for _, bed in ipairs(player.beds) do if not bed.sound:isPlaying() then return false end end
  return true
end
local function allSounding(names, label)
  for _, name in ipairs(names) do
    ok(k._ambientPlayers[name] ~= nil, label .. ": " .. name .. " has a player")
    ok(sounding(k._ambientPlayers[name]), label .. ": " .. name .. " is sounding")
  end
  same(count(k._ambientPlayers), #names, label .. ": one player per sound in the mix")
end

-- The bundled library is what a new user has. It holds plain files and scenes.
local library = k:_ambientSounds()
ok(#library >= 3, "the bundled ambient library has at least three sounds")
local scenes, files = 0, 0
for _, name in ipairs(library) do
  if k:_ambientFile(name):match("%.scene$") then scenes = scenes + 1 else files = files + 1 end
end
ok(scenes >= 1 and files >= 2, "the library holds both plain files and scenes")

-- One sound: the first tick starts the mix and turns the master on.
same(k._ambientOn, false, "the mix starts off")
local good, err = act("ambientLayer", { name = library[1], on = true })
ok(good, "adding one ambient sound is a known action that succeeds: " .. tostring(err))
same(k._ambientOn, true, "the first sound turns the master on")
allSounding({ library[1] }, "one sound")

-- Every sound in the library, added one at a time. Each one must play, and
-- every sound added before it must keep playing: that is what a mix means.
local added = { library[1] }
for i = 2, #library do
  good, err = act("ambientLayer", { name = library[i], on = true })
  ok(good, "adding " .. library[i] .. " as sound " .. i .. " succeeds: " .. tostring(err))
  added[#added + 1] = library[i]
  allSounding(added, "after adding " .. i .. " sounds")
end
same(#k._ambientMix, #library, "the whole library is in the mix")
for i, name in ipairs(library) do same(k._ambientMix[i], name, "the mix keeps the order sounds were added") end
for _, name in ipairs(library) do
  local player = k._ambientPlayers[name]
  if player.isPlaying then ok(player.looped == true, name .. " loops") end
end

-- Adding a sound that is already in the mix changes nothing.
local before = #sounds
ok(act("ambientLayer", { name = library[2], on = true }), "ticking a sound twice is accepted")
same(#k._ambientMix, #library, "a sound is in the mix once")
same(#sounds, before, "a sound already playing is not started again")

-- Each sound has its own level.
local a, b, c = library[1], library[2], library[3]
ok(act("ambientLayerVolume", { name = a, volume = 0.2 }), "set the level of one sound")
ok(act("ambientLayerVolume", { name = b, volume = 0.9 }), "set the level of another")
same(k._ambientVols[a], 0.2, "first level stored"); same(k._ambientVols[b], 0.9, "second level stored")
same(k._ambientVols[c], 0.5, "an untouched sound keeps the default level")
ok(not act("ambientLayerVolume", { name = a, volume = 2 }), "a level above 100 percent is rejected")
same(k._ambientVols[a], 0.2, "a rejected level changes nothing")

-- The page is told what is in the mix, so it can draw it.
local state = k:_settingsState()
same(#state.ambientMix, #library, "the page state lists every sound in the mix")
same(state.ambientVols[b], 0.9, "the page state carries each level")
same(state.ambientOn, true, "the page state says the mix is playing")

-- Removing one sound stops that sound and no other.
local victim = k._ambientPlayers[b]
ok(act("ambientLayer", { name = b, on = false }), "removing a sound succeeds")
same(k._ambientPlayers[b], nil, "the removed sound has no player")
ok(not sounding(victim), "the removed sound stopped")
local rest = {}
for _, name in ipairs(library) do if name ~= b then rest[#rest + 1] = name end end
allSounding(rest, "after removing one sound")
same(k._ambientVols[b], 0.9, "a removed sound keeps its level for next time")
ok(act("ambientLayer", { name = b, on = true }), "adding it back succeeds")
same(k._ambientPlayers[b]:volume(), 0.9, "a sound added back plays at its remembered level")
rest[#rest + 1] = b

-- Mute and the master switch stop and restart the whole mix without losing it.
k:_setAudioMuted(true)
same(count(k._ambientPlayers), 0, "mute stops every sound")
same(#k._ambientMix, #library, "mute keeps the mix")
k:_setAudioMuted(false)
allSounding(rest, "after unmute")
ok(act("ambientOn", false), "master off succeeds")
same(count(k._ambientPlayers), 0, "master off stops every sound")
ok(act("ambientOn", true), "master on succeeds")
allSounding(rest, "after master on")

-- The mix is saved, so it survives a restart.
realRefresh(k)
same(#saved["klonk.ambientmix"], #library, "the saved mix holds every sound")
same(saved["klonk.ambientvols"][a], 0.2, "the saved levels hold each level")
same(saved["klonk.ambienton"], true, "the saved master is on")

-- Bad requests are refused and leave the mix alone.
ok(not act("ambientLayer", { name = "no-such-sound", on = true }), "a sound that is not in the library is rejected")
ok(not act("ambientLayer", { name = a, on = "yes" }), "a non-boolean tick is rejected")
ok(not act("ambientLayer", a), "a bare name is rejected")
ok(not act("ambientLayer", nil), "a missing value is rejected")
allSounding(rest, "after rejected requests")

-- A file that will not play says so, and the rest of the mix carries on.
ok(act("ambientLayer", { name = c, on = false }), "remove a sound to re-add it")
unplayable[k:_ambientFile(c)] = true
good, err = act("ambientLayer", { name = c, on = true })
ok(not good and tostring(err):match("could not be played"), "an unplayable sound reports that it could not be played")
unplayable = {}
same(sounding(k._ambientPlayers[a]), true, "the other sounds keep playing past a failed one")

-- Every action name written into the Settings page has a handler here. A page
-- that sends a name the dispatcher does not know shows "Unknown settings
-- action"; tests/settings_actions_test.js checks the computed names as well.
local function read(path) local f = assert(io.open(path, "r")); local s = f:read("*a"); f:close(); return s end
local handled, page = {}, {}
for name in read("Klonk.spoon/settings.lua"):gmatch('action == "(%w+)"') do handled[name] = true end
for name in read("Klonk.spoon/settings.html"):gmatch("send%('(%w+)'") do page[name] = true end
ok(page.ambientLayer and page.ambientLayerVolume, "the page sends the ambient mix actions")
ok(count(page) >= 10, "the page's action names were found")
for name in pairs(page) do ok(handled[name], "the page sends '" .. name .. "' and the dispatcher handles it") end

-- Hammerspoon holds this code in memory while the page is read from disk each
-- time Settings opens. When the files change after load, the page is told, an
-- unknown action explains itself, and one action reloads.
same(k:_sourceChanged(), false, "source is current straight after load")
same(k:_settingsState().stale, false, "the page is told the code is current")
good, err = act("someFutureAction", true)
ok(not good and tostring(err) == "Unknown settings action", "an unknown action is refused")
mtime = 200
same(k:_sourceChanged(), true, "a changed source file is noticed")
same(k:_settingsState().stale, true, "the page is told to offer a reload")
good, err = act("someFutureAction", true)
ok(not good and tostring(err):match("Reload Klonk"), "an unknown action on stale code says to reload")
local pending
hs.timer.doAfter = function(_, fn) pending = fn; return { stop = function() end } end
ok(act("reload"), "reload is a known action")
ok(pending ~= nil, "reload is scheduled, so the page gets its answer first")
pending(); same(reloads, 1, "reload reloads Hammerspoon")

print(("ambient mix tests: %d passed (%d sounds layered, %d of them scenes)"):format(checks, #library, scenes))
