-- Layered, non-repeating ambience.
--
-- A single looped file repeats audibly: most bundled ambient sounds are 10-60 s
-- long. A *scene* is a small text file (`<name>.scene`) in any ambient folder
-- that layers ambient sounds instead:
--
--   # comments and blank lines are ignored
--   bed   rain        0.85     # an ambient sound by name, looping, at this gain
--   bed   forest      0.55
--   event owl.wav     0.7      # a one-shot: a file beside the scene, or an ambient name
--   every 20 60                # seconds between events (uniform random); default 15 45
--
-- Each bed loops on its own from a random starting point, so beds of different
-- lengths drift against each other and the whole mix only realigns after the
-- least common multiple of their lengths: hours, not seconds. Events land at
-- random intervals with a little random gain, so they never form a pattern.
--
-- The player duck-types the hs.sound calls the rest of Klonk makes on the
-- ambient sound (stop, volume, play), so mute, preview, and the volume slider
-- treat a scene and a plain file the same way.
return function(obj)
  local M = {}

  -- Parse scene text into { beds = {{ref, gain}}, events = {{ref, gain}}, every = {lo, hi} }.
  -- Returns nil plus a reason for a scene that cannot play.
  function M.parse(text)
    local scene = { beds = {}, events = {}, every = { 15, 45 } }
    local n = 0
    -- (.-)\r?\n visits blank lines too, so error line numbers match the file
    for raw in ((text or "") .. "\n"):gmatch("(.-)\r?\n") do
      n = n + 1
      local line = raw:gsub("#.*$", "")
      local word, rest = line:match("^%s*(%a+)%s+(.-)%s*$")
      if word == "bed" or word == "event" then
        local ref, gain = rest:match("^(.-)%s+([%d.]+)$")
        ref, gain = ref or rest, tonumber(gain) or 1
        if ref == "" then return nil, ("line %d: %s needs a sound"):format(n, word) end
        local list = word == "bed" and scene.beds or scene.events
        list[#list + 1] = { ref = ref, gain = math.max(0, math.min(1, gain)) }
      elseif word == "every" then
        local lo, hi = rest:match("^([%d.]+)%s+([%d.]+)$")
        lo, hi = tonumber(lo), tonumber(hi)
        if not lo or not hi or lo <= 0 or hi < lo then
          return nil, ("line %d: every needs two increasing numbers of seconds"):format(n)
        end
        scene.every = { lo, hi }
      elseif line:match("%S") then
        return nil, ("line %d: expected bed, event, or every"):format(n)
      end
    end
    if #scene.beds == 0 then return nil, "a scene needs at least one bed" end
    return scene
  end

  local function readFile(path)
    local f = io.open(path, "r")
    if not f then return nil end
    local text = f:read("*a"); f:close()
    return text
  end

  -- A ref is a file beside the scene, else an ambient sound by name. Scenes never
  -- resolve to another scene, so a scene cannot loop back into itself.
  local function resolve(self, sceneDir, ref)
    local beside = sceneDir .. "/" .. ref
    if not ref:find("/") and hs.fs.attributes(beside, "mode") == "file" and not ref:match("%.scene$") then
      return beside
    end
    return self:_ambientFile(ref, true)          -- audio only: never another scene
  end

  -- Build a player for `path`: a plain hs.sound for an audio file, a layered
  -- player for a .scene. `loop` false gives a one-pass preview of a plain file.
  function obj:_ambientPlayer(path, loop)
    if not path:match("%.scene$") then
      local s = hs.sound.getByFile(path)
      if s and loop then s:loopSound(true) end
      return s
    end
    local scene, why = M.parse(readFile(path))
    if not scene then
      hs.printf("klonk ambience event=scene-invalid path=%q reason=%q", path, tostring(why))
      return nil
    end
    local dir = path:match("^(.*)/[^/]*$") or "."
    local player = { beds = {}, events = {}, oneShots = {}, every = scene.every, level = 1, alive = true }
    for _, bed in ipairs(scene.beds) do
      local file = resolve(self, dir, bed.ref)
      local s = file and hs.sound.getByFile(file)
      if s then
        s:loopSound(true)
        player.beds[#player.beds + 1] = { sound = s, gain = bed.gain }
      else
        hs.printf("klonk ambience event=bed-missing scene=%q ref=%q", path, bed.ref)
      end
    end
    for _, ev in ipairs(scene.events) do
      local file = resolve(self, dir, ev.ref)
      if file then player.events[#player.events + 1] = { file = file, gain = ev.gain }
      else hs.printf("klonk ambience event=event-missing scene=%q ref=%q", path, ev.ref) end
    end
    if #player.beds == 0 then return nil end

    function player:volume(v)
      self.level = v
      for _, b in ipairs(self.beds) do b.sound:volume(v * b.gain) end
      return self
    end

    local function schedule(p)
      if not p.alive or #p.events == 0 then return end
      local lo, hi = p.every[1], p.every[2]
      p.timer = hs.timer.doAfter(lo + math.random() * (hi - lo), function()
        if not p.alive then return end
        local ev = p.events[math.random(#p.events)]
        local s = hs.sound.getByFile(ev.file)
        if s then
          s:volume(p.level * ev.gain * (0.6 + 0.4 * math.random()))
          s:play()
          -- Hold every sound still playing: an event can outlast the gap to the next,
          -- and an unreferenced hs.sound can be collected mid-play.
          local live = {}
          for _, o in ipairs(p.oneShots) do if o:isPlaying() then live[#live + 1] = o end end
          live[#live + 1] = s
          p.oneShots = live
        end
        schedule(p)
      end)
    end

    function player:play()
      self.alive = true
      for _, b in ipairs(self.beds) do
        local dur = b.sound:duration()
        if type(dur) == "number" and dur > 1 then b.sound:currentTime(math.random() * dur) end
        b.sound:play()
      end
      schedule(self)
      return true
    end

    function player:stop()
      self.alive = false
      if self.timer then self.timer:stop(); self.timer = nil end
      for _, b in ipairs(self.beds) do b.sound:stop() end
      for _, o in ipairs(self.oneShots) do o:stop() end
      self.oneShots = {}
      return self
    end

    return player
  end

  return M
end
