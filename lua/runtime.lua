-- Aseprite MCP runtime.
-- Used by runner.lua (one call), session.lua (persistent headless) and
-- the GUI bridge. Rust resolves grouped tools to individual handlers.

local MCP = { version = "@CARGO_PKG_VERSION@", mode = "batch", handlers = {} }

----------------------------------------------------------------------
-- JSON (plain Lua tables; Aseprite's json.decode returns userdata proxies)
----------------------------------------------------------------------

local json = {}
MCP.json = json

json.null = setmetatable({}, { __tostring = function() return "null" end })
local ARRAY_MT = { __jsontype = "array" }
local OBJECT_MT = { __jsontype = "object" }
function json.array(t) return setmetatable(t or {}, ARRAY_MT) end
function json.object(t) return setmetatable(t or {}, OBJECT_MT) end

local escapes = { ['"'] = '\\"', ['\\'] = '\\\\', ['\b'] = '\\b', ['\f'] = '\\f',
                  ['\n'] = '\\n', ['\r'] = '\\r', ['\t'] = '\\t' }

local function encode_string(s)
  return '"' .. s:gsub('[%c"\\]', function(c)
    return escapes[c] or string.format("\\u%04x", c:byte())
  end) .. '"'
end

local function is_array(t)
  local mt = getmetatable(t)
  if mt == ARRAY_MT then return true end
  if mt == OBJECT_MT then return false end
  local n = 0
  for k in pairs(t) do
    if type(k) ~= "number" or k <= 0 or math.floor(k) ~= k then return false end
    n = n + 1
  end
  if n == 0 then return false end
  for i = 1, n do if t[i] == nil then return false end end
  return true
end

local function encode(v, out, depth)
  if depth > 64 then error("json: nesting too deep", 0) end
  local t = type(v)
  if v == nil or v == json.null then out[#out + 1] = "null"
  elseif t == "boolean" then out[#out + 1] = v and "true" or "false"
  elseif t == "number" then
    if v ~= v or v == math.huge or v == -math.huge then out[#out + 1] = "null"
    elseif math.type(v) == "integer" or (v == math.floor(v) and math.abs(v) < 2^53) then
      out[#out + 1] = string.format("%d", math.floor(v))
    else out[#out + 1] = string.format("%.17g", v) end
  elseif t == "string" then out[#out + 1] = encode_string(v)
  elseif t == "table" then
    if is_array(v) then
      out[#out + 1] = "["
      for i = 1, #v do
        if i > 1 then out[#out + 1] = "," end
        encode(v[i], out, depth + 1)
      end
      out[#out + 1] = "]"
    else
      local keys = {}
      for k in pairs(v) do keys[#keys + 1] = tostring(k) end
      table.sort(keys)
      out[#out + 1] = "{"
      for i, k in ipairs(keys) do
        local val = v[k]
        if val == nil then val = v[tonumber(k)] end
        if i > 1 then out[#out + 1] = "," end
        out[#out + 1] = encode_string(k)
        out[#out + 1] = ":"
        encode(val, out, depth + 1)
      end
      out[#out + 1] = "}"
    end
  else
    out[#out + 1] = encode_string(MCP.describe(v))
  end
end

function json.encode(v)
  local out = {}
  encode(v, out, 0)
  return table.concat(out)
end

function json.decode(s)
  local pos = 1
  local function ws() pos = s:find("[^ \t\r\n]", pos) or (#s + 1) end
  local function err(msg) error(string.format("json: %s at position %d", msg, pos), 0) end
  local value
  local function str()
    pos = pos + 1
    local buf = {}
    while true do
      local c = s:sub(pos, pos)
      if c == "" then err("unterminated string") end
      if c == '"' then pos = pos + 1; break end
      if c == "\\" then
        local e = s:sub(pos + 1, pos + 1)
        local map = { b = "\b", f = "\f", n = "\n", r = "\r", t = "\t", ['"'] = '"', ["\\"] = "\\", ["/"] = "/" }
        if map[e] then buf[#buf + 1] = map[e]; pos = pos + 2
        elseif e == "u" then
          local cp = tonumber(s:sub(pos + 2, pos + 5), 16) or err("bad unicode escape")
          pos = pos + 6
          if cp >= 0xD800 and cp <= 0xDBFF and s:sub(pos, pos + 1) == "\\u" then
            local lo = tonumber(s:sub(pos + 2, pos + 5), 16)
            if lo and lo >= 0xDC00 and lo <= 0xDFFF then
              cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00)
              pos = pos + 6
            end
          end
          buf[#buf + 1] = utf8.char(cp)
        else err("bad escape") end
      else
        local j = s:find('["\\]', pos) or (#s + 1)
        buf[#buf + 1] = s:sub(pos, j - 1)
        pos = j
      end
    end
    return table.concat(buf)
  end
  value = function()
    ws()
    local c = s:sub(pos, pos)
    if c == "{" then
      pos = pos + 1
      local obj = {}
      ws()
      if s:sub(pos, pos) == "}" then pos = pos + 1; return obj end
      while true do
        ws()
        if s:sub(pos, pos) ~= '"' then err("expected key") end
        local k = str()
        if obj[k] ~= nil then err("duplicate object key") end
        ws()
        if s:sub(pos, pos) ~= ":" then err("expected ':'") end
        pos = pos + 1
        local v = value()
        obj[k] = v
        ws()
        local d = s:sub(pos, pos)
        pos = pos + 1
        if d == "}" then return obj end
        if d ~= "," then err("expected ',' or '}'") end
      end
    elseif c == "[" then
      pos = pos + 1
      local arr = json.array({})
      ws()
      if s:sub(pos, pos) == "]" then pos = pos + 1; return arr end
      local n = 0
      while true do
        n = n + 1
        local v = value()
        if v == nil then v = json.null end -- keep array positions for nulls
        arr[n] = v
        ws()
        local d = s:sub(pos, pos)
        pos = pos + 1
        if d == "]" then return arr end
        if d ~= "," then err("expected ',' or ']'") end
      end
    elseif c == '"' then return str()
    elseif s:sub(pos, pos + 3) == "true" then pos = pos + 4; return true
    elseif s:sub(pos, pos + 4) == "false" then pos = pos + 5; return false
    elseif s:sub(pos, pos + 3) == "null" then pos = pos + 4; return nil
    else
      local num = s:match("^-?%d+%.?%d*[eE]?[-+]?%d*", pos)
      if not num or num == "" then err("unexpected character '" .. c .. "'") end
      pos = pos + #num
      -- Aseprite can truncate fractions in math.tointeger (including palette indices).
      return tonumber(num)
    end
  end
  local ok, res = pcall(value)
  if not ok then error(res, 0) end
  ws()
  if pos <= #s then err("trailing data") end
  return res
end

----------------------------------------------------------------------
-- Small helpers
----------------------------------------------------------------------

local function fail(fmt, ...)
  error(select("#", ...) > 0 and string.format(fmt, ...) or fmt, 0)
end
MCP.fail = fail

-- The native encoder writes a 16-bit UTF-8 byte length (also for property
-- names and nested strings). Lua's # counts bytes, including non-ASCII text.
local function native_strings(value, field)
  if type(value) == "string" then
    if value:find("\0", 1, true) then fail("%s cannot contain NUL", field) end
    if #value > 65535 then fail("%s exceeds the native limit of 65535 UTF-8 bytes", field) end
  elseif type(value) == "table" then
    for k,v in pairs(value) do native_strings(k, field); native_strings(v, field) end
  end
  return value
end

local function native_integer(n, field, lo, hi)
  if type(n) ~= "number" or n % 1 ~= 0 or n < lo or n > hi then
    fail("%s must be an integer in %d..%d for native storage", field, lo, hi)
  end
  return n
end

local function native_size(w, h, field)
  native_integer(w,field..".width",1,65535)
  native_integer(h,field..".height",1,65535)
end

local function check_position(x, y)
  native_integer(x,"cel.x",-32768,32767)
  native_integer(y,"cel.y",-32768,32767)
end

local function native_position(x, y)
  check_position(x,y)
  return Point(x,y)
end

local function validate_metadata(tool, a)
  if tool == "batch_operations" then
    for _,step in ipairs(a.operations) do validate_metadata(step.handler,step.args) end
    return
  end
  for _,key in ipairs({"data","name","layerName","newTag","properties","pluginKey"}) do
    native_strings(a[key],key)
  end
  if tool == "properties" then
    native_strings(a.values,"values")
    native_strings(a.keys,"keys")
  end
  if tool == "new_sprite" and a.frames then native_integer(a.frames,"frames",1,65535) end
  if tool == "update_cel" and a.zIndex then native_integer(a.zIndex,"zIndex",-32768,32767) end
  if tool == "set_sprite_properties" then
    local p, g = a.pixelRatio, a.gridBounds
    if p then
      native_integer(p.width,"pixelRatio.width",1,255)
      native_integer(p.height,"pixelRatio.height",1,255)
    end
    if g then
      native_integer(g.x,"gridBounds.x",-32768,32767)
      native_integer(g.y,"gridBounds.y",-32768,32767)
      native_size(g.width,g.height,"gridBounds")
    end
  end
end

local function enum_name(enum, value)
  for k, v in pairs(enum) do if v == value then return k end end
  return value
end

local COLOR_MODES = { rgb = ColorMode.RGB, rgba = ColorMode.RGB, gray = ColorMode.GRAY,
                      grayscale = ColorMode.GRAY, indexed = ColorMode.INDEXED }
local function color_mode_name(m)
  if m == ColorMode.RGB then return "rgb" elseif m == ColorMode.GRAY then return "gray"
  elseif m == ColorMode.INDEXED then return "indexed" elseif m == ColorMode.TILEMAP then return "tilemap" end
  return tostring(m)
end
MCP.color_mode_name = color_mode_name

local BLEND_MODES = {
  normal = BlendMode.NORMAL, multiply = BlendMode.MULTIPLY, screen = BlendMode.SCREEN,
  overlay = BlendMode.OVERLAY, darken = BlendMode.DARKEN, lighten = BlendMode.LIGHTEN,
  color_dodge = BlendMode.COLOR_DODGE, color_burn = BlendMode.COLOR_BURN,
  hard_light = BlendMode.HARD_LIGHT, soft_light = BlendMode.SOFT_LIGHT,
  difference = BlendMode.DIFFERENCE, exclusion = BlendMode.EXCLUSION, hue = BlendMode.HSL_HUE,
  saturation = BlendMode.HSL_SATURATION, color = BlendMode.HSL_COLOR,
  luminosity = BlendMode.HSL_LUMINOSITY, addition = BlendMode.ADDITION,
  subtract = BlendMode.SUBTRACT, divide = BlendMode.DIVIDE, src = BlendMode.SRC,
}
local function blend_mode(v)
  if v == nil then return nil end
  if type(v) == "number" then return v end
  local m = BLEND_MODES[tostring(v):lower():gsub("[%s%-]", "_")]
  if m == nil then fail("Unknown blend mode '%s'", tostring(v)) end
  return m
end
local function blend_name(v)
  if v == nil then return nil end
  for k, m in pairs(BLEND_MODES) do if m == v then return k end end
  return v
end

local ANI_DIRS = { forward = AniDir.FORWARD, reverse = AniDir.REVERSE,
                   ping_pong = AniDir.PING_PONG, pingpong = AniDir.PING_PONG,
                   ping_pong_reverse = AniDir.PING_PONG_REVERSE }
local function ani_dir(v)
  if v == nil then return nil end
  if type(v) == "number" then return v end
  local d = ANI_DIRS[tostring(v):lower():gsub("[%s%-]", "_")]
  if d == nil then fail("Unknown animation direction '%s'", tostring(v)) end
  return d
end
local function ani_dir_name(v)
  for k, d in pairs(ANI_DIRS) do if d == v and k ~= "pingpong" then return k end end
  return v
end

function MCP.reverse_playback(dir)
  return dir == "reverse" or dir == "ping_pong_reverse"
end

local function rect_in(v, what)
  if v == nil then return nil end
  if type(v) ~= "table" then fail("%s must be an object {x, y, width, height}", what or "rect") end
  return Rectangle(v.x or 0, v.y or 0, v.width or v.w or 0, v.height or v.h or 0)
end
local function rect_out(r)
  if r == nil then return nil end
  return { x = r.x, y = r.y, width = r.width, height = r.height }
end
local function point_in(v)
  if v == nil then return nil end
  if type(v) == "table" then
    if v.x ~= nil then return Point(v.x, v.y or 0) end
    return Point(v[1] or 0, v[2] or 0)
  end
  fail("point must be [x, y] or {x, y}")
end
local function point_out(p) if p == nil then return nil end return { x = p.x, y = p.y } end
local function size_out(s) if s == nil then return nil end return { width = s.width, height = s.height } end
MCP.rect_in, MCP.rect_out, MCP.point_in, MCP.point_out = rect_in, rect_out, point_in, point_out

function MCP.describe(v)
  local ok, s = pcall(tostring, v)
  return ok and s or type(v)
end

----------------------------------------------------------------------
-- Colors
----------------------------------------------------------------------

local NAMED = {
  transparent = { 0, 0, 0, 0 }, black = { 0, 0, 0, 255 }, white = { 255, 255, 255, 255 },
  red = { 255, 0, 0, 255 }, green = { 0, 255, 0, 255 }, blue = { 0, 0, 255, 255 },
  yellow = { 255, 255, 0, 255 }, cyan = { 0, 255, 255, 255 }, magenta = { 255, 0, 255, 255 },
  gray = { 128, 128, 128, 255 }, grey = { 128, 128, 128, 255 }, orange = { 255, 165, 0, 255 },
}

local function palette_index(spr, index)
  if type(index) ~= "number" or index % 1 ~= 0 or index < 0 or index >= math.min(256, #spr.palettes[1]) then
    fail("Expected a valid palette index")
  end
  return index
end

local function transparent_index(spr, background)
  if not background and spr.colorMode == ColorMode.INDEXED then return spr.transparentColor end
end

local function index_color(i)
  local spr = app.sprite
  if spr and spr.colorMode == ColorMode.INDEXED then palette_index(spr,i) end
  return Color{index=i}
end

-- Accepts "#rgb", "#rgba", "#rrggbb", "#rrggbbaa", a named color, a palette
-- index (number), {index=n}, {r,g,b,a}, {h,s,v,a}, {h,s,l,a} or {gray,a}.
function MCP.color(v)
  if v == nil or v == json.null then return nil end
  local t = type(v)
  if t == "userdata" then return v end
  if t == "number" then return index_color(v) end
  if t == "string" then
    local named = NAMED[v:lower()]
    if named then return Color{ r = named[1], g = named[2], b = named[3], a = named[4] } end
    local h = v:gsub("^#", ""):gsub("^0x", "")
    if not h:match("^%x+$") then fail("Bad color '%s' (use #rrggbb or #rrggbbaa)", v) end
    if #h == 3 or #h == 4 then h = h:gsub("%x", "%0%0") end
    if #h ~= 6 and #h ~= 8 then fail("Bad color '%s' (use #rrggbb or #rrggbbaa)", v) end
    return Color{ r = tonumber(h:sub(1, 2), 16), g = tonumber(h:sub(3, 4), 16),
                  b = tonumber(h:sub(5, 6), 16), a = #h == 8 and tonumber(h:sub(7, 8), 16) or 255 }
  end
  if t == "table" then
    local a = v.a or v.alpha or 255
    if v.index ~= nil then return index_color(v.index) end
    if v.gray ~= nil then return Color{ gray = v.gray, alpha = a } end
    if v.h ~= nil or v.hue ~= nil then
      local hue = v.h or v.hue
      if v.l ~= nil or v.lightness ~= nil then
        return Color{ h = hue, s = v.s or v.saturation or 0, l = v.l or v.lightness, a = a }
      end
      return Color{ h = hue, s = v.s or v.saturation or 0, v = v.v or v.value or 0, a = a }
    end
    return Color{ r = v.r or v.red or 0, g = v.g or v.green or 0, b = v.b or v.blue or 0, a = a }
  end
  fail("Bad color value of type %s", t)
end

function MCP.color_out(c)
  if c == nil then return nil end
  return string.format("#%02x%02x%02x%02x", c.red, c.green, c.blue, c.alpha)
end

local pc = app.pixelColor

-- Converts a color spec into a raw pixel value for the given image.
function MCP.pixel(img, v, spr)
  local cm = img.colorMode
  if cm == ColorMode.TILEMAP then fail("Use edit_tiles to change tile indices") end
  if cm == ColorMode.INDEXED then
    spr = spr or app.sprite
    if type(v) == "number" then return palette_index(spr, v) end
    if type(v) == "table" and v.index ~= nil then return palette_index(spr, v.index) end
    local c = MCP.color(v)
    return palette_index(spr, c.alpha == 0 and spr.transparentColor or c.index)
  end
  local c = MCP.color(v)
  if cm == ColorMode.GRAY then return c.grayPixel end
  return c.rgbaPixel
end

-- Converts a raw pixel value into "#rrggbbaa" (or an index for indexed images).
function MCP.pixel_out(img, px)
  local cm = img.colorMode
  if cm == ColorMode.RGB then
    return string.format("#%02x%02x%02x%02x", pc.rgbaR(px), pc.rgbaG(px), pc.rgbaB(px), pc.rgbaA(px))
  elseif cm == ColorMode.GRAY then
    local g = pc.grayaV(px)
    return string.format("#%02x%02x%02x%02x", g, g, g, pc.grayaA(px))
  end
  return px
end

----------------------------------------------------------------------
-- Object resolution
----------------------------------------------------------------------

local function norm_path(p)
  if p == nil then return nil end
  local ok, n = pcall(app.fs.normalizePath, p)
  n = ok and n or p
  if app.os.windows then n = n:lower():gsub("/", "\\") end
  return n
end

MCP.ctx = { touched = {} }
MCP.last_selection = {}

-- Retain the version actually opened or saved across lazy server reconnects.
-- Looking at an already open tab must never acknowledge a newer disk version.
local documents = rawget(_G, "__aseprite_mcp_documents") or {}
local single_image = {png=true,jpg=true,jpeg=true,bmp=true,tga=true,pcx=true,qoi=true,svg=true}
local function sequence_frames(spr)
  if single_image[app.fs.fileExtension(spr.filename):lower()] then return #spr.frames end
end
local function remember(spr, input, flat)
  -- Pin the original range even when frames are later inserted or deleted.
  local doc = {source=input, sequenceFrames=sequence_frames(spr)}
  -- Compare against the editor's actual defaults, including localized names.
  -- An RGB/gray PNG cannot carry a separately edited working palette.
  if flat then
    doc.png = {grid=spr.gridBounds, layerName=spr.layers[1].name, mode=spr.colorMode}
    local old = documents[spr.id]
    if old and old.png then doc.png.namespaces = old.png.namespaces end
    if spr.colorMode ~= ColorMode.INDEXED then doc.png.palette = Palette(spr.palettes[1]) end
  end
  documents[spr.id] = doc
end

local function touch(spr)
  if MCP.ctx.args.feedback then MCP.ctx.target = MCP.ctx.target or spr end
  MCP.ctx.touched[spr] = true
  return spr
end

-- ref: nil (active sprite), sprite id (number), file path or tab title.
local function resolve_sprite(ref, single)
  if ref == nil or ref == "" then
    local s = app.sprite
    if not s then fail("No active sprite. Pass 'sprite' (a file path or sprite id), or open/create one first.") end
    return s
  end
  if type(ref) == "number" then
    for _, s in ipairs(app.sprites) do
      if s.id == ref then app.sprite = s; return s end
    end
    fail("No open sprite with id %d", ref)
  end
  local want = norm_path(ref)
  local function find_open(byTitle)
    local found
    for _, s in ipairs(app.sprites) do
      if (byTitle and app.fs.fileName(s.filename) == ref) or (not byTitle and norm_path(s.filename) == want) then
        if found then fail("Ambiguous sprite '%s', use a sprite ID",ref) end
        found = s
      end
    end
    if found then app.sprite = found end
    return found
  end
  local opened = find_open(false)
  if opened then return opened end
  if app.fs.isFile(ref) then
    local input = MCP.ctx.inputs[ref]
    local existing = {}
    if input then
      for _, tab in ipairs(app.sprites) do existing[tab.id] = true end
    end
    local s
    if single and single_image[app.fs.fileExtension(ref):lower()] then
      s = Sprite{fromFile=ref, oneFrame=true}
    else
      s = app.open(ref)
    end
    if not s then fail("Aseprite could not open '%s'", ref) end
    local query = MCP.ctx.query
    if query and not query.existing[s.id] then
      query.existing[s.id] = true
      query.opened[#query.opened+1] = s
    end
    if MCP.mode == "batch" or (input and not existing[s.id] and norm_path(input.file) == want) then
      remember(s, input, app.fs.fileExtension(ref):lower() == "png")
    end
    app.sprite = s
    return s
  end
  opened = find_open(true)
  if opened then return opened end
  fail("Sprite '%s' is not open and no such file exists", ref)
end

function MCP.sprite(ref, single)
  return touch(resolve_sprite(ref, single))
end

local function walk_layers(container, out, prefix)
  for _, l in ipairs(container.layers) do
    local path = prefix and (prefix .. "/" .. l.name) or l.name
    out[#out + 1] = { layer = l, path = path }
    if l.isGroup then walk_layers(l, out, path) end
  end
  return out
end
MCP.walk_layers = walk_layers

-- Commands can move cels and synthesize names without going through the
-- individual setters. Check the actual result while rollback is still possible.
local function native_document(spr)
  native_size(spr.width,spr.height,"canvas")
  native_integer(#spr.frames,"frames",1,65535)
  for _,entry in ipairs(walk_layers(spr, {})) do
    native_strings(entry.layer.name,"layer name")
  end
  for _,cel in ipairs(spr.cels) do
    local pos, img = cel.position, cel.image
    check_position(pos.x,pos.y)
    native_size(img.width,img.height,"cel")
  end
end

local function document_edit(spr, label, edit)
  app.transaction(label, function()
    edit()
    native_document(spr)
  end)
end

function MCP.layer_path(layer)
  local parts = { layer.name }
  local p = layer.parent
  while p and p ~= layer.sprite do
    table.insert(parts, 1, p.name)
    p = p.parent
  end
  return table.concat(parts, "/")
end

-- ref: nil (active layer), index into the flattened layer list, "Group/Name" path, or name.
function MCP.layer(spr, ref, opts)
  opts = opts or {}
  if ref == nil or ref == "" then
    local l = app.layer
    if l and l.sprite == spr then return l end
    if opts.optional then return nil end
    local all = walk_layers(spr, {})
    for i = #all, 1, -1 do
      if all[i].layer.isImage then return all[i].layer end
    end
    fail("Sprite has no image layers")
  end
  local all = walk_layers(spr, {})
  if type(ref) == "number" then
    local e = all[ref]
    if not e then fail("Layer index %d out of range (1..%d)", ref, #all) end
    return e.layer
  end
  if ref:match("^%x+%-%x+%-%x+%-%x+%-%x+$") then
    for _, e in ipairs(all) do
      local ok, u = pcall(function() return tostring(e.layer.uuid) end)
      if ok and u == ref then return e.layer end
    end
  end
  local found = {}
  for _, e in ipairs(all) do
    if e.path == ref or e.layer.name == ref then found[#found + 1] = e end
  end
  if #found == 1 then return found[1].layer end
  if #found > 1 then
    local paths = {}
    for _, e in ipairs(found) do paths[#paths + 1] = e.path end
    fail("Layer '%s' is ambiguous; use a unique path or layer index: %s", ref, table.concat(paths, ", "))
  end
  local names = {}
  for _, e in ipairs(all) do names[#names + 1] = e.path end
  fail("No layer '%s'. Layers: %s", ref, table.concat(names, ", "))
end

function MCP.frame(spr, ref)
  if ref == nil or ref == "" then
    local f = app.frame
    if f and f.sprite == spr then return f end
    return spr.frames[1]
  end
  local n = math.tointeger(ref)
  if not n then fail("frame must be a 1-based frame number") end
  local f = spr.frames[n]
  if not f then fail("Frame %d out of range (1..%d)", n, #spr.frames) end
  return f
end

-- Resolves {from, to} | frames list | tag name | "all" into a list of frame numbers.
function MCP.frame_list(spr, a)
  local selectors = (a.frame and 1 or 0) + (a.frames and 1 or 0)
    + (a.tag and 1 or 0) + ((a.from or a.to) and 1 or 0)
  if selectors > 1 then fail("Choose one frame, frames, tag or range") end
  local res = {}
  if a.frames == "all" then
    for i = 1, #spr.frames do res[#res + 1] = i end
  elseif type(a.frames) == "table" then
    for _, n in ipairs(a.frames) do MCP.frame(spr, n); res[#res + 1] = n end
  elseif a.tag ~= nil then
    local tag = MCP.tag(spr, a.tag)
    for i = tag.fromFrame.frameNumber, tag.toFrame.frameNumber do res[#res + 1] = i end
  elseif a.from ~= nil or a.to ~= nil then
    local from, to = a.from or 1, a.to or #spr.frames
    MCP.frame(spr, from); MCP.frame(spr, to)
    if from > to then fail("Frame range starts after its end") end
    for i = from, to do res[#res + 1] = i end
  elseif a.frame ~= nil then
    res[1] = MCP.frame(spr, a.frame).frameNumber
  else
    res[1] = MCP.frame(spr, nil).frameNumber
  end
  if #res == 0 then fail("Empty frame list") end
  return res
end

-- Edits address a set. Ordered playback and comparisons can repeat a frame.
local function edit_frames(spr, a)
  local list, seen = MCP.frame_list(spr, a), {}
  for _, n in ipairs(list) do
    if seen[n] then fail("Duplicate frame %d", n) end
    seen[n] = true
  end
  return list, seen
end

local function find_named(items, ref, kind)
  if type(ref) == "number" and items[ref] then return items[ref] end
  local found
  for _, item in ipairs(items) do
    if item.name == ref then
      if found then fail("%s '%s' is ambiguous; use a unique name",kind,ref) end
      found = item
    end
  end
  return found
end

local function named_item(items, ref, kind)
  return find_named(items,ref,kind) or fail("No %s '%s'",kind,tostring(ref))
end

function MCP.tag(spr, ref)
  return named_item(spr.tags, ref, "tag")
end

function MCP.slice(spr, ref)
  return named_item(spr.slices, ref, "slice")
end

function MCP.tileset(spr, ref)
  if ref == nil then
    local l = app.layer
    if l and l.sprite == spr and l.isTilemap then return l.tileset end
    if #spr.tilesets == 1 then return spr.tilesets[1] end
    fail("Pass 'tileset' (index or name); the sprite has %d tilesets", #spr.tilesets)
  end
  if type(ref) == "number" then
    local ts = spr.tilesets[ref]
    if not ts then fail("Tileset %d out of range (1..%d)", ref, #spr.tilesets) end
    return ts
  end
  local ts = find_named(spr.tilesets, ref, "tileset")
  if ts then return ts end
  local ok, l = pcall(MCP.layer, spr, ref)
  if ok and l.isTilemap then return l.tileset end
  fail("No tileset '%s'", tostring(ref))
end

-- Makes sprite/layer/frame active so commands and app.useTool act on them.
function MCP.activate(spr, layer, frame)
  if spr and app.sprite ~= spr then app.sprite = spr end
  if layer then app.layer = layer end
  if frame then app.frame = frame end
end

----------------------------------------------------------------------
-- Serialization
----------------------------------------------------------------------

local function props_out(obj)
  local ok, p = pcall(function() return obj.properties end)
  if not ok or p == nil then return nil end
  local res, any = {}, false
  local ok2 = pcall(function()
    for k, v in pairs(p) do res[k] = v; any = true end
  end)
  if not ok2 or not any then return nil end
  return res
end

local function nonempty(s) if s == nil or s == "" then return nil end return s end

function MCP.layer_info(l, index, path)
  local info = {
    index = index, name = l.name, path = path or MCP.layer_path(l),
    type = l.isGroup and "group" or (l.isTilemap and "tilemap" or "image"),
    visible = l.isVisible, editable = l.isEditable, stackIndex = l.stackIndex,
    data = nonempty(l.data), properties = props_out(l),
  }
  if l.isGroup then
    info.collapsed = l.isCollapsed
    info.childCount = #l.layers
  else
    info.opacity = l.opacity
    info.blendMode = blend_name(l.blendMode)
    info.background = l.isBackground or nil
    info.continuous = l.isContinuous or nil
    info.reference = l.isReference or nil
    info.celCount = #l.cels
  end
  if l.isTilemap and l.tileset then
    for i, ts in ipairs(l.sprite.tilesets) do if ts == l.tileset then info.tileset = i end end
  end
  if l.color and l.color.alpha > 0 then info.color = MCP.color_out(l.color) end
  if l.sprite.useLayerUuids then
    local ok, u = pcall(function() return tostring(l.uuid) end)
    if ok then info.uuid = u end
  end
  return info
end

local function cel_properties(c)
  local info = {
    frame = c.frameNumber, bounds = rect_out(c.bounds),
    opacity = c.opacity, zIndex = c.zIndex,
    data = nonempty(c.data), properties = props_out(c),
  }
  if c.color and c.color.alpha > 0 then info.color = MCP.color_out(c.color) end
  return info
end

function MCP.cel_info(c)
  local info = cel_properties(c)
  info.layer, info.imageId = MCP.layer_path(c.layer), c.image.id
  -- Linked cels share one image.
  local linked = {}
  for _, other in ipairs(c.layer.cels) do
    if other.frameNumber ~= c.frameNumber and other.image.id == c.image.id then
      linked[#linked + 1] = other.frameNumber
    end
  end
  if #linked > 0 then info.linkedFrames = json.array(linked) end
  return info
end

-- Builds an image from {file=...} or {rows=..., legend=...} (RGB).
-- Image{fromFile} only carries indices. Render indexed files in their
-- source document so background and transparency use the source palette.
local function load_image(file, target, background, crop)
  local img = Image{ fromFile = file }
  if not img then fail("Could not load image '%s'", file) end
  if img.colorMode ~= ColorMode.INDEXED then return crop and Image(img,crop) or img end
  local previous = app.sprite
  local source = Sprite{fromFile=file, oneFrame=true}
  if not source then fail("Could not load indexed image '%s'",file) end
  local ok, rendered = pcall(MCP.render, source, 1, nil, crop)
  source:close()
  if previous then app.sprite = previous end
  if not ok then error(rendered,0) end
  if target and target.colorMode == ColorMode.INDEXED then
    return MCP.convert_image(rendered, nil, false, target, background)
  end
  return rendered
end

function MCP.image_from_spec(spec, target)
  if type(spec) == "string" then spec = { file = spec } end
  if spec.file then
    return load_image(spec.file, target)
  end
  if not spec.rows then fail("Image spec needs 'file' or 'rows'+'legend'") end
  local w = 0
  for _, row in ipairs(spec.rows) do w = math.max(w, utf8.len(row)) end
  local img = Image(math.max(1, w), math.max(1, #spec.rows), ColorMode.RGB)
  img:clear()
  local legend = spec.legend or {}
  for y, row in ipairs(spec.rows) do
    local x = 0
    for ch in row:gmatch(utf8.charpattern) do
      local c = legend[ch]
      if c ~= nil and c ~= json.null then img:drawPixel(x, y - 1, MCP.color(c).rgbaPixel) end
      x = x + 1
    end
  end
  return img
end

-- Brush from {type, size, angle, image, center, pattern, patternOrigin}.
function MCP.brush(b, spr)
  if b == nil then return nil end
  local t = {}
  if b.image ~= nil then
    local img = MCP.image_from_spec(b.image, spr)
    t.image = spr and MCP.to_sprite_mode(spr, img) or img
    t.type = BrushType.IMAGE
  else
    t.type = BrushType[(b.type or "circle"):upper()] or fail("Unknown brush type '%s'", tostring(b.type))
    t.size = b.size or 1
    t.angle = b.angle or 0
  end
  if b.center ~= nil then t.center = point_in(b.center) end
  if b.pattern ~= nil then
    t.pattern = BrushPattern[b.pattern:upper()] or fail("pattern must be none, origin or target")
  end
  if b.patternOrigin ~= nil then t.patternOrigin = point_in(b.patternOrigin) end
  return Brush(t)
end

function MCP.tag_info(t)
  local info = {
    name = t.name, from = t.fromFrame.frameNumber, to = t.toFrame.frameNumber,
    aniDir = ani_dir_name(t.aniDir), repeats = t.repeats, data = nonempty(t.data),
    properties = props_out(t),
  }
  if t.color then info.color = MCP.color_out(t.color) end
  return info
end

function MCP.slice_info(s)
  local info = {
    name = s.name, bounds = rect_out(s.bounds), center = rect_out(s.center),
    pivot = point_out(s.pivot), data = nonempty(s.data), properties = props_out(s),
  }
  if s.color then info.color = MCP.color_out(s.color) end
  return info
end

function MCP.tileset_info(ts, index)
  return {
    index = index, name = ts.name, tiles = #ts, baseIndex = ts.baseIndex,
    tileSize = size_out(ts.grid.tileSize), origin = point_out(ts.grid.origin),
    data = nonempty(ts.data), properties = props_out(ts),
  }
end

function MCP.sprite_summary(s)
  local query = MCP.ctx.query
  local conflict = documents[s.id] and documents[s.id].conflict or nil
  return {
    id = s.id, filename = s.filename, width = s.width, height = s.height,
    colorMode = color_mode_name(s.colorMode), frames = #s.frames,
    layers = #walk_layers(s, {}), modified = conflict ~= nil or s.isModified, hasFile = s.hasAssociatedFile,
    saveConflict = conflict and true or nil,
    active = (query and query.active == s) or (not query and app.sprite == s) or nil,
  }
end

-- Tie tokens to one bridge connection. Site restoration after a query must
-- not invalidate a guard just because the query temporarily selected a tab.
MCP.revisions = {}
function MCP.revision(id)
  return "@LIVE_EPOCH@:" .. id .. ":" .. (MCP.revisions[id] or 0)
end

function MCP.site_token(site)
  local s, layer, frame
  if site then
    s, layer, frame = site.active, site.layer, site.frame
  else
    s, layer, frame = app.sprite, app.layer, app.frame
  end
  local parts = { "@LIVE_EPOCH@", s and s.id or 0, frame and frame.frameNumber or 0 }
  while layer and layer ~= s do
    parts[#parts+1] = layer.stackIndex
    layer = layer.parent
  end
  return table.concat(parts, ":")
end

function MCP.guard(a)
  if a._inputRevision then
    local input = MCP.ctx.inputs[a.sprite]
    if not input or input.revision~=a._inputRevision then fail("Source changed before edit") end
    for _,s in ipairs(app.sprites) do
      if norm_path(s.filename)==norm_path(a.sprite) then fail("Target opened during edit. Inspect again") end
    end
  end
  if not a.expectedRevision then return end
  if MCP.mode ~= "live" or type(a.sprite) ~= "number" or
      MCP.revision(a.sprite) ~= a.expectedRevision then
    fail("Live revision conflict. Inspect the sprite again")
  end
  if a.expectedContext and MCP.site_token() ~= a.expectedContext then
    fail("Live context conflict. Inspect the active site again")
  end
end

function MCP.duration_ms(frame)
  return math.floor(frame.duration * 1000 + 0.5)
end

function MCP.set_duration_ms(frame, ms)
  native_integer(ms,"durationMs",1,65535)
  -- The native setter truncates seconds * 1000. Stay inside the requested
  -- millisecond even after floating-point conversion (also safe for rounding).
  frame.duration = (ms + 0.25) / 1000
  if MCP.duration_ms(frame) ~= ms then fail("Cannot preserve frame duration of %d ms",ms) end
end

function MCP.sprite_info(s, opts)
  opts = opts or {}
  local info = MCP.sprite_summary(s)
  if MCP.mode == "live" then
    info.revision = MCP.revision(s.id)
    info.contextRevision = MCP.site_token(MCP.ctx.query)
  end
  info.bounds = nil
  info.transparentColor = s.transparentColor
  info.pixelRatio = size_out(s.pixelRatio)
  info.gridBounds = rect_out(s.gridBounds)
  info.data = nonempty(s.data)
  info.properties = props_out(s)
  info.paletteSize = #s.palettes[1]
  info.palettes = #s.palettes > 1 and #s.palettes or nil
  info.undoSteps = s.undoHistory and s.undoHistory.undoSteps or nil
  info.redoSteps = s.undoHistory and s.undoHistory.redoSteps or nil
  if not s.selection.isEmpty then info.selection = rect_out(s.selection.bounds) end
  local fr = {}
  for i, f in ipairs(s.frames) do fr[i] = MCP.duration_ms(f) end
  info.frameDurationsMs = fr
  local layers = {}
  for i, e in ipairs(walk_layers(s, {})) do layers[i] = MCP.layer_info(e.layer, i, e.path) end
  info.layers = json.array(layers)
  local tags = {}
  for i, t in ipairs(s.tags) do tags[i] = MCP.tag_info(t) end
  info.tags = json.array(tags)
  local slices = {}
  for i, sl in ipairs(s.slices) do slices[i] = MCP.slice_info(sl) end
  info.slices = json.array(slices)
  local tilesets = {}
  for i, ts in ipairs(s.tilesets) do tilesets[i] = MCP.tileset_info(ts, i) end
  info.tilesets = json.array(tilesets)
  if opts.cels then
    local cels = {}
    for i, c in ipairs(s.cels) do cels[i] = MCP.cel_info(c) end
    info.cels = json.array(cels)
  end
  if app.sprite == s then
    info.activeLayer = app.layer and MCP.layer_path(app.layer) or nil
    info.activeFrame = app.frame and app.frame.frameNumber or nil
  end
  return info
end

----------------------------------------------------------------------
-- Image helpers
----------------------------------------------------------------------

local function new_image(spr, w, h, colorMode)
  return Image(ImageSpec{ width = w, height = h, colorMode = colorMode or spr.colorMode,
                          transparentColor = spr.transparentColor })
end
MCP.new_image = new_image

local function locked_ancestor(layer)
  local parent = layer
  while parent and parent ~= layer.sprite do
    if not parent.isEditable then return parent end
    parent = parent.parent
  end
end

local function writable(layer)
  local locked = locked_ancestor(layer)
  if locked then fail("Layer '%s' is locked", locked.name) end
  return layer
end

-- Never let a write to shared pixel storage leak into an unrequested frame.
local function independent(layer, selected)
  local other = {}
  for _, c in ipairs(layer.cels) do
    if not selected[c.frameNumber] then other[c.image.id] = c.frameNumber end
  end
  for _, c in ipairs(layer.cels) do
    if selected[c.frameNumber] and other[c.image.id] then
      fail("Frame %d is linked outside the selection to frame %d; unlink first", c.frameNumber, other[c.image.id])
    end
  end
end

local function writable_frame(layer,frame)
  writable(layer)
  independent(layer, {[frame.frameNumber]=true})
end

local function check_tree(layer)
  writable(layer)
  if layer.isGroup then
    for _, child in ipairs(layer.layers) do check_tree(child) end
  end
  return layer
end

-- Returns a copy of the cel image grown to cover `rect` (canvas coords) and its new origin.
function MCP.grow_image(spr, cel, rect)
  local b = cel.bounds
  local u = rect and b:union(rect) or b
  check_position(u.x,u.y)
  native_size(u.width,u.height,"cel")
  if u.x == b.x and u.y == b.y and u.width == b.width and u.height == b.height then
    return cel.image:clone(), Point(b.x, b.y)
  end
  local img = new_image(spr, u.width, u.height, cel.image.colorMode)
  img:clear()
  img:drawImage(cel.image, Point(b.x - u.x, b.y - u.y), 255, BlendMode.SRC)
  return img, Point(u.x, u.y)
end

-- Converts an image (any mode) to the sprite's color mode, mapping colors through its palette.
function MCP.to_sprite_mode(spr, src)
  if src.colorMode == spr.colorMode then return src end
  local tmp = Sprite(src.width, src.height, src.colorMode == ColorMode.INDEXED and ColorMode.INDEXED or ColorMode.RGB)
  if src.colorMode == ColorMode.INDEXED or spr.colorMode == ColorMode.INDEXED then
    tmp:setPalette(spr.palettes[1])
    tmp.transparentColor = spr.transparentColor
  end
  tmp.cels[1].image = src
  app.sprite = tmp
  app.command.ChangePixelFormat{ ui = false, format = color_mode_name(spr.colorMode) }
  local out = tmp.cels[1].image:clone()
  tmp:close()
  app.sprite = spr
  return out
end

-- A new cel only enters the document once all pixel writes have succeeded.
local function commit_image(spr, layer, frame, img, pos)
  check_position(pos.x,pos.y)
  native_size(img.width,img.height,"cel")
  local cel = layer:cel(frame)
  if cel then writable_frame(layer,frame) end
  app.transaction("MCP edit", function()
    if cel then
      cel.image = img
      cel.position = pos
    else
      cel = spr:newCel(layer, frame, img, pos)
    end
  end)
  return cel
end

-- Puts `src` on layer/frame at canvas position `pos`.
-- opts.mode: "blend" (composite, default), "copy" (overwrite the area) or "replace" (whole cel).
function MCP.place_image(spr, layer, frame, src, pos, opts)
  opts = opts or {}
  if layer.isGroup then fail("Layer '%s' is a group; pick an image layer", layer.name) end
  writable(layer)
  local mode = opts.mode or "blend"
  local cel = layer:cel(frame)
  if opts.opacity == 0 and mode == "blend" then return cel end
  src = MCP.to_sprite_mode(spr, src)
  if not cel or mode == "replace" then
    if spr.colorMode == ColorMode.INDEXED and opts.opacity then
      -- Indexed pixels carry no independent alpha channel.
      app.transaction("MCP place indexed image", function()
        cel = commit_image(spr,layer,frame,src,pos)
        cel.opacity = opts.opacity
      end)
      return cel
    end
    if opts.opacity and opts.opacity < 255 then
      local img = new_image(spr, src.width, src.height)
      img:clear()
      img:drawImage(src, Point(0,0), opts.opacity, BlendMode.NORMAL)
      src = img
    end
    return commit_image(spr,layer,frame,src,pos)
  end
  local img, origin = MCP.grow_image(spr, cel, Rectangle(pos.x, pos.y, src.width, src.height))
  img:drawImage(src, Point(pos.x - origin.x, pos.y - origin.y), opts.opacity or 255,
                mode == "copy" and BlendMode.SRC or (blend_mode(opts.blendMode) or BlendMode.NORMAL))
  return commit_image(spr,layer,frame,img,origin)
end

-- Linear gradient from p1 (color c1) to p2 (color c2) over the selection, or the whole canvas.
function MCP.linear_gradient(spr, layer, frame, p1, p2, c1, c2, opacity)
  if layer.isGroup or layer.isTilemap then fail("Choose an image layer") end
  local cel = writable(layer):cel(frame)
  local region = spr.selection.isEmpty and spr.bounds or spr.selection.bounds:intersect(spr.bounds)
  local img, origin
  if cel then img, origin = MCP.grow_image(spr, cel, region)
  else img, origin = new_image(spr,spr.width,spr.height), Point(0,0); img:clear() end
  local dx, dy = p2.x - p1.x, p2.y - p1.y
  local len2 = dx * dx + dy * dy
  local useSel = not spr.selection.isEmpty
  local over = Image(1, 1, ColorMode.RGB)
  for y = region.y, region.y + region.height - 1 do
    for x = region.x, region.x + region.width - 1 do
      if not useSel or spr.selection:contains(x, y) then
        local t = len2 == 0 and 0 or math.max(0, math.min(1, ((x - p1.x) * dx + (y - p1.y) * dy) / len2))
        local function lerp(p, q) return math.floor(p + (q - p) * t + 0.5) end
        local c = Color{ r = lerp(c1.red, c2.red), g = lerp(c1.green, c2.green), b = lerp(c1.blue, c2.blue),
                         a = lerp(c1.alpha, c2.alpha) }
        local ix, iy = x - origin.x, y - origin.y
        if img.colorMode == ColorMode.RGB and (opacity < 255 or c.alpha < 255) then
          over:drawPixel(0, 0, c.rgbaPixel)
          img:drawImage(over, Point(ix, iy), opacity, BlendMode.NORMAL)
        else
          img:drawPixel(ix, iy, MCP.pixel(img, c, spr))
        end
      end
    end
  end
  commit_image(spr,layer,frame,img,origin)
end

local function is_ancestor(group, layer)
  local p = layer.parent
  while p and p ~= layer.sprite do
    if p == group then return true end
    p = p.parent
  end
  return false
end

-- Explicit selections reveal their ancestors, but groups retain child visibility.
function MCP.with_only_layers(spr, layers, fn)
  local saved = {}
  for _, e in ipairs(walk_layers(spr, {})) do
    local l = e.layer
    local keep = false
    for _, k in ipairs(layers) do
      if l == k or is_ancestor(l, k) or (l.isVisible and is_ancestor(k, l)) then keep = true; break end
    end
    saved[#saved + 1] = { l, l.isVisible }
    if l.isVisible ~= keep then l.isVisible = keep end
  end
  local ok, err = pcall(fn)
  for _, s in ipairs(saved) do
    if s[1].isVisible ~= s[2] then s[1].isVisible = s[2] end
  end
  if not ok then error(err, 0) end
end

-- Renders one frame (all visible layers, or only `layer`) into an RGB image.
function MCP.render(spr, frameNumber, layer, region)
  local img = Image(region and region.width or spr.width, region and region.height or spr.height, ColorMode.RGB)
  img:clear()
  local offset = region and Point(-region.x, -region.y) or Point(0,0)
  local function draw() img:drawSprite(spr, frameNumber, offset) end
  if layer == nil then
    draw()
  else
    MCP.with_only_layers(spr, { layer }, draw)
  end
  return img
end

----------------------------------------------------------------------
-- Dispatch
----------------------------------------------------------------------

-- Confirmation alerts that would block a call waiting for a click in the GUI.
local QUIET_PREFS = {
  { "save_file", "show_file_format_doesnt_support_alert" },
  { "save_file", "show_export_animation_in_sequence_alert" },
  { "export_file", "show_overwrite_files_alert" },
  { "sprite_sheet", "show_overwrite_files_alert" },
  { "gif", "show_alert" }, { "jpeg", "show_alert" }, { "svg", "show_alert" },
  { "tga", "show_alert" }, { "css", "show_alert" }, { "webp", "show_alert" },
  { "tilemap", "show_delete_unused_tileset_alert" },
}

-- Runs fn with those alerts off, restoring the user's settings afterwards.
function MCP.quietly(fn)
  if not app.isUIAvailable then return fn() end
  local saved = {}
  for i, p in ipairs(QUIET_PREFS) do
    local ok, v = pcall(function() return app.preferences[p[1]][p[2]] end)
    if ok and v ~= nil then
      saved[i] = v
      pcall(function() app.preferences[p[1]][p[2]] = false end)
    end
  end
  local res = table.pack(xpcall(fn, function(e) return e end))
  for i, p in ipairs(QUIET_PREFS) do
    if saved[i] ~= nil then pcall(function() app.preferences[p[1]][p[2]] = saved[i] end) end
  end
  if not res[1] then error(res[2], 0) end
  return table.unpack(res, 2, res.n)
end

local function handler(name, mutates, fn)
  MCP.handlers[name] = { mutates = mutates, fn = fn }
end
MCP.handler = handler

-- Keep temporary tabs and activation changes private to a query, even if
-- a later lookup fails. Never close an existing or independently opened tab.
local function with_inputs(fn)
  local q = {active=app.sprite, layer=app.layer, frame=app.frame, existing={}, opened={}}
  for _,s in ipairs(app.sprites) do q.existing[s.id] = true end
  local previous = MCP.ctx.query
  MCP.ctx.query = q
  local ok, result = pcall(fn)
  MCP.ctx.query = previous
  for i=#q.opened,1,-1 do
    local s = q.opened[i]
    if s.isValid and not s.isModified then s:close() end
  end
  if q.active and q.active.isValid then
    if app.sprite ~= q.active then app.sprite = q.active end
    if q.layer and app.layer ~= q.layer then app.layer = q.layer end
    if q.frame and app.frame ~= q.frame then app.frame = q.frame end
  end
  if not ok then error(result,0) end
  return result
end

local function expect_files(file, count)
  if single_image[app.fs.fileExtension(file):lower()] then MCP.ctx.expectedFiles = count end
end

local function persistent() return MCP.mode == "live" or MCP.mode == "session" end

-- Only documents created by this call can be discarded on failure.
local function created_sprite(spr)
  if not spr then fail("Could not create sprite") end
  if persistent() then MCP.ctx.created = spr end
  return spr
end

local function discard_created(spr)
  if spr and spr.isValid then spr:close() end
end

-- Anchors and cues are separate sprite properties, both keyed by (frame, name).
local anchorTrack = {key="aseprite-mcp-go/anchors", field="points", label="anchor"}
local eventTrack = {key="aseprite-mcp-go/events", field="events", label="event"}

local function has_metadata(obj)
  return nonempty(obj.data) or (obj.color and obj.color.alpha > 0) or props_out(obj)
end

-- Aseprite owns property values and their undo history. Remember only the
-- namespace names (not enumerable via obj.properties), including across saves.
local function plugin_metadata(png, obj)
  if png.namespaces and obj then
    for key in pairs(png.namespaces) do
      for _ in pairs(obj.properties(key)) do return true end
    end
  end
  return false
end

local function flat_png(spr)
  local png = documents[spr.id] and documents[spr.id].png
  if not png or png.grid ~= spr.gridBounds or spr.useLayerUuids or
     png.mode ~= spr.colorMode or (png.palette and png.palette ~= spr.palettes[1]) or
     #spr.frames ~= 1 or #spr.layers ~= 1 or #spr.tags > 0 or #spr.slices > 0 or
     #spr.tilesets > 0 or has_metadata(spr) or spr.pixelRatio.width ~= 1 or
     spr.pixelRatio.height ~= 1 or MCP.duration_ms(spr.frames[1]) ~= 100 or
     spr.properties(anchorTrack.key)[anchorTrack.field] or spr.properties(eventTrack.key)[eventTrack.field] then
    return false
  end
  local layer = spr.layers[1]
  if layer.isGroup or layer.isTilemap or layer.isReference or not layer.isVisible or
     not layer.isEditable or layer.isContinuous or layer.opacity ~= 255 or
     layer.blendMode ~= BlendMode.NORMAL or has_metadata(layer) or
     layer.name ~= png.layerName then
    return false
  end
  local cel = layer:cel(1)
  if plugin_metadata(png,spr) or plugin_metadata(png,layer) or plugin_metadata(png,cel) then
    return false
  end
  return not cel or (cel.opacity == 255 and cel.zIndex == 0 and not has_metadata(cel) and
    cel.position.x >= 0 and cel.position.y >= 0 and cel.position.x + cel.image.width <= spr.width and
    cel.position.y + cel.image.height <= spr.height)
end

local pending_save
local function save_document(spr, file, field, copy)
  local path = MCP.ctx.stage[field] or file
  if path ~= file then expect_files(file, #spr.frames) end
  local ext = app.fs.fileExtension(file):lower()
  if ext == "ase" or ext == "aseprite" then native_document(spr) end
  if documents[spr.id] and documents[spr.id].conflict then
    if copy or MCP.ctx.args.overwrite or MCP.ctx.revision or (ext ~= "ase" and ext ~= "aseprite") then
      fail("Save conflict. Save to a new native file without copy or overwrite")
    end
  end
  if copy then return spr:saveCopyAs(path) end
  -- Staged frame sequences are rejected by Rust after validating all output names.
  if ext ~= "ase" and ext ~= "aseprite" and not (ext == "png" and flat_png(spr)) and
     not (path ~= file and single_image[ext] and #spr.frames > 1) then
    fail("Save as .aseprite to preserve editable data. For an image use export_assets or copy=true with a different file")
  end
  if path ~= file and persistent() then
    local source = documents[spr.id] and documents[spr.id].source
    local original = source and norm_path(source.file) == norm_path(file)
    local current = norm_path(spr.filename) == norm_path(file)
    -- A metadata rename is not a save. The old disk version is authoritative
    -- until publication succeeds, even if the tab now has a different name.
    if (original and (not source.revision or source.revision ~= MCP.ctx.revision)) or
       (current and not original and (MCP.ctx.revision or (spr.hasAssociatedFile and not source))) then
      fail("File changed on disk or original version unknown. Save as a new .aseprite file")
    end
    if not original and MCP.ctx.revision and not MCP.ctx.args.overwrite then
      fail("File already exists. Use overwrite=true to replace it")
    end
    if spr:saveCopyAs(path) == false then fail("Save failed for " .. file) end
    pending_save = {id=spr.id, previous=spr.filename, file=file, token=path, created=MCP.ctx.created}
    MCP.ctx.pendingSave = path
    return true
  end
  local ok = spr:saveAs(path)
  if path ~= file then spr.filename = file end
  return ok
end

-- Keep unverified saves with the Live document across bridge disconnects.
local function pin_source(conflict, source)
  if source and source.file then
    for _,pin in ipairs(conflict.pins) do
      if pin.file == source.file and pin.revision == source.revision and pin.resolved == source.resolved then return end
    end
    conflict.pins[#conflict.pins+1] = source
  end
end

-- saveAs is the editor's API for moving the undo history's saved position.
-- Rust calls this only after all destinations have been verified and written.
handler("finish_save", false, function(a)
  local p = pending_save
  pending_save = nil
  if not p or a.token ~= p.token then fail("Live document changed during save") end
  local spr = resolve_sprite(p.id)
  if spr.filename ~= p.previous then fail("Live document renamed during save") end
  local conflict
  if MCP.mode == "live" and (not a.abort or (a.conflict and a.conflict.file)) then
    local doc = documents[p.id] or {}
    conflict = doc.conflict or {pins={}}
    conflict.token = p.token
    pin_source(conflict,doc.source or {file=p.previous})
    pin_source(conflict,a.source or a.conflict)
    pin_source(conflict,a.observed)
    doc.conflict = conflict
    documents[p.id] = doc
  end
  if a.abort then
    discard_created(p.created)
    return {cancelled=true}
  end
  local path = app.fs.joinPath(a.dir,app.fs.fileName(p.file))
  if spr:saveAs(path) == false or spr.isModified then fail("Could not finalize save") end
  spr.filename = p.file
  remember(spr, a.source, app.fs.fileExtension(p.file):lower() == "png")
  documents[p.id].conflict = conflict
  return MCP.sprite_summary(spr)
end)

handler("confirm_save", false, function(a)
  local spr = resolve_sprite(a.sprite)
  local doc = documents[spr.id]
  if not doc or not doc.conflict or doc.conflict.token ~= a.token then
    fail("Live save confirmation expired")
  end
  if a.confirmed then
    doc.conflict = nil
  else
    pin_source(doc.conflict,a.observed)
  end
  return MCP.sprite_summary(spr)
end)

function MCP.dispatch(reqText)
  local ok, req = pcall(json.decode, reqText)
  if not ok then return json.encode({ ok = false, error = "Bad request: " .. tostring(req) }) end
  local h = MCP.handlers[req.tool]
  if not h then return json.encode({ ok = false, error = "Unknown tool '" .. tostring(req.tool) .. "'" }) end
  local args = req.args or {}
  if req.tool ~= "finish_save" then pending_save = nil end
  MCP.ctx = { touched = {}, output = {}, args = args, inCall = true, stage = args._stage or {} }
  MCP.ctx.inputs, MCP.ctx.revision = req.inputs or {}, args._revision
  args._stage, args._revision = nil, nil
  if persistent() and next(documents) then
    local open = {}
    for _, spr in ipairs(app.sprites) do open[spr.id] = true end
    for id in pairs(documents) do if not open[id] then documents[id] = nil end end
  end
  local tb
  local mutates = h.mutates
  if type(mutates) == "function" then mutates = mutates(args) end
  -- A query must never commit a user's floating paste or transform.
  local function drop_floating()
    if mutates and app.isUIAvailable then pcall(function() app.command.Apply() end) end
  end
  local ok2, result = xpcall(function()
    MCP.guard(args)
    validate_metadata(req.tool,args)
    if mutates and MCP.no_change(req.tool,args) then
      mutates = false
      MCP.ctx.noChange = true
    end
    drop_floating()
    -- Applying a floating paste may itself change the target.
    MCP.guard(args)
    local function run() return h.fn(args) end
    local r = MCP.quietly(function()
      if (req.readOnly or MCP.ctx.noChange) and persistent() then return with_inputs(run) end
      return run()
    end)
    drop_floating()
    return r
  end, function(e)
    tb = debug.traceback(nil, 2)
    if type(e) == "table" then return json.encode(e) end
    return tostring(e)
  end)
  if not ok2 then discard_created(MCP.ctx.created) end
  local resp = { ok = ok2 }
  if MCP.ctx.noChange then resp.noChange = true end
  if ok2 then resp.result = result else resp.error = result; resp.traceback = req.debug and tb or nil end
  if #MCP.ctx.output > 0 then resp.output = MCP.ctx.output end

  -- Capture the edited target before yielding to Live or saving a Batch file.
  -- A failed inspection must not unwind a committed transaction or skip its save.
  if ok2 and args.feedback then
    local captured, data = pcall(MCP.inspect_frames, MCP.ctx.target, args.feedback)
    if captured then resp.capture = data else resp.captureError = tostring(data) end
  end
  if ok2 and MCP.mode == "live" and MCP.ctx.target and MCP.ctx.target.isValid then
    resp.previewDocument = MCP.ctx.target.id
  end

  -- Batch mode works on files: write back sprites that a mutating tool touched.
  if ok2 and MCP.mode == "batch" and mutates and args.save ~= false then
    local saved, seen = {}, {}
    for spr in pairs(MCP.ctx.touched) do
      if spr.isValid and spr.hasAssociatedFile and not seen[spr.id] then
        seen[spr.id] = true
        local file = spr.filename
        local okSave, resultSave = pcall(function()
          local target = args.filename or args.sprite
          if type(target) == "string" and norm_path(target) ~= norm_path(file) then
            fail("Unexpected writeback path '%s'",file)
          end
          return save_document(spr,file,"writeback")
        end)
        if okSave and resultSave ~= false and not spr.isModified then saved[#saved + 1] = file
        else resp.warning = "Save failed for " .. file .. ": " .. tostring(resultSave) end
      end
    end
    if #saved > 0 then resp.saved = saved end
  end
  resp.expectedFiles = MCP.ctx.expectedFiles
  resp.sequenceFrames = MCP.ctx.sequenceFrames
  resp.pendingSave = MCP.ctx.pendingSave
  if MCP.mode == "live" and app.isUIAvailable then pcall(app.refresh) end
  MCP.ctx.inCall = false
  local okEnc, text = pcall(json.encode, resp)
  if not okEnc then
    discard_created(MCP.ctx.created)
    return json.encode({ ok = false, error = "Could not encode result: " .. tostring(text) })
  end
  if MCP.maxReply and #text > MCP.maxReply then
    -- Keep framing intact. An edit that already ran must still checkpoint.
    if ok2 and mutates and not req.readOnly then
      return json.encode({ok=true,result={resultOmitted=true,reason="Edit applied. Reply exceeds 32 MiB"}})
    end
    discard_created(MCP.ctx.created)
    pending_save = nil
    return json.encode({ok=false,error="Session reply exceeds 32 MiB. Request a smaller region or fewer frames"})
  end
  return text
end

----------------------------------------------------------------------
-- Handlers: app / generic
----------------------------------------------------------------------

handler("ping", false, function()
  return {
    version = tostring(app.version), apiVersion = app.apiVersion, mode = MCP.mode,
    ui = app.isUIAvailable, os = app.os.fullName, runtime = MCP.version,
    sprites = #app.sprites,
  }
end)

handler("run_lua", function(a) return a.mutates ~= false end, function(a)
  if type(a.code) ~= "string" then fail("'code' must be a string") end
  local spr
  if a.sprite ~= nil then spr = MCP.sprite(a.sprite) end
  local env = setmetatable({}, { __index = _G })
  env.args = a.args or {}
  env.MCP = MCP
  env.sprite = spr or app.sprite
  env.print = function(...)
    local parts = {}
    for i = 1, select("#", ...) do parts[#parts + 1] = MCP.describe((select(i, ...))) end
    MCP.ctx.output[#MCP.ctx.output + 1] = table.concat(parts, "\t")
  end
  local chunk, err = load(a.code, "@aseprite-mcp", "t", env)
  if not chunk then fail("Lua syntax error: %s", err) end
  local results = table.pack(chunk())
  if a.sprite == nil and app.sprite then touch(app.sprite) end
  if results.n <= 1 then return results[1] end
  results.n = nil
  return json.array(results)
end)

local function convert_command_value(v)
  if type(v) == "string" and v:match("^#%x%x%x%x%x%x%x?%x?$") then return MCP.color(v) end
  if type(v) == "table" and getmetatable(v) ~= ARRAY_MT then
    if v.width ~= nil and v.x ~= nil then return rect_in(v) end
    if v.width ~= nil and v.height ~= nil then return Size(v.width, v.height) end
    if v.x ~= nil and v.y ~= nil then return Point(v.x, v.y) end
    if v.r ~= nil or v.gray ~= nil or v.h ~= nil or v.index ~= nil then return MCP.color(v) end
  end
  return v
end

handler("run_command", function(a) return a.mutates ~= false end, function(a)
  local name = a.name
  if type(name) ~= "string" then fail("'name' must be a command name, e.g. 'Flip'") end
  local spr = (a.sprite ~= nil) and MCP.sprite(a.sprite) or app.sprite
  if spr then
    touch(spr)
    local layer = a.layer ~= nil and MCP.layer(spr, a.layer) or nil
    local frame = a.frame ~= nil and MCP.frame(spr, a.frame) or nil
    MCP.activate(spr, layer, frame)
  end
  local cmd = app.command[name]
  if cmd == nil then fail("Unknown command '%s'", name) end
  local params = {}
  for k, v in pairs(a.params or {}) do params[k] = convert_command_value(v) end
  if params.ui == nil and a.allowUi ~= true then params.ui = false end
  local result = cmd(params)
  return { command = name, result = result, sprite = app.sprite and MCP.sprite_summary(app.sprite) or nil }
end)

handler("undo_redo", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local steps = a.steps or 1
  for _ = 1, steps do
    if a.action == "redo" then app.redo() else app.undo() end
  end
  return { undoSteps = spr.undoHistory.undoSteps, redoSteps = spr.undoHistory.redoSteps }
end)

handler("app_state", false, function()
  local res = {
    version = tostring(app.version), apiVersion = app.apiVersion, mode = MCP.mode,
    ui = app.isUIAvailable, fgColor = MCP.color_out(app.fgColor), bgColor = MCP.color_out(app.bgColor),
  }
  local okT, tool = pcall(function() return app.tool end)
  if okT and tool then res.tool = tool.id end
  local okB, brush = pcall(function() return app.brush end)
  if okB and brush then
    res.brush = { type = enum_name(BrushType, brush.type), size = brush.size, angle = brush.angle }
  end
  local sprites = {}
  for i, s in ipairs(app.sprites) do sprites[i] = MCP.sprite_summary(s) end
  res.sprites = json.array(sprites)
  if app.sprite then
    res.activeSprite = app.sprite.filename
    res.activeLayer = app.layer and MCP.layer_path(app.layer) or nil
    res.activeFrame = app.frame and app.frame.frameNumber or nil
    if app.isUIAvailable then
      local okR, range = pcall(function()
        local r = app.range
        local fr, ly = {}, {}
        for i, f in ipairs(r.frames) do fr[i] = f.frameNumber end
        for i, l in ipairs(r.layers) do ly[i] = MCP.layer_path(l) end
        return { type = enum_name(RangeType, r.type), frames = json.array(fr), layers = json.array(ly) }
      end)
      if okR then res.range = range end
      local okE, ed = pcall(function()
        local e = app.editor
        if not e then return nil end
        return { zoom = e.zoom, scroll = e.scroll and { x = e.scroll.x, y = e.scroll.y } or nil }
      end)
      if okE then res.editor = ed end
    end
  end
  return res
end)

handler("set_active", false, function(a)
  local spr = a.sprite ~= nil and MCP.sprite(a.sprite) or app.sprite
  if spr then
    MCP.activate(spr, a.layer ~= nil and MCP.layer(spr, a.layer) or nil,
                 a.frame ~= nil and MCP.frame(spr, a.frame) or nil)
  end
  if a.fgColor ~= nil then app.fgColor = MCP.color(a.fgColor) end
  if a.bgColor ~= nil then app.bgColor = MCP.color(a.bgColor) end
  if a.tool ~= nil then app.tool = a.tool end
  if a.brush ~= nil then app.brush = MCP.brush(a.brush, spr) end
  if a.zoom ~= nil and app.editor then app.editor.zoom = a.zoom end
  if a.range ~= nil and app.isUIAvailable then
    app.command.Timeline{ open = true }
    local r = app.range
    if a.range.frames then r.frames = a.range.frames end
    if a.range.layers then
      local ls = {}
      for i, ref in ipairs(a.range.layers) do ls[i] = MCP.layer(spr, ref) end
      r.layers = ls
    end
    if a.range.colors then r.colors = a.range.colors end
  end
  return MCP.handlers.app_state.fn({})
end)

----------------------------------------------------------------------
-- Handlers: sprites
----------------------------------------------------------------------

handler("list_sprites", false, function(a)
  local res = {}
  for _, s in ipairs(app.sprites) do
    local info = MCP.sprite_summary(s)
    res[#res+1] = info
    local doc = documents[s.id]
    if a.protect then
      info.sequenceFrames = doc and doc.sequenceFrames or sequence_frames(s)
    end
    if a.protect and doc then
      if doc.source then
        info.original, info.revision, info.resolved = doc.source.file, doc.source.revision, doc.source.resolved
      end
      if doc.conflict then
        for _,src in ipairs(doc.conflict.pins) do
          res[#res+1] = {filename=src.file, resolved=src.resolved, revision=src.revision}
        end
      end
    end
  end
  return json.array(res)
end)

handler("new_sprite", false, function(a)
  local mode = COLOR_MODES[(a.colorMode or "rgb"):lower()]
  if not mode then fail("colorMode must be rgb, gray or indexed") end
  local spr = created_sprite(Sprite(a.width or 32, a.height or 32, mode))
  remember(spr, nil, true)
  if a.frames and a.frames > 1 then
    for i = 2, a.frames do spr:newEmptyFrame(i) end
  end
  if a.frameDurationMs then
    for _, f in ipairs(spr.frames) do MCP.set_duration_ms(f,a.frameDurationMs) end
  end
  if a.palette then MCP.set_palette(spr, a.palette) end
  if a.background ~= nil then
    local layer = spr.layers[1]
    local cel = layer:cel(1)
    local img = cel.image:clone()
    img:clear(MCP.pixel(img, a.background, spr))
    cel.image = img
    if a.backgroundLayer then
      app.command.BackgroundFromLayer()
      documents[spr.id].png.layerName = spr.layers[1].name
    end
  end
  if a.layerName then spr.layers[1].name = a.layerName end
  local saved
  if a.file then
    if save_document(spr,a.file,"file") == false then fail("Save failed for " .. a.file) end
    saved = a.file
  elseif MCP.mode == "batch" then
    fail("In batch mode new_sprite needs 'file' (a path to save to), otherwise the sprite is lost when the process exits")
  end
  local info = MCP.sprite_info(spr)
  info.saved = saved
  return info
end)

handler("open_sprite", false, function(a)
  if type(a.file) ~= "string" then fail("'file' is required") end
  local spr
  if a.oneFrame then
    for _, open in ipairs(app.sprites) do
      if norm_path(open.filename) == norm_path(a.file) then fail("File belongs to an open sprite") end
    end
    spr = Sprite{ fromFile = a.file, oneFrame = true }
  else
    spr = MCP.sprite(a.file)
  end
  MCP.ctx.sequenceFrames = sequence_frames(spr)
  return MCP.sprite_info(spr)
end)

handler("get_sprite_info", false, function(a)
  return MCP.sprite_info(MCP.sprite(a.sprite), { cels = a.includeCels })
end)

handler("save_sprite", false, function(a)
  local spr = MCP.sprite(a.sprite)
  local file = a.file or spr.filename
  if a.copy then
    if not a.file then fail("'file' is required when copy=true") end
    if save_document(spr,file,"file",true) == false then fail("Save failed for " .. file) end
  else
    if not a.file and not spr.hasAssociatedFile then fail("Sprite has never been saved; pass 'file'") end
    if save_document(spr,file,"file") == false then fail("Save failed for " .. file) end
  end
  return { saved = file, sprite = MCP.sprite_summary(spr) }
end)

handler("close_sprite", false, function(a)
  local spr = MCP.sprite(a.sprite)
  if documents[spr.id] and documents[spr.id].conflict and not a.discardChanges then
    fail("Save conflict. Save to a new native file or explicitly discard changes")
  end
  if (spr.isModified or (MCP.mode == "session" and not spr.hasAssociatedFile)) and not a.discardChanges then
    fail("Sprite has unsaved changes; pass save=true or discardChanges=true")
  end
  local name = spr.filename
  MCP.ctx.touched[spr] = nil
  MCP.last_selection[spr.id] = nil
  spr:close()
  return { closed = name }
end)

handler("set_sprite_properties", true, function(a)
  local spr = MCP.sprite(a.sprite)
  app.transaction("MCP sprite properties", function()
    if a.data ~= nil then spr.data = a.data end
    if a.color ~= nil then spr.color = MCP.color(a.color) end
    if a.transparentColor ~= nil then spr.transparentColor = palette_index(spr, a.transparentColor) end
    if a.pixelRatio ~= nil then spr.pixelRatio = Size(a.pixelRatio.width, a.pixelRatio.height) end
    if a.gridBounds ~= nil then spr.gridBounds = rect_in(a.gridBounds) end
    if a.properties ~= nil then
      for k, v in pairs(a.properties) do spr.properties[k] = v end
    end
    if a.useLayerUuids ~= nil then spr.useLayerUuids = a.useLayerUuids end
    if a.colorSpace ~= nil then
      local cs = a.colorSpace == "srgb" and ColorSpace{ sRGB = true } or ColorSpace()
      if a.convertColorSpace then spr:convertColorSpace(cs) else spr:assignColorSpace(cs) end
    end
    -- Filename changes are outside the editor undo history. Set it last.
    if a.filename ~= nil then
      local doc = documents[spr.id] or {}
      if not doc.source and spr.hasAssociatedFile then doc.source = {file=spr.filename} end
      spr.filename = a.filename
      documents[spr.id] = doc
    end
  end)
  return MCP.sprite_info(spr)
end)

handler("resize_sprite", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local w, h = a.width, a.height
  if a.scale then w = math.floor(spr.width * a.scale + 0.5); h = math.floor(spr.height * a.scale + 0.5) end
  if w and not h then h = math.floor(spr.height * w / spr.width + 0.5) end
  if h and not w then w = math.floor(spr.width * h / spr.height + 0.5) end
  if not w then fail("Pass width/height or scale") end
  native_size(w,h,"canvas")
  document_edit(spr,"MCP resize sprite",function()
    app.command.SpriteSize{ ui = false, width = w, height = h, method = a.method or "nearest", lockRatio = false }
  end)
  return MCP.sprite_summary(spr)
end)

handler("canvas_size", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local left, top, right, bottom = a.left or 0, a.top or 0, a.right or 0, a.bottom or 0
  if a.width or a.height then
    local w, h = a.width or spr.width, a.height or spr.height
    local anchor = a.anchor or "center"
    local dx, dy = w - spr.width, h - spr.height
    if anchor:find("left") then left = 0 elseif anchor:find("right") then left = dx else left = dx // 2 end
    if anchor:find("top") then top = 0 elseif anchor:find("bottom") then top = dy else top = dy // 2 end
    right, bottom = dx - left, dy - top
  end
  native_size(spr.width+left+right,spr.height+top+bottom,"canvas")
  document_edit(spr,"MCP canvas size",function()
    app.command.CanvasSize{ ui = false, left = left, top = top, right = right, bottom = bottom,
                            trimOutside = a.trimOutside or false }
  end)
  return MCP.sprite_summary(spr)
end)

local function require_selection(spr)
  if spr.selection.isEmpty then fail("No selection") end
  return spr.selection
end

local function crop_selection(spr)
  local b = require_selection(spr).bounds
  native_size(b.width,b.height,"canvas")
  app.command.CropSprite()
end

handler("crop_sprite", true, function(a)
  local spr = MCP.sprite(a.sprite)
  document_edit(spr,"MCP crop",function()
    if a.mode == "auto" or a.mode == "trim" then
      app.command.AutocropSprite{ byGrid = a.byGrid or false }
    elseif a.mode == "selection" then
      crop_selection(spr)
    else
      if not a.rect then fail("Pass rect, or mode='auto'/'selection'") end
      native_size(a.rect.width,a.rect.height,"canvas")
      spr:crop(rect_in(a.rect,"rect"))
    end
  end)
  return MCP.sprite_summary(spr)
end)

handler("change_color_mode", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local p = { ui = false, format = a.mode }
  if a.dithering then p.dithering = a.dithering end
  if a.ditheringMatrix then p["dithering-matrix"] = a.ditheringMatrix end
  if a.ditheringFactor then p["dithering-factor"] = a.ditheringFactor end
  if a.rgbmap then p.rgbmap = a.rgbmap end
  if a.toGray then p.toGray = a.toGray end
  if a.fitCriteria then p.fitCriteria = a.fitCriteria end
  app.command.ChangePixelFormat(p)
  return MCP.sprite_summary(spr)
end)

handler("flip_rotate", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local layer = a.layer ~= nil and MCP.layer(spr, a.layer) or nil
  local frame = a.frame ~= nil and MCP.frame(spr, a.frame) or nil
  local target = a.target or "sprite"
  if target ~= "sprite" then writable_frame(layer or MCP.layer(spr),frame or MCP.frame(spr)) end
  MCP.activate(spr, layer, frame)
  local angle = a.rotate == 270 and -90 or a.rotate
  local function run(cmdTarget)
    if a.flip then app.command.Flip{ target = cmdTarget, orientation = a.flip } end
    if angle then app.command.Rotate{ ui = false, target = cmdTarget, angle = tostring(angle) } end
  end
  if target == "sprite" then
    document_edit(spr,"MCP flip/rotate",function() run("canvas") end)
  elseif target == "cel" then
    -- "mask" without a visible selection transforms the whole active cel.
    local saved = Selection()
    saved:add(spr.selection)
    spr.selection = Selection()
    local ok, err = pcall(run, "mask")
    if not saved.isEmpty then spr.selection = saved end
    if not ok then error(err, 0) end
  elseif target == "selection" then
    require_selection(spr)
    run("mask")
    -- In the GUI the command starts an interactive transform; commit it.
    if app.isUIAvailable and app.command.Apply.enabled then app.command.Apply() end
  else
    fail("target must be sprite, cel or selection")
  end
  return MCP.sprite_summary(spr)
end)

----------------------------------------------------------------------
-- Handlers: layers
----------------------------------------------------------------------

local function check_tileset(source, target)
  if source ~= target then fail("Tilemap edits require the same tileset") end
end

local function place_layer(spr, layer, parent)
  if parent ~= spr then
    if not parent.isGroup then fail("Parent '%s' is not a group",parent.name) end
    writable(parent)
  end
  if layer.parent ~= parent then layer.parent = parent end
end

local function apply_layer_props(spr, l, a)
  if l.isGroup and (a.opacity ~= nil or a.blendMode ~= nil or a.continuous ~= nil) then
    fail("Group layers do not support opacity, blendMode or continuous")
  end
  if not l.isGroup and a.collapsed ~= nil then fail("Only groups support collapsed") end
  if not l.isTilemap and a.tileset ~= nil then fail("Only tilemaps support tileset") end
  if a.name ~= nil then l.name = a.name end
  if a.visible ~= nil then l.isVisible = a.visible end
  if a.editable ~= nil then l.isEditable = a.editable end
  if a.opacity ~= nil then l.opacity = a.opacity end
  if a.blendMode ~= nil then l.blendMode = blend_mode(a.blendMode) end
  if a.continuous ~= nil then l.isContinuous = a.continuous end
  if a.collapsed ~= nil then l.isCollapsed = a.collapsed end
  if a.color ~= nil then l.color = MCP.color(a.color) end
  if a.data ~= nil then l.data = a.data end
  if a.properties ~= nil then for k, v in pairs(a.properties) do l.properties[k] = v end end
  if a.parent ~= nil then
    local root = a.parent == "" or a.parent == json.null
    place_layer(spr,l,root and spr or MCP.layer(spr,a.parent))
  end
  if a.stackIndex ~= nil then l.stackIndex = a.stackIndex end
  if a.tileset ~= nil then
    local target = MCP.tileset(spr,a.tileset)
    if #l.cels > 0 then check_tileset(l.tileset,target) end
    if l.tileset ~= target then l.tileset = target end
  end
end

handler("add_layer", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local kind = a.type or "image"
  if a.image ~= nil and (kind == "group" or kind == "tilemap") then
    fail("'image' only applies to image and reference layers")
  end
  local src = a.image and MCP.image_from_spec(a.image, kind ~= "reference" and spr or nil)
  local frame = src and MCP.frame(spr, a.frame or 1)
  local l
  app.transaction("MCP add layer", function()
    if kind == "group" then
      l = spr:newGroup()
    elseif kind == "tilemap" then
      MCP.activate(spr, nil, nil)
      local p = { ui = false, tilemap = true, name = a.name or "Tilemap" }
      if a.tileSize then
        p.gridBounds = Rectangle(0, 0, a.tileSize.width, a.tileSize.height)
      end
      app.command.NewLayer(p)
      l = app.layer
    elseif kind == "reference" then
      MCP.activate(spr, nil, nil)
      app.command.NewLayer{ ui = false, reference = true, name = a.name or "Reference" }
      l = app.layer
    elseif kind == "image" then
      l = spr:newLayer()
    else
      fail("type must be image, group, tilemap or reference")
    end
    apply_layer_props(spr, l, a)
    if a.below ~= nil or a.above ~= nil then
      local ref = MCP.layer(spr, a.below or a.above)
      place_layer(spr,l,ref.parent)
      local idx = ref.stackIndex
      if a.above ~= nil then idx = idx + 1 end
      l.stackIndex = idx
    end
    if a.below == nil and a.above == nil and a.parent == nil and a.stackIndex == nil and l.parent == spr then
      if l.stackIndex ~= #spr.layers then l.stackIndex = #spr.layers end
    end
    if src then
      local pos = native_position(a.x or 0, a.y or 0)
      if l.isReference then
        spr:newCel(l, frame, src, pos)
      else
        MCP.place_image(spr, l, frame, src, pos, { mode = "replace" })
      end
    end
  end)
  app.layer = l
  return MCP.layer_info(l)
end)

handler("update_layer", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local l = MCP.layer(spr, a.layer)
  if l.parent ~= spr then writable(l.parent) end
  if a.editable ~= true then writable(l) end
  app.transaction("MCP update layer", function() apply_layer_props(spr, l, a) end)
  return MCP.layer_info(l)
end)

handler("delete_layer", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local l = check_tree(MCP.layer(spr, a.layer))
  local name = MCP.layer_path(l)
  spr:deleteLayer(l)
  return { deleted = name, layers = #walk_layers(spr, {}) }
end)

handler("duplicate_layer", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local l = check_tree(MCP.layer(spr, a.layer))
  MCP.activate(spr, l, nil)
  local dup
  document_edit(spr,"MCP duplicate layer",function()
    if app.command.DuplicateLayer() == false then fail("Cannot duplicate layer") end
    dup = app.layer
    if a.name then dup.name = a.name end
  end)
  return MCP.layer_info(dup)
end)

handler("merge_layers", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local mode = a.mode or "down"
  if mode == "down" then
    local l = MCP.layer(spr, a.layer)
    if l.stackIndex <= 1 then fail("No layer below '%s'",l.name) end
    check_tree(l)
    check_tree(l.parent.layers[l.stackIndex-1])
    MCP.activate(spr, l, nil)
    app.command.MergeDownLayer()
  elseif mode == "flatten" or mode == "visible" then
    for _, layer in ipairs(spr.layers) do check_tree(layer) end
    app.command.FlattenLayers{ visibleOnly = mode == "visible" }
  else
    fail("mode must be down, flatten or visible")
  end
  local layers = {}
  for i, e in ipairs(walk_layers(spr, {})) do layers[i] = e.path end
  return { layers = json.array(layers) }
end)

handler("convert_layer", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local l = writable(MCP.layer(spr, a.layer))
  MCP.activate(spr, l, nil)
  if a.to == "background" then app.command.BackgroundFromLayer()
  elseif a.to == "layer" then app.command.LayerFromBackground()
  elseif a.to == "tilemap" or a.to == "image" then app.command.ConvertLayer{ ui = false, to = a.to == "image" and "layer" or "tilemap" }
  else fail("to must be background, layer, image or tilemap") end
  return MCP.layer_info(app.layer)
end)

----------------------------------------------------------------------
-- Handlers: frames
----------------------------------------------------------------------

-- Off-canvas anchors are valid. Never let a wrapped coordinate land on artwork.
function MCP.anchor_difference(left,right)
  if (right > 0 and left < math.mininteger + right) or
     (right < 0 and left > math.maxinteger + right) then
    fail("Anchor coordinate overflow")
  end
  return left-right
end

-- The native editor can change the timeline without updating plugin properties.
-- Only inspection and explicit deletion may address a detached marker.
function MCP.validate_track(track, entries, frameCount)
  if getmetatable(entries) ~= ARRAY_MT then fail("Invalid %s track: expected array",track.label) end
  local seen = {}
  for i,p in ipairs(entries) do
    if type(p) ~= "table" or type(p.name) ~= "string" or not p.name:find("%S") then
      fail("Invalid %s at entry %d",track.label,i)
    end
    native_integer(p.frame,track.label..".frame",1,math.maxinteger)
    if track == anchorTrack then
      p.x = math.tointeger(native_integer(p.x,"anchor.x",math.mininteger,math.maxinteger))
      p.y = math.tointeger(native_integer(p.y,"anchor.y",math.mininteger,math.maxinteger))
    elseif p.payload ~= nil and type(p.payload) ~= "string" then
      fail("Invalid event payload at entry %d",i)
    end
    if frameCount then
      if p.frame > frameCount then fail("Stale %s '%s' at frame %d",track.label,p.name,p.frame) end
      local names = seen[p.frame] or {}
      if names[p.name] then fail("Duplicate %s '%s' at frame %d",track.label,p.name,p.frame) end
      names[p.name],seen[p.frame] = true,names
    end
  end
  return entries
end

function MCP.decode_track(track, raw, frameCount)
  if raw == nil then return json.array({}) end
  if type(raw) ~= "string" then fail("Invalid %s track: expected JSON",track.label) end
  return MCP.validate_track(track,json.decode(raw),frameCount)
end

function MCP.inspect_track(spr, track)
  return MCP.decode_track(track,spr.properties(track.key)[track.field])
end

local function read_track(spr, track)
  return MCP.decode_track(track,spr.properties(track.key)[track.field],#spr.frames)
end

function MCP.timeline_tracks(spr)
  return {[anchorTrack]=read_track(spr,anchorTrack), [eventTrack]=read_track(spr,eventTrack)}
end

local function save_track(spr, track, entries)
  table.sort(entries, function(l, r)
    if l.frame == r.frame then return l.name < r.name end
    return l.frame < r.frame
  end)
  spr.properties(track.key)[track.field] = native_strings(json.encode(entries),track.label)
end

local function copy_marker(p, n)
  local copy = {}
  for k,v in pairs(p) do copy[k] = v end
  copy.frame = n
  return copy
end

-- Timeline edits and metadata changes belong to the same undo transaction.
local function remap_tracks(spr, tracks, mapper, copyFrom, inserted)
  for _, track in ipairs({anchorTrack, eventTrack}) do
    local entries = tracks[track]
    if #entries > 0 then
      local out = json.array({})
      for _, p in ipairs(entries) do
        if p.frame == copyFrom then out[#out+1] = copy_marker(p, inserted) end
        p.frame = mapper(p.frame)
        if p.frame then out[#out+1] = p end
      end
      tracks[track] = MCP.validate_track(track,out,#spr.frames)
      save_track(spr, track, out)
    end
  end
end

-- Direct property writes do not set isModified or enter the undo stack
-- without a transaction. Nested calls join the surrounding batch.
local function metadata_handler(name, mutates, fn)
  handler(name, mutates, function(a)
    local spr = MCP.sprite(a.sprite)
    if not mutates(a) or MCP.ctx.noChange then return fn(spr,a) end
    local result
    app.transaction("MCP metadata", function() result = fn(spr,a) end)
    return result
  end)
end

local function marker_handler(track)
  return function(spr,a)
    local entries = a.action == "set" and read_track(spr,track) or MCP.inspect_track(spr,track)
    local values = a[track.field]
    if a.action == "list" then
      if values or a.frames then fail("list accepts only an optional name") end
    else
      if not a.name or not a.name:find("%S") then fail("A non-empty %s name is required", track.label) end
      if spr.hasAssociatedFile and not spr.filename:lower():match("%.aseprite$") and
         not spr.filename:lower():match("%.ase$") then
        fail("Save as .aseprite before editing %s metadata", track.label)
      end
      local setting = a.action == "set"
      if setting and (not values or a.frames) then fail("set requires %s, not frames",track.field) end
      if not setting and (not a.frames or values) then fail("delete requires frames, not %s",track.field) end
      local change = {}
      for _, v in ipairs(values or a.frames) do
        local n = setting and v.frame or v
        if setting then MCP.frame(spr, n) end
        if change[n] then fail("Duplicate frame %d", n) end
        change[n] = true
      end
      local out = json.array({})
      for _, p in ipairs(entries) do
        if p.name == a.name and change[p.frame] ~= nil then
          if not change[p.frame] then fail("Duplicate %s '%s' at frame %d",track.label,p.name,p.frame) end
          change[p.frame] = false
        else out[#out+1] = p end
      end
      if setting then
        for _, v in ipairs(values) do
          v.name = a.name
          out[#out+1] = v
        end
        MCP.validate_track(track,out,#spr.frames)
      else
        for n,missing in pairs(change) do
          if missing then fail("Missing %s '%s' at frame %d",track.label,a.name,n) end
        end
      end
      save_track(spr, track, out)
      entries = out
    end
    local result = json.array({})
    for _, p in ipairs(entries) do
      if not a.name or p.name == a.name then result[#result+1] = p end
    end
    return {[track.field]=result}
  end
end

local function edits_track(a) return a.action ~= "list" end
metadata_handler("manage_anchors", edits_track, marker_handler(anchorTrack))
metadata_handler("animation_events", edits_track, marker_handler(eventTrack))

-- The server validates the operation allowlist and all individual schemas
-- before dispatch. Run the handlers directly so only the outer dispatch saves.
local function step_writes(op)
  local mutates = MCP.handlers[op.handler].mutates
  return mutates == true or (type(mutates) == "function" and mutates(op.args))
end

local function batch_mutates(a)
  for _,op in ipairs(a.operations) do
    if step_writes(op) then return true end
  end
  return false
end

-- An empty Aseprite transaction still dirties the document and loses redo.
-- Only skip it when every possible write is already satisfied. Real edits
-- still run in order, with stale/duplicate checks inside the transaction.
function MCP.no_change(name,a)
  if name~="batch_operations" and name~="repair_animation" and name~="move_frame" and name~="properties" then return false end
  local ops = name=="batch_operations" and a.operations or {{handler=name,args=a}}
  local inspect = false
  for _,op in ipairs(ops) do
    if step_writes(op) then
      if op.handler=="repair_animation" or op.handler=="properties" then inspect = true
      elseif op.handler~="move_frame" or op.args.from~=op.args.to then return false end
    end
  end
  if not inspect then return true end
  local function satisfied()
    local spr = resolve_sprite(a.sprite)
    for i,op in ipairs(ops) do
      if op.handler=="properties" and step_writes(op) then
        local ok,changed = pcall(MCP.property_change,spr,op.args)
        if not ok then
          if op.tool then fail("Step %d (%s): %s",i,op.tool,tostring(changed)) end
          error(changed,0)
        end
        if changed then return false end
      elseif op.handler=="repair_animation" then
        for _,fix in ipairs(op.args.changes) do
          local f = spr.frames[fix.frame]
          if not f or MCP.duration_ms(f)~=fix.durationMs then return false end
        end
      end
    end
    return true
  end
  if persistent() then return with_inputs(satisfied) end
  return satisfied()
end

handler("batch_operations", batch_mutates, function(a)
  local spr = MCP.sprite(a.sprite)
  local steps = json.array({})
  local function run()
    for i, op in ipairs(a.operations) do
      op.args.sprite = spr.id
      local ok, result = pcall(MCP.handlers[op.handler].fn, op.args)
      if not ok then fail("Step %d (%s): %s", i, op.tool, tostring(result)) end
      steps[i] = {tool=op.tool, result=result}
    end
  end
  if MCP.ctx.noChange or not batch_mutates(a) then run()
  else app.transaction("MCP batch operations", run) end
  return {steps=steps}
end)

-- Extend the range before shrinking it so its endpoints never cross.
local function set_tag_range(tag, first, last)
  if first.frameNumber > tag.toFrame.frameNumber then
    tag.toFrame = last
    tag.fromFrame = first
  else
    tag.fromFrame = first
    tag.toFrame = last
  end
end

-- Move the original cels, including links and user data. The caller owns
-- the undo transaction and remaps tracks using the final timeline only.
local function relocate_frame(spr, from, to)
  if from == to then return end
  local duration = MCP.duration_ms(spr.frames[from])
  -- Removing a tag's only frame would destroy the tag and its metadata.
  local singles = {}
  for _, tag in ipairs(spr.tags) do
    if tag.fromFrame.frameNumber == from and tag.toFrame.frameNumber == from then
      singles[#singles+1] = tag
    end
  end
  local insertAt = to > from and to + 1 or to
  spr:newEmptyFrame(insertAt)
  local src = from >= insertAt and from + 1 or from
  for _, e in ipairs(walk_layers(spr, {})) do
    if not e.layer.isGroup then
      local c = e.layer:cel(src)
      if c then c.frameNumber = insertAt end
    end
  end
  MCP.set_duration_ms(spr.frames[insertAt],duration)
  for _, tag in ipairs(singles) do
    local dest = spr.frames[insertAt]
    set_tag_range(tag,dest,dest)
  end
  spr:deleteFrame(spr.frames[src])
end

handler("add_frames", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local count = a.count or 1
  native_integer(#spr.frames + count,"frames",1,65535)
  local at = a.at or (#spr.frames + 1)
  if at > #spr.frames + 1 then fail("'at' out of range") end
  if a.copyFrom then MCP.frame(spr, a.copyFrom) end
  local tracks = MCP.timeline_tracks(spr)
  local copies
  if not a.empty then
    copies = {source=a.copyFrom or math.max(1,at-1),first=at,count=count}
  end
  local plan = MCP.frame_remaps(spr,function(n) return n >= at and n+count or n end,copies)
  local created = {}
  app.transaction("MCP add frames", function()
    for i = 1, count do
      local inserted, source = at + i - 1, nil
      if a.empty then
        spr:newEmptyFrame(inserted)
      else
        source = a.copyFrom or math.max(1, inserted - 1)
        if a.copyFrom and at <= a.copyFrom then source = source + i - 1 end
        -- Aseprite 1.3 returns a handle at the source index. The new cel
        -- actually follows it, so moving that handle would move the original.
        spr:newFrame(source)
        relocate_frame(spr, source + 1, inserted)
      end
      remap_tracks(spr, tracks, function(n) return n >= inserted and n+1 or n end, source, inserted)
      if a.durationMs then MCP.set_duration_ms(spr.frames[inserted],a.durationMs) end
      created[#created + 1] = inserted
    end
    MCP.apply_frame_remaps(plan)
  end)
  return { created = json.array(created), frames = #spr.frames }
end)

handler("delete_frames", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local list,removed = edit_frames(spr, a)
  if #list >= #spr.frames then fail("Cannot delete every frame") end
  local tracks = MCP.timeline_tracks(spr)
  local destinations,kept = {},0
  for n=1,#spr.frames do
    if not removed[n] then
      kept = kept+1
      destinations[n] = kept
    end
  end
  local function destination(n) return destinations[n] end
  local plan = MCP.frame_remaps(spr,destination)
  table.sort(list, function(x, y) return x > y end)
  app.transaction("MCP delete frames", function()
    for _, n in ipairs(list) do
      spr:deleteFrame(spr.frames[n])
    end
    MCP.apply_frame_remaps(plan)
    remap_tracks(spr,tracks,destination)
  end)
  return { deleted = json.array(list), frames = #spr.frames }
end)

handler("set_frame_duration", true, function(a)
  local spr = MCP.sprite(a.sprite)
  if a.durationMs == nil then fail("durationMs is required") end
  local list = edit_frames(spr, a)
  app.transaction("MCP frame duration", function()
    for _, n in ipairs(list) do MCP.set_duration_ms(spr.frames[n],a.durationMs) end
  end)
  local fr = {}
  for i, f in ipairs(spr.frames) do fr[i] = MCP.duration_ms(f) end
  return { frameDurationsMs = json.array(fr) }
end)

-- Only duration corrections are deterministic. Keep empty frames and
-- repeated poses intact: both may be intentional timing choices.
handler("repair_animation", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local seen, changes = {}, {}
  for _, fix in ipairs(a.changes) do
    local n = fix.frame
    if seen[n] then fail("Duplicate repair frame %d", n) end
    seen[n] = true
    if n > #spr.frames then fail("Missing repair frame %d", n) end
    local ms = MCP.duration_ms(spr.frames[n])
    if ms ~= fix.durationMs then
      if ms ~= fix.expectedMs then fail("Stale repair frame %d", n) end
      changes[#changes+1] = fix
    end
  end
  if #changes > 0 then
    if MCP.ctx.noChange then fail("Animation changed during timing check") end
    app.transaction("MCP repair animation timing", function()
      for _, fix in ipairs(changes) do
        MCP.set_duration_ms(spr.frames[fix.frame],fix.durationMs)
      end
    end)
  end
  return { applied = #changes }
end)

-- Inserting a frame can silently expand a neighbouring tag. Plan all ranges
-- from the original timeline, including nested and overlapping tags. With
-- the source removed, every other frame keeps its relative order.
local function plan_move(spr,from,to)
  local function destination(n)
    if n == from then return to end
    if n > from and n <= to then return n-1 end
    if n >= to and n < from then return n+1 end
    return n
  end
  local ranges = {}
  for _,tag in ipairs(spr.tags) do
    local a,b = tag.fromFrame.frameNumber,tag.toFrame.frameNumber
    local first,last = destination(a),destination(b)
    if a~=b and a<=from and from<=b then
      first = math.min(to,destination(a==from and a+1 or a))
      last = math.max(to,destination(b==from and b-1 or b))
    end
    if last-first~=b-a then fail("Move would split tag '%s' into separate ranges",tag.name) end
    ranges[#ranges+1] = {tag=tag,first=first,last=last}
  end
  return destination,ranges,MCP.frame_remaps(spr,destination)
end

handler("move_frame", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local from = MCP.frame(spr, a.from).frameNumber
  local to = a.to
  if to < 1 or to > #spr.frames then fail("'to' out of range") end
  if from == to then return { frames = #spr.frames } end
  local tracks = MCP.timeline_tracks(spr)
  local destination,ranges,plan = plan_move(spr,from,to)
  app.transaction("MCP move frame", function()
    relocate_frame(spr, from, to)
    MCP.apply_frame_remaps(plan)
    for _,r in ipairs(ranges) do
      if r.tag.fromFrame.frameNumber~=r.first or r.tag.toFrame.frameNumber~=r.last then
        set_tag_range(r.tag,spr.frames[r.first],spr.frames[r.last])
      end
    end
    remap_tracks(spr,tracks,destination)
  end)
  return { frames = #spr.frames }
end)

----------------------------------------------------------------------
-- Handlers: cels
----------------------------------------------------------------------

handler("get_cels", false, function(a)
  local spr = MCP.sprite(a.sprite)
  local res = {}
  local layer = a.layer ~= nil and MCP.layer(spr, a.layer) or nil
  local frames
  if a.frame ~= nil or a.frames ~= nil or a.from ~= nil or a.to ~= nil or a.tag ~= nil then frames = {}
    for _, n in ipairs(MCP.frame_list(spr, a)) do frames[n] = true end
  end
  for _, c in ipairs(spr.cels) do
    if (layer == nil or c.layer == layer) and (frames == nil or frames[c.frameNumber]) then
      res[#res + 1] = MCP.cel_info(c)
    end
  end
  return json.array(res)
end)

local function check_destination(layer, frame, overwrite)
  if layer:cel(frame) and not overwrite then
    fail("Destination cel exists; pass overwrite=true to replace it")
  end
end

handler("update_cel", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local l = writable(MCP.layer(spr, a.layer))
  local f = MCP.frame(spr, a.frame)
  local c = l:cel(f)
  if not c then fail("No cel at layer '%s' frame %d", l.name, f.frameNumber) end
  local dest = a.toFrame and MCP.frame(spr, a.toFrame)
  if dest and dest.frameNumber ~= f.frameNumber then check_destination(l, dest, a.overwrite) end
  -- Only z-index and timeline position are independent of linked cel data.
  if a.x or a.y or a.dx or a.dy or a.opacity or a.color or a.data or a.properties then
    independent(l, {[f.frameNumber]=true})
  end
  app.transaction("MCP update cel", function()
    if a.x or a.y or a.dx or a.dy then
      c.position = native_position((a.x or c.position.x) + (a.dx or 0), (a.y or c.position.y) + (a.dy or 0))
    end
    if a.opacity ~= nil then c.opacity = a.opacity end
    if a.zIndex ~= nil then c.zIndex = a.zIndex end
    if a.color ~= nil then c.color = MCP.color(a.color) end
    if a.data ~= nil then c.data = a.data end
    if a.properties ~= nil then for k, v in pairs(a.properties) do c.properties[k] = v end end
    if dest and dest.frameNumber ~= f.frameNumber then c.frame = dest end
  end)
  return MCP.cel_info(c)
end)

handler("delete_cel", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local l = writable(MCP.layer(spr, a.layer))
  local list = edit_frames(spr, a)
  local deleted = {}
  app.transaction("MCP delete cels", function()
    for _, n in ipairs(list) do
      local c = l:cel(n)
      if c then spr:deleteCel(c); deleted[#deleted + 1] = n end
    end
  end)
  return { layer = MCP.layer_path(l), deletedFrames = json.array(deleted) }
end)

-- Palette indices belong to a document. Map the used colors, keeping
-- transparency distinct even when an opaque entry has the same RGBA.
function MCP.convert_image(img, src, srcBackground, dst, dstBackground)
  if img.colorMode == dst.colorMode and img.colorMode ~= ColorMode.INDEXED then return img:clone() end
  local sourceMask = src and transparent_index(src,srcBackground)
  local targetMask = transparent_index(dst,dstBackground)
  local out = new_image(dst,img.width,img.height)
  local indexed = dst.colorMode == ColorMode.INDEXED
  local indices = {}
  if indexed then
    local pal = dst.palettes[1]
    for i=0,#pal-1 do
      if i ~= targetMask then
        local key = pal:getColor(i).rgbaPixel
        if not indices[key] then indices[key] = i end
      end
    end
  end
  local function convert(px)
    local color
    if img.colorMode == ColorMode.INDEXED then
      if px == sourceMask then
        color = Color{r=0,g=0,b=0,a=0}
      else
        color = src.palettes[1]:getColor(px)
      end
    elseif img.colorMode == ColorMode.GRAY then
      color = Color{gray=pc.grayaV(px),alpha=pc.grayaA(px)}
    else
      color = Color{r=pc.rgbaR(px),g=pc.rgbaG(px),b=pc.rgbaB(px),a=pc.rgbaA(px)}
    end
    if not indexed then return dst.colorMode == ColorMode.GRAY and color.grayPixel or color.rgbaPixel end
    if color.alpha == 0 and targetMask ~= nil then return targetMask end
    return indices[color.rgbaPixel] or fail("Destination palette lacks %s",MCP.color_out(color))
  end
  local cache = {}
  for it in img:pixels() do
    local px = it()
    local value = cache[px]
    if value == nil then
      value = convert(px)
      if img.colorMode == ColorMode.INDEXED or indexed then cache[px] = value end
    end
    out:drawPixel(it.x,it.y,value)
  end
  return out
end

local function copy_cel(spr, a)
  local srcSpr = a.fromSprite ~= nil and resolve_sprite(a.fromSprite) or spr
  if srcSpr ~= spr then app.sprite = spr end
  local sl = MCP.layer(srcSpr, a.fromLayer)
  local sf = MCP.frame(srcSpr, a.fromFrame)
  local c = sl:cel(sf)
  if not c then fail("No source cel") end
  local dl = (a.toLayer ~= nil or srcSpr ~= spr) and MCP.layer(spr, a.toLayer) or sl
  writable(dl)
  local df = (a.toFrame ~= nil or srcSpr ~= spr) and MCP.frame(spr, a.toFrame) or sf
  if sl == dl and sf.frameNumber == df.frameNumber then fail("Source and destination are the same cel") end
  check_destination(dl, df, a.overwrite)
  local img
  if sl.isTilemap and dl.isTilemap then check_tileset(sl.tileset,dl.tileset) end
  if srcSpr == spr and sl.isBackground == dl.isBackground and sl.isTilemap == dl.isTilemap then
    img = c.image:clone()
  elseif sl.isTilemap or dl.isTilemap then
    fail("Cannot remap tilemap cels")
  else
    img = MCP.convert_image(c.image,srcSpr,sl.isBackground,spr,dl.isBackground)
  end
  local pos = c.position
  if a.x ~= nil or a.y ~= nil then pos = native_position(a.x or pos.x, a.y or pos.y) end
  local nc, opacity = nil, c.opacity
  app.transaction("MCP copy cel",function()
    nc = spr:newCel(dl, df, img, pos)
    nc.opacity = opacity
  end)
  return MCP.cel_info(nc)
end

handler("copy_cel", true, function(a)
  local spr = MCP.sprite(a.sprite)
  if a.fromSprite ~= nil and persistent() then
    return with_inputs(function() return copy_cel(spr, a) end)
  end
  return copy_cel(spr, a)
end)

----------------------------------------------------------------------
-- Handlers: pixels
----------------------------------------------------------------------

-- Collects pixel writes from `pixels`, `rows`+`legend`, returning {x, y, value-spec}.
local function collect_pixels(a)
  local list = {}
  if a.pixels then
    for _, p in ipairs(a.pixels) do
      local x, y, c = p.x or p[1], p.y or p[2], p.color or p.c or p[3]
      list[#list + 1] = { x, y, c }
    end
  end
  if a.rows then
    local legend = a.legend or {}
    local ox, oy = a.x or 0, a.y or 0
    for ry, row in ipairs(a.rows) do
      local cx = 0
      for ch in row:gmatch(utf8.charpattern) do
        local spec = legend[ch]
        if spec == nil and ch ~= " " and ch ~= "." then
          fail("Character '%s' in rows has no entry in legend", ch)
        end
        if spec ~= nil and spec ~= json.null then
          list[#list + 1] = { ox + cx, oy + ry - 1, spec }
        elseif ch == "." and legend["."] == nil and a.dotIsTransparent ~= false then
          -- "." without a legend entry is left untouched
        end
        cx = cx + 1
      end
    end
  end
  return list
end

handler("draw_pixels", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local layer = MCP.layer(spr, a.layer)
  local frame = MCP.frame(spr, a.frame)
  local list = collect_pixels(a)
  if #list == 0 then fail("Nothing to draw: pass 'pixels' or 'rows'+'legend'") end
  writable(layer)
  if layer.isGroup or layer.isTilemap then fail("Choose an image layer, use edit_tiles for tilemaps") end
  local cel = layer:cel(frame)
  local minx, miny, maxx, maxy = math.huge, math.huge, -math.huge, -math.huge
  local canvas = spr.bounds
  local kept = {}
  for _, p in ipairs(list) do
    if a.clip == false or canvas:contains(Point(p[1], p[2])) then
      kept[#kept + 1] = p
      if p[1] < minx then minx = p[1] end
      if p[2] < miny then miny = p[2] end
      if p[1] > maxx then maxx = p[1] end
      if p[2] > maxy then maxy = p[2] end
    end
  end
  if #kept == 0 then return { drawn = 0, note = "All pixels fell outside the canvas" } end
  local img, origin
  if cel then
    img, origin = MCP.grow_image(spr, cel, Rectangle(minx, miny, maxx - minx + 1, maxy - miny + 1))
  else
    img = new_image(spr, spr.width, spr.height)
    img:clear()
    origin = Point(0,0)
  end
  local cache = {}
  local blend = a.blend == true
  for _, p in ipairs(kept) do
    local key = type(p[3]) == "table" and json.encode(p[3]) or p[3]
    local px = cache[key]
    if px == nil then px = MCP.pixel(img, p[3], spr); cache[key] = px end
    local x, y = p[1] - origin.x, p[2] - origin.y
    if blend and img.colorMode == ColorMode.RGB then
      local one = Image(1, 1, ColorMode.RGB)
      one:drawPixel(0, 0, px)
      img:drawImage(one, Point(x, y), 255, BlendMode.NORMAL)
    else
      img:drawPixel(x, y, px)
    end
  end
  cel = commit_image(spr,layer,frame,img,origin)
  return { drawn = #kept, cel = MCP.cel_info(cel) }
end)

local function read_pixel(img, x, y, mask)
  local px = img:getPixel(x,y)
  if px == mask then return nil end
  local value = MCP.pixel_out(img,px)
  if type(value) == "string" and value:sub(-2) == "00" then return nil end
  return value
end

local function legend_rows(width, height, read)
  local symbols = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789#$%&*+-=?@^~!<>/|"
  local legend, lookup, rows, n = { ["."] = "transparent" }, {}, {}, 0
  for y=0,height-1 do
    local row = {}
    for x=0,width-1 do
      local v = read(x,y)
      local sym = "."
      if v ~= nil then
        sym = lookup[v]
        if not sym then
          n = n + 1
          if n > #symbols + 0x51FF then fail("Too many colors for a legend, reduce the region") end
          sym = n <= #symbols and symbols:sub(n,n) or utf8.char(0x4E00 + n - #symbols - 1)
          lookup[v], legend[sym] = sym, v
        end
      end
      row[x+1] = sym
    end
    rows[y+1] = table.concat(row)
  end
  return json.array(rows),legend
end

handler("get_pixels", false, function(a)
  local spr = MCP.sprite(a.sprite)
  local frame = MCP.frame(spr, a.frame)
  local r = a.rect and rect_in(a.rect) or Rectangle(0, 0, spr.width, spr.height)
  local maxArea = a.maxPixels or 16384
  if r.width * r.height > maxArea then
    fail("Region %dx%d exceeds maxPixels=%d; pass a smaller rect or raise maxPixels", r.width, r.height, maxArea)
  end
  local src, ox, oy, background
  if a.layer ~= nil then
    local l = MCP.layer(spr, a.layer)
    background = l.isBackground
    local c = l:cel(frame)
    if c and l.isTilemap then
      fail("Layer is a tilemap; use the tilemap tool to read tile indices")
    end
    if c then src, ox, oy = c.image, c.position.x, c.position.y
    else src, ox, oy = new_image(spr, 1, 1), 0, 0; src:clear() end
  else
    src, ox, oy = MCP.render(spr, frame.frameNumber), 0, 0
  end
  local format = a.format or "legend"
  local transparent = transparent_index(spr,background)
  local function read(x, y)
    local ix, iy = x - ox, y - oy
    if ix < 0 or iy < 0 or ix >= src.width or iy >= src.height then return nil end
    return read_pixel(src,ix,iy,transparent)
  end
  local res = { rect = rect_out(r), colorMode = color_mode_name(src.colorMode) }
  if format == "hex" then
    local rows = {}
    for y = r.y, r.y + r.height - 1 do
      local row = {}
      for x = r.x, r.x + r.width - 1 do row[#row + 1] = read(x, y) or json.null end
      rows[#rows + 1] = json.array(row)
    end
    res.rows = json.array(rows)
  else
    res.rows, res.legend = legend_rows(r.width,r.height,function(x,y) return read(r.x+x,r.y+y) end)
  end
  return res
end)

local TOOL_INKS = { simple = Ink.SIMPLE, alpha_compositing = Ink.ALPHA_COMPOSITING,
                    copy_color = Ink.COPY_COLOR, lock_alpha = Ink.LOCK_ALPHA, shading = Ink.SHADING }

handler("use_tool", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local layer = MCP.layer(spr, a.layer)
  local frame = MCP.frame(spr, a.frame)
  writable_frame(layer,frame)
  if not a.tool then fail("'tool' is required") end
  local pts = {}
  for i, p in ipairs(a.points or {}) do pts[i] = point_in(p) end
  if #pts == 0 then fail("'points' is required") end
  MCP.activate(spr, layer, frame)
  local opts = { tool = a.tool, points = pts, layer = layer, frame = frame }
  if a.color ~= nil then opts.color = MCP.color(a.color) end
  if a.bgColor ~= nil then opts.bgColor = MCP.color(a.bgColor) end
  if a.brush ~= nil then
    opts.brush = MCP.brush(a.brush, spr)
  elseif a.brushSize ~= nil then
    opts.brush = Brush{ type = BrushType.CIRCLE, size = a.brushSize }
  end
  if a.ink ~= nil then
    local ink = TOOL_INKS[a.ink:lower():gsub("[%s%-]", "_")]
    if ink == nil then fail("Unknown ink '%s'", a.ink) end
    opts.ink = ink
  end
  if a.opacity ~= nil then opts.opacity = a.opacity end
  if a.tolerance ~= nil then opts.tolerance = a.tolerance end
  if a.contiguous ~= nil then opts.contiguous = a.contiguous end
  if a.pixelPerfect ~= nil then opts.freehandAlgorithm = a.pixelPerfect and 1 or 0 end
  if a.button == "right" then opts.button = MouseButton.RIGHT end
  if a.selectionMode ~= nil then opts.selection = SelectionMode[a.selectionMode:upper()] end
  if a.tilemapMode ~= nil then opts.tilemapMode = TilemapMode[a.tilemapMode:upper()] end
  if a.tilesetMode ~= nil then opts.tilesetMode = TilesetMode[a.tilesetMode:upper()] end
  if a.tool == "gradient" and not app.isUIAvailable then
    -- Aseprite's gradient tool reads dithering options from the context bar,
    -- which does not exist in batch mode (it crashes), so draw it here.
    MCP.linear_gradient(spr, layer, frame, pts[1], pts[#pts], opts.color or app.fgColor,
                        opts.bgColor or app.bgColor, a.opacity or 255)
  else
    app.useTool(opts)
  end
  local res = { tool = a.tool, points = #pts }
  local c = layer.isImage and layer:cel(frame) or nil
  if c then res.cel = MCP.cel_info(c) end
  if not spr.selection.isEmpty then res.selection = rect_out(spr.selection.bounds) end
  return res
end)

handler("draw_image", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local layer = MCP.layer(spr, a.layer)
  local frame = MCP.frame(spr, a.frame)
  if type(a.file) ~= "string" then fail("'file' (an image path) is required") end
  local src = load_image(a.file,spr,layer.isBackground,a.sourceRect and rect_in(a.sourceRect))
  if a.scale and a.scale ~= 1 then
    src:resize{ width = math.max(1, math.floor(src.width * a.scale + 0.5)),
                height = math.max(1, math.floor(src.height * a.scale + 0.5)) }
  end
  if a.width or a.height then
    src:resize{ width = a.width or src.width, height = a.height or src.height }
  end
  local cel = MCP.place_image(spr, layer, frame, src, Point(a.x or 0, a.y or 0),
                              { mode = a.mode, opacity = a.opacity, blendMode = a.blendMode })
  return cel and MCP.cel_info(cel) or {drawn=0}
end)

handler("clear", true, function(a)
  local spr = MCP.sprite(a.sprite)
  if a.useSelection and a.rect then fail("Choose rect or useSelection, not both") end
  local selection = a.useSelection and require_selection(spr)
  local layer = writable(MCP.layer(spr, a.layer))
  local list, selected = edit_frames(spr, a)
  independent(layer,selected)
  local region = selection and selection.bounds or rect_in(a.rect)
  if region and (region.width <= 0 or region.height <= 0) then fail("Expected a positive rectangle") end
  if a.color ~= nil then region = (region or spr.bounds):intersect(spr.bounds) end
  local n = 0
  app.transaction("MCP clear", function()
    for _, fn in ipairs(list) do
      local cel = layer:cel(fn)
      if cel then
        local area = region or cel.bounds
        if a.color == nil then area = area:intersect(cel.bounds) end
        if area.width > 0 and area.height > 0 then
          local img, pos = MCP.grow_image(spr, cel, area)
          local fill = a.color ~= nil and MCP.pixel(img, a.color, spr) or img.spec.transparentColor
          local rect = Rectangle(area.x - pos.x, area.y - pos.y, area.width, area.height)
          local changed = not selection
          if selection then
            for it in img:pixels(rect) do
              if selection:contains(it.x + pos.x, it.y + pos.y) then
                it(fill)
                changed = true
              end
            end
          else
            img:clear(rect, fill)
          end
          if changed then
            cel.image = img
            cel.position = pos
            n = n + 1
          end
        end
      end
    end
  end)
  return { clearedCels = n }
end)

handler("replace_color", true, function(a)
  local spr = MCP.sprite(a.sprite)
  -- Here from/to identify colors, not the endpoints of a frame range.
  local list, selected = edit_frames(spr, { frame = a.frame, frames = a.frames, tag = a.tag })
  local layers = {}
  if a.layer ~= nil then layers[1] = writable(MCP.layer(spr, a.layer))
  else
    for _, e in ipairs(walk_layers(spr, {})) do
      if e.layer.isImage and not e.layer.isTilemap and not locked_ancestor(e.layer) then
        layers[#layers + 1] = e.layer
      end
    end
  end
  for _,layer in ipairs(layers) do independent(layer,selected) end
  local tol = a.tolerance or 0
  local changed = 0
  app.transaction("MCP replace color", function()
    for _, l in ipairs(layers) do
      for _, fn in ipairs(list) do
        local cel = l:cel(fn)
        if cel then
          local img = cel.image:clone()
          local from = MCP.pixel(img, a.from, spr)
          local to = MCP.pixel(img, a.to, spr)
          local n = 0
          for it in img:pixels() do
            local px = it()
            local match = px == from
            if not match and tol > 0 and img.colorMode == ColorMode.RGB then
              match = math.abs(pc.rgbaR(px) - pc.rgbaR(from)) <= tol and math.abs(pc.rgbaG(px) - pc.rgbaG(from)) <= tol
                and math.abs(pc.rgbaB(px) - pc.rgbaB(from)) <= tol and math.abs(pc.rgbaA(px) - pc.rgbaA(from)) <= tol
            end
            if match then it(to); n = n + 1 end
          end
          if n > 0 then cel.image = img; changed = changed + n end
        end
      end
    end
  end)
  return { changedPixels = changed }
end)

handler("apply_filter", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local layer = MCP.layer(spr, a.layer)
  local frame = a.frame ~= nil and MCP.frame(spr, a.frame) or nil
  writable_frame(layer,frame or MCP.frame(spr))
  MCP.activate(spr, layer, frame)
  local cmd = app.command[a.filter]
  if not cmd then fail("Unknown filter command '%s'", tostring(a.filter)) end
  local params = { ui = false }
  for k, v in pairs(a.params or {}) do params[k] = convert_command_value(v) end
  if a.channels then params.channels = a.channels end
  local ok = cmd(params)
  return { filter = a.filter, result = ok }
end)

----------------------------------------------------------------------
-- Handlers: selection
----------------------------------------------------------------------

local function move_bounds(spr, dx, dy)
  local sel = require_selection(spr)
  local moved = Selection()
  moved:add(sel)
  moved.origin = Point(sel.origin.x + dx, sel.origin.y + dy)
  spr.selection = moved
end

handler("select", function(a) return a.action ~= "get" and a.action ~= "save" end, function(a)
  local spr = MCP.sprite(a.sprite)
  local sel = spr.selection
  local mode = a.mode or "replace"
  local action = a.action or "rect"
  local layer = a.layer ~= nil and MCP.layer(spr, a.layer) or nil
  local frame = a.frame ~= nil and MCP.frame(spr, a.frame) or nil
  if action ~= "get" then MCP.activate(spr, layer, frame) end
  if action == "rect" then
    local r = rect_in(a.rect, "rect")
    if not r then fail("rect is required") end
    local s = Selection()
    s:select(r)
    if mode == "replace" then spr.selection = s
    else
      local cur = Selection()
      cur:add(sel)
      if mode == "add" then cur:add(s) elseif mode == "subtract" then cur:subtract(s)
      elseif mode == "intersect" then cur:intersect(s) else fail("bad mode") end
      spr.selection = cur
    end
  elseif action == "ellipse" then
    local r = rect_in(a.rect, "rect")
    app.useTool{ tool = "elliptical_marquee", points = { Point(r.x, r.y), Point(r.x + r.width - 1, r.y + r.height - 1) },
                 selection = SelectionMode[mode:upper()] }
  elseif action == "polygon" then
    local pts = {}
    for i, p in ipairs(a.points or {}) do pts[i] = point_in(p) end
    if #pts < 3 then fail("polygon needs at least three points") end
    -- app.useTool sends one continuous stroke. The click-based polygonal
    -- lasso leaves it unfinished, while the freehand lasso closes its path.
    app.useTool{ tool = "lasso", points = pts, selection = SelectionMode[mode:upper()] }
  elseif action == "magic_wand" then
    app.useTool{ tool = "magic_wand", points = { point_in(a.point) }, selection = SelectionMode[mode:upper()],
                 tolerance = a.tolerance or 0, contiguous = a.contiguous ~= false }
  elseif action == "by_color" then
    app.command.MaskByColor{ ui = false, color = MCP.color(a.color), tolerance = a.tolerance or 0,
                             mode = mode }
  elseif action == "all" then app.command.MaskAll()
  elseif action == "none" then
    if not sel.isEmpty then
      local keep = Selection()
      keep:add(sel)
      MCP.last_selection[spr.id] = keep
    end
    app.command.DeselectMask()
  elseif action == "invert" then app.command.InvertMask()
  elseif action == "reselect" then
    app.command.ReselectMask()
    -- ReselectMask refuses to run from scripts in some states; fall back to
    -- the selection this runtime saw before its last deselect.
    if spr.selection.isEmpty and MCP.last_selection[spr.id] then
      spr.selection = MCP.last_selection[spr.id]
    end
  elseif action == "content" then app.command.MaskContent()
  elseif action == "modify" then
    app.command.ModifySelection{ ui = false, modifier = a.modifier or "expand", quantity = a.quantity or 1,
                                 brush = a.brush or "circle" }
  elseif action == "move" then
    move_bounds(spr,a.dx or 0,a.dy or 0)
  elseif action == "get" then
    -- read only
  elseif action == "save" then
    if type(a.file) ~= "string" then fail("'file' is required") end
    local path = MCP.ctx.stage.file
    if a.file:lower():match("%.msk$") then
      app.command.SaveMask{ ui = false, filename = path }
    else
      -- Any image format: selected pixels are opaque white, the rest transparent.
      local img = Image(spr.width, spr.height, ColorMode.RGB)
      img:clear()
      local white = pc.rgba(255, 255, 255, 255)
      local b = sel.bounds
      for y = math.max(0, b.y), math.min(spr.height, b.y + b.height) - 1 do
        for x = math.max(0, b.x), math.min(spr.width, b.x + b.width) - 1 do
          if sel:contains(x, y) then img:drawPixel(x, y, white) end
        end
      end
      img:saveAs(path)
    end
  elseif action == "load" then
    if type(a.file) ~= "string" then fail("'file' is required") end
    local loaded
    if a.file:lower():match("%.msk$") then
      app.command.LoadMask{ ui = false, filename = a.file }
    else
      local img = load_image(a.file)
      loaded = Selection()
      for y = 0, img.height - 1 do
        local runStart
        for x = 0, img.width do
          local on = false
          if x < img.width then
            local px = img:getPixel(x, y)
            if img.colorMode == ColorMode.RGB then on = pc.rgbaA(px) > 0
            elseif img.colorMode == ColorMode.GRAY then on = pc.grayaA(px) > 0 and pc.grayaV(px) > 0
            else on = px ~= img.spec.transparentColor end
          end
          if on and not runStart then runStart = x
          elseif not on and runStart then
            loaded:add(Rectangle(runStart, y, x - runStart, 1))
            runStart = nil
          end
        end
      end
      if mode == "replace" then spr.selection = loaded
      else
        local cur = Selection()
        cur:add(sel)
        if mode == "add" then cur:add(loaded) elseif mode == "subtract" then cur:subtract(loaded)
        else cur:intersect(loaded) end
        spr.selection = cur
      end
    end
  else
    fail("Unknown select action '%s'", action)
  end
  local res = { empty = spr.selection.isEmpty }
  if not spr.selection.isEmpty then res.bounds = rect_out(spr.selection.bounds) end
  return res
end)

local transform_selection
handler("selection_edit", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local layer = a.layer ~= nil and MCP.layer(spr, a.layer) or nil
  local frame = a.frame ~= nil and MCP.frame(spr, a.frame) or nil
  local act = a.action
  if act ~= "paste" and act ~= "copy" and act ~= "copy_merged" then require_selection(spr) end
  if act == "cut" or act == "paste" or act == "delete" or act == "fill" or act == "stroke"
    or act == "move_content" or act == "new_layer_via_cut" then
    writable_frame(layer or MCP.layer(spr),frame or MCP.frame(spr))
  end
  MCP.activate(spr, layer, frame)
  local function run(command, options)
    local ok
    if options then ok = command(options) else ok = command() end
    if ok == false then fail("Selection command '%s' unavailable", act) end
  end
  if act == "copy" then run(app.command.Copy)
  elseif act == "copy_merged" then run(app.command.CopyMerged)
  elseif act == "cut" then run(app.command.Cut)
  elseif act == "paste" then
    if a.x ~= nil then run(app.command.Paste, { x = a.x, y = a.y or 0 }) else run(app.command.Paste) end
  elseif act == "delete" then run(app.command.Clear)
  elseif act == "fill" or act == "stroke" then
    local command = act == "fill" and app.command.Fill or app.command.Stroke
    if a.color then
      local fg, bg = app.fgColor, app.bgColor
      local ok, err = pcall(function()
        app.fgColor = MCP.color(a.color)
        run(command)
      end)
      app.fgColor, app.bgColor = fg, bg
      if not ok then error(err,0) end
    else
      run(command)
    end
  elseif act == "move_bounds" then
    move_bounds(spr,a.dx or 0,a.dy or 0)
  elseif act == "move_content" then
    local dx, dy = a.dx or 0, a.dy or 0
    if app.isUIAvailable then
      if dx ~= 0 then run(app.command.MoveMask, { target = "content", direction = dx > 0 and "right" or "left", units = "pixel", quantity = math.abs(dx), wrap = a.wrap or false }) end
      if dy ~= 0 then run(app.command.MoveMask, { target = "content", direction = dy > 0 and "down" or "up", units = "pixel", quantity = math.abs(dy), wrap = a.wrap or false }) end
    elseif dx ~= 0 or dy ~= 0 then
      -- MoveMask needs a GUI editor to compute the delta. Reuse the
      -- transactional sampler so linked cels and transparent indices stay safe.
      transform_selection(a)
    end
  elseif act == "new_sprite" then run(app.command.NewSpriteFromSelection)
  elseif act == "new_layer_via_copy" then run(app.command.NewLayer, { viaCopy = true })
  elseif act == "new_layer_via_cut" then run(app.command.NewLayer, { viaCut = true })
  elseif act == "crop" then
    document_edit(spr,"MCP crop",function() crop_selection(spr) end)
  else fail("Unknown selection_edit action '%s'", tostring(act)) end
  local res = { action = act, sprite = app.sprite and MCP.sprite_summary(app.sprite) or nil }
  if app.sprite and not app.sprite.selection.isEmpty then res.selection = rect_out(app.sprite.selection.bounds) end
  return res
end)

----------------------------------------------------------------------
-- Handlers: palette
----------------------------------------------------------------------

-- Capture one owner per linked image before any assignment changes its ID.
local function indexed_images(spr)
  local owners, seen = {}, {}
  for _, c in ipairs(spr.cels) do
    if c.image.colorMode == ColorMode.INDEXED and not seen[c.image.id] then
      seen[c.image.id] = true
      owners[#owners+1] = c
    end
  end
  for _, ts in ipairs(spr.tilesets) do
    for i=1,#ts-1 do
      local tile = ts:tile(i)
      if tile and tile.image.colorMode == ColorMode.INDEXED then owners[#owners+1] = tile end
    end
  end
  return owners
end

local function palette_size(spr, size)
  if spr.colorMode == ColorMode.INDEXED and (size < 1 or size > 256) then
    fail("Indexed palettes hold 1 to 256 colors")
  end
end

local function check_palette(spr, size, previous)
  if spr.colorMode ~= ColorMode.INDEXED then return end
  palette_size(spr,size)
  if spr.transparentColor >= size then fail("Palette would lose its transparent index") end
  if size >= previous then return end
  for _,owner in ipairs(indexed_images(spr)) do
    for pixel in owner.image:pixels() do
      if pixel() >= size then fail("Palette index %d is still in use",pixel()) end
    end
  end
end

function MCP.set_palette(spr, a)
  if type(a) ~= "table" or a[1] ~= nil then a = { colors = a, replace = true } end
  local pal
  if a.file then pal = Palette{ fromFile = a.file }
  elseif a.preset then pal = Palette{ fromResource = a.preset }
  else pal = Palette(spr.palettes[1]) end
  if not pal then fail("Could not load palette") end
  if a.colors then
    local start = a.start or 0
    local needed = start + #a.colors
    palette_size(spr,needed)
    if a.replace then pal:resize(needed)
    elseif needed > #pal then pal:resize(needed) end
    for i, c in ipairs(a.colors) do pal:setColor(start + i - 1, MCP.color(c)) end
  end
  if a.size then pal:resize(a.size) end
  check_palette(spr,#pal,#spr.palettes[1])
  spr:setPalette(pal)
  return pal
end

handler("get_palette", false, function(a)
  local spr = MCP.sprite(a.sprite)
  local pal = spr.palettes[a.index or 1]
  local colors = {}
  for i = 0, #pal - 1 do colors[i + 1] = MCP.color_out(pal:getColor(i)) end
  return { size = #pal, colors = json.array(colors), transparentIndex = spr.colorMode == ColorMode.INDEXED and spr.transparentColor or nil }
end)

handler("set_palette", true, function(a)
  local spr = MCP.sprite(a.sprite)
  if a.fromSprite then
    local previous = #spr.palettes[1]
    app.transaction("MCP generate palette", function()
      app.command.ColorQuantization{ ui = false, withAlpha = a.withAlpha ~= false, maxColors = a.maxColors or 256,
                                     useRange = false, algorithm = a.algorithm }
      check_palette(spr,#spr.palettes[1],previous)
    end)
  else
    MCP.set_palette(spr, a)
  end
  return MCP.handlers.get_palette.fn({ sprite = spr.id })
end)

handler("save_palette", false, function(a)
  local spr = MCP.sprite(a.sprite)
  if type(a.file) ~= "string" then fail("'file' is required") end
  spr.palettes[1]:saveAs(MCP.ctx.stage.file)
  return { saved = a.file }
end)

----------------------------------------------------------------------
-- Handlers: tags and slices
----------------------------------------------------------------------

local function tag_range(spr, first, last)
  if first > last then fail("Tag range starts after its end") end
  return MCP.frame(spr,first), MCP.frame(spr,last)
end

local function apply_tag(t, a)
  if a.name ~= nil then t.name = a.name end
  if a.aniDir ~= nil then t.aniDir = ani_dir(a.aniDir) end
  if a.repeats ~= nil then t.repeats = a.repeats end
  if a.color ~= nil then t.color = MCP.color(a.color) end
  if a.data ~= nil then t.data = a.data end
  if a.properties ~= nil then for k, v in pairs(a.properties) do t.properties[k] = v end end
end

handler("add_tag", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local from, to = a.from or 1, a.to or (a.from or #spr.frames)
  local first,last = tag_range(spr, from, to)
  local t
  app.transaction("MCP add tag", function()
    t = spr:newTag(first, last)
    apply_tag(t, a)
  end)
  return MCP.tag_info(t)
end)

handler("update_tag", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local t = MCP.tag(spr, a.tag)
  local first,last = tag_range(spr, a.from or t.fromFrame.frameNumber, a.to or t.toFrame.frameNumber)
  app.transaction("MCP update tag", function()
    if a.from or a.to then set_tag_range(t,first,last) end
    apply_tag(t, a)
  end)
  return MCP.tag_info(t)
end)

handler("delete_tag", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local t = MCP.tag(spr, a.tag)
  spr:deleteTag(t)
  return { deleted = a.tag }
end)

local function apply_slice(s, a)
  if a.name ~= nil then s.name = a.name end
  if a.bounds ~= nil then s.bounds = rect_in(a.bounds) end
  if a.center == false then s.center = nil
  elseif a.center ~= nil then s.center = rect_in(a.center) end
  if a.pivot == false then s.pivot = nil
  elseif a.pivot ~= nil then s.pivot = point_in(a.pivot) end
  if a.color ~= nil then s.color = MCP.color(a.color) end
  if a.data ~= nil then s.data = a.data end
  if a.properties ~= nil then for k, v in pairs(a.properties) do s.properties[k] = v end end
end

handler("add_slice", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local src = a.copyFrom ~= nil and MCP.slice(spr, a.copyFrom) or nil
  local r = rect_in(a.bounds, "bounds") or (src and src.bounds)
  if not r then fail("bounds is required (or copyFrom)") end
  local s
  app.transaction("MCP add slice", function()
    s = spr:newSlice(r)
    if src then
      if not a.name then s.name = native_strings(src.name .. " copy","slice name") end
      if src.center then s.center = src.center end
      if src.pivot then s.pivot = src.pivot end
      if src.color then s.color = src.color end
      s.data = src.data
      local okP, props = pcall(function()
        local t = {}
        for k, v in pairs(src.properties) do t[k] = v end
        return t
      end)
      if okP then for k, v in pairs(props) do s.properties[k] = v end end
    end
    apply_slice(s, a)
  end)
  return MCP.slice_info(s)
end)

handler("update_slice", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local s = MCP.slice(spr, a.slice)
  app.transaction("MCP update slice", function() apply_slice(s, a) end)
  return MCP.slice_info(s)
end)

handler("delete_slice", true, function(a)
  local spr = MCP.sprite(a.sprite)
  spr:deleteSlice(MCP.slice(spr, a.slice))
  return { deleted = a.slice }
end)

----------------------------------------------------------------------
-- Handlers: tilesets and tilemaps
----------------------------------------------------------------------

local function writable_tileset(spr, ts, deleting)
  local refs = {}
  for _, entry in ipairs(walk_layers(spr, {})) do
    local layer = entry.layer
    if layer.isTilemap and layer.tileset == ts then
      if deleting then refs[#refs + 1] = MCP.layer_path(layer) else writable(layer) end
    end
  end
  if #refs > 0 then fail("Tileset is in use by: %s", table.concat(refs, ", ")) end
end

handler("tileset", function(a) return a.action ~= "list" and a.action ~= "get_tile" end, function(a)
  local spr = MCP.sprite(a.sprite)
  local act = a.action or "list"
  if act == "list" then
    local res = {}
    for i, ts in ipairs(spr.tilesets) do res[i] = MCP.tileset_info(ts, i) end
    return json.array(res)
  elseif act == "add" then
    local size = a.tileSize or { width = 16, height = 16 }
    local ts = spr:newTileset(Rectangle(0, 0, size.width, size.height), a.count or 1)
    if a.name then ts.name = a.name end
    return MCP.tileset_info(ts, #spr.tilesets)
  end
  local ts = MCP.tileset(spr, a.tileset)
  if act ~= "get_tile" then writable_tileset(spr, ts, act == "delete") end
  if act == "update" then
    app.transaction("MCP tileset", function()
      if a.name ~= nil then ts.name = a.name end
      if a.baseIndex ~= nil then ts.baseIndex = a.baseIndex end
      if a.data ~= nil then ts.data = a.data end
      if a.properties ~= nil then for k, v in pairs(a.properties) do ts.properties[k] = v end end
    end)
    return MCP.tileset_info(ts)
  elseif act == "delete" then
    spr:deleteTileset(ts)
    return { deleted = true }
  elseif act == "add_tile" then
    local tile = spr:newTile(ts, a.index)
    return { index = tile.index, tiles = #ts }
  elseif act == "delete_tile" then
    spr:deleteTile(ts, a.index)
    return { tiles = #ts }
  elseif act == "get_tile" then
    local tile = ts:tile(a.index)
    if not tile then fail("No tile %s", tostring(a.index)) end
    local img = tile.image
    local mask = transparent_index(spr,false)
    local rows, legend = legend_rows(img.width,img.height,function(x,y)
      return read_pixel(img,x,y,mask)
    end)
    return { index = a.index, rows = rows, legend = legend, data = nonempty(tile.data) }
  elseif act == "set_tile" then
    local tile = ts:tile(a.index)
    if not tile then fail("No tile %s", tostring(a.index)) end
    local img = tile.image:clone()
    if a.file then
      local src = MCP.to_sprite_mode(spr, load_image(a.file,spr))
      img:drawImage(src, Point(0, 0), 255, BlendMode.SRC)
    end
    for _, p in ipairs(collect_pixels(a)) do img:drawPixel(p[1], p[2], MCP.pixel(img, p[3], spr)) end
    app.transaction("MCP edit tile",function()
      tile.image = img
      if a.data ~= nil then tile.data = a.data end
    end)
    return { index = a.index }
  end
  fail("Unknown tileset action '%s'", act)
end)

handler("tilemap", function(a) return a.action == "set" end, function(a)
  local spr = MCP.sprite(a.sprite)
  local layer = MCP.layer(spr, a.layer)
  if not layer.isTilemap then fail("Layer '%s' is not a tilemap", layer.name) end
  local frame = MCP.frame(spr, a.frame)
  local grid = layer.tileset.grid
  local tw, th = grid.tileSize.width, grid.tileSize.height
  if (a.action or "get") == "get" then
    local cel = layer:cel(frame)
    if not cel then return { empty = true, tileSize = size_out(grid.tileSize) } end
    local img = cel.image
    local rows = {}
    for y = 0, img.height - 1 do
      local row = {}
      for x = 0, img.width - 1 do row[#row + 1] = pc.tileI(img:getPixel(x, y)) end
      rows[#rows + 1] = json.array(row)
    end
    return { origin = point_out(cel.position), tileSize = size_out(grid.tileSize),
             columns = img.width, rows = json.array(rows) }
  end
  writable(layer)
  local cel = layer:cel(frame)
  local img, origin
  if cel then
    img, origin = cel.image:clone(), cel.position
  else
    img = Image(math.ceil(spr.width / tw), math.ceil(spr.height / th), ColorMode.TILEMAP)
    img:clear(0)
    origin = Point(grid.origin.x, grid.origin.y)
  end
  local changed, count = false, #layer.tileset
  local function put(col, row, tile)
    if type(tile) ~= "number" or tile % 1 ~= 0 or tile < 0 or tile >= count then
      fail("Tile index out of range (0..%d)",count-1)
    end
    if col < 0 or row < 0 or col >= img.width or row >= img.height then
      fail("Tile cell (%d,%d) is outside the tilemap (%dx%d)", col, row, img.width, img.height)
    end
    changed = true
    img:drawPixel(col, row, pc.tile(tile, 0))
  end
  for _, c in ipairs(a.cells or {}) do put(c.col or c[1], c.row or c[2], c.tile or c[3]) end
  if a.rows then
    for ry, row in ipairs(a.rows) do
      for rx, tile in ipairs(row) do
        if tile ~= json.null and tile ~= nil and tile ~= -1 then put((a.col or 0) + rx - 1, (a.row or 0) + ry - 1, tile) end
      end
    end
  end
  if changed then commit_image(spr,layer,frame,img,origin) end
  return { columns = img.width, rows = img.height }
end)

----------------------------------------------------------------------
-- Handlers: export / import / render
----------------------------------------------------------------------

handler("export", false, function(a)
  local spr = MCP.sprite(a.sprite)
  if type(a.file) ~= "string" then fail("'file' is required") end
  local stage = MCP.ctx.stage
  local p = { ui = false, filename = stage.file or a.file }
  if a.scale then p.scale = a.scale end
  if a.tag then p.tag = a.tag end
  if a.slice then p.slice = MCP.slice(spr,a.slice).name end

  if a.aniDir then p.aniDir = a.aniDir end
  if a.filenameFormat then
    p.filenameFormat = stage.filenameFormat
    p.filename = app.fs.joinPath(app.fs.filePath(p.filenameFormat),app.fs.fileName(a.file))
  end
  if a.bounds then p.bounds = rect_in(a.bounds) end
  if a.ignoreEmpty ~= nil then p.ignoreEmpty = a.ignoreEmpty end
  if a.playSubtags ~= nil then p.playSubtags = a.playSubtags end
  local function write(doc)
    local tag = p.tag and MCP.tag(doc,p.tag)
    if not p.ignoreEmpty and not p.playSubtags then
      expect_files(p.filename, tag and tag.toFrame.frameNumber-tag.fromFrame.frameNumber+1 or #doc.frames)
    end
    if app.command.SaveFileCopyAs(p) == false then fail("Save failed for " .. a.file) end
  end
  local function run()
    if a.fromFrame == nil and a.toFrame == nil then
      write(spr)
      return
    end
    -- SaveFileCopyAs keeps its frame list between calls in the GUI and appends
    -- fromFrame/toFrame to it, so export a copy trimmed to the range instead.
    local from = MCP.frame(spr, a.fromFrame or 1).frameNumber
    local to = MCP.frame(spr, a.toFrame or #spr.frames).frameNumber
    if from > to then fail("fromFrame is after toFrame") end
    local copy = Sprite(spr)
    local ok, err = pcall(function()
      for i = #copy.frames, 1, -1 do
        if i < from or i > to then copy:deleteFrame(copy.frames[i]) end
      end
      -- Plain frame order: tags would make the export follow playback direction/repeats.
      if not p.tag then
        for i = #copy.tags, 1, -1 do copy:deleteTag(copy.tags[i]) end
      end
      app.sprite = copy
      write(copy)
    end)
    copy:close()
    app.sprite = spr
    if not ok then error(err, 0) end
  end
  if a.layers then
    local layers = {}
    for i, ref in ipairs(a.layers) do layers[i] = MCP.layer(spr, ref) end
    MCP.with_only_layers(spr, layers, run)
  else
    run()
  end
  return { exported = a.file }
end)

handler("export_sprite_sheet", false, function(a)
  local spr = MCP.sprite(a.sprite)
  local p = { ui = false, askOverwrite = false }
  for k, v in pairs(a) do
    if k ~= "sprite" and k ~= "backend" and k ~= "save" then p[k] = v end
  end
  if p.textureFilename == nil then fail("'textureFilename' is required") end
  if p.type == nil then p.type = "horizontal" end
  p.textureFilename = MCP.ctx.stage.textureFilename
  p.dataFilename = MCP.ctx.stage.dataFilename
  if a.tag then MCP.tag(spr, a.tag) end
  local function export()
    if app.command.ExportSpriteSheet(p) == false then fail("Save failed for sprite sheet") end
  end
  if a.layer then
    -- Resolve full paths ourselves. The editor silently ignores unmatched names.
    p.layer = nil
    MCP.with_only_layers(spr, {MCP.layer(spr, a.layer)}, export)
  else
    export()
  end
  return { texture = a.textureFilename, data = a.dataFilename }
end)

handler("import_sprite_sheet", false, function(a)
  if type(a.file) ~= "string" then fail("'file' is required") end
  if MCP.mode == "batch" and not a.saveAs then fail("Batch sheet import requires saveAs") end
  -- Import rewrites the active timeline. Work on a detached copy of the
  -- on-disk sheet, even if a tab with unsaved edits has the same path.
  local source = Sprite{fromFile=a.file, oneFrame=true}
  if not source then fail("Could not load sheet '%s'",a.file) end
  local ok, copy = pcall(function() return Sprite(source) end)
  source:close()
  if not ok then error(copy,0) end
  local spr = created_sprite(copy)
  app.sprite = spr
  local p = { ui = false, type = a.type or "horizontal" }
  local fw, fh = a.frameWidth, a.frameHeight
  if not fw or not fh then fail("frameWidth and frameHeight are required") end
  p.frameBounds = Rectangle(a.x or 0, a.y or 0, fw, fh)
  if type(a.padding) == "number" then p.padding = Size(a.padding, a.padding)
  elseif a.padding then p.padding = Size(a.padding.width or 0, a.padding.height or 0) end
  if a.partialTiles ~= nil then p.partialTiles = a.partialTiles end
  if app.command.ImportSpriteSheet(p) == false then fail("Sheet import failed") end
  if a.saveAs and save_document(spr,a.saveAs,"saveAs") == false then fail("Save failed for " .. a.saveAs) end
  return MCP.sprite_info(spr)
end)

local function same_table(left,right)
  if type(left)~="table" or type(right)~="table" then return left==right end
  for k,v in pairs(left) do if not same_table(v,right[k]) then return false end end
  for k in pairs(right) do if left[k]==nil then return false end end
  return true
end

-- Animation production tools. Plan pixel edits before changing the document.
do
local function editable(layer)
  if not layer.isImage or layer.isTilemap or layer.isReference then
    fail("Choose a regular image layer, got '%s'", layer.name)
  end
  return writable(layer)
end

local function scope(spr, a)
  if a.frames and a.tag then fail("Choose frames or tag, not both") end
  local list, seen = edit_frames(spr, {frames=a.frames or (not a.tag and "all"), tag=a.tag})
  if #list > 512 then fail("Choose 1 to 512 frames") end
  return list, seen
end

local function check_size(pixels)
  if pixels > 8388608 then fail("Operation too large; select fewer frames or a smaller canvas") end
end

local function pixel_value(spr, value)
  if spr.colorMode == ColorMode.INDEXED then
    return palette_index(spr,value)
  end
  if type(value) ~= "string" then fail("Expected a hex color") end
  local c = MCP.color(value)
  return spr.colorMode == ColorMode.GRAY and c.grayPixel or c.rgbaPixel
end

local function palette_at(spr, frame)
  local palettes = spr.palettes
  local lo,hi = 1,#palettes
  while lo < hi do
    local mid = (lo+hi+1)//2
    if palettes[mid].frameNumber <= frame then lo=mid else hi=mid-1 end
  end
  return palettes[lo]
end

-- Palette keys stay at timeline positions. Preserve each used RGBA color,
-- without expanding a shared palette or treating the mask as visible ink.
local function remapped(cel, dest)
  local layer,src = cel.layer,cel.frameNumber
  local spr = layer.sprite
  if src==dest or spr.colorMode~=ColorMode.INDEXED or #spr.palettes==1 then return end
  local before,after = palette_at(spr,src),palette_at(spr,dest)
  if before.frameNumber==after.frameNumber then return end
  if layer.isTilemap or layer.isReference then fail("Cannot remap this layer across palettes") end
  local mask,lookup,map = transparent_index(spr,layer.isBackground),{},{}
  for i=0,math.min(256,#after)-1 do
    if i~=mask then lookup[after:getColor(i).rgbaPixel]=i end
  end
  local img = cel.image:clone()
  local changed = false
  for it in img:pixels() do
    local p = it()
    if p~=mask then
      if not map[p] then
        if p>=#before then fail("Invalid palette index at frame %d",src) end
        local rgba = before:getColor(p).rgbaPixel
        map[p] = p<#after and after:getColor(p).rgbaPixel==rgba and p or lookup[rgba]
        if not map[p] then fail("No exact palette match moving frame %d to %d",src,dest) end
      end
      if map[p]~=p then it(map[p]); changed=true end
    end
  end
  if changed then return img end
end

local function copied_image(cel,dest)
  return remapped(cel,dest) or cel.image:clone()
end

-- Plan from the original pixels to the final frame numbers. Native newFrame
-- can quantize through an intermediate palette before the copy is relocated.
function MCP.frame_remaps(spr,destination,copies)
  local plan,total = {},0
  if spr.colorMode~=ColorMode.INDEXED or #spr.palettes==1 then return plan end
  local function prepare(c,n,convert)
    total = total+c.image.width*c.image.height
    check_size(total)
    local img = convert(c,n)
    if img then plan[#plan+1] = {layer=c.layer,frame=n,image=img} end
  end
  for _,c in ipairs(spr.cels) do
    local src = c.frameNumber
    local n = destination(src)
    if n and n~=src and palette_at(spr,n).frameNumber~=palette_at(spr,src).frameNumber then
      prepare(c,n,remapped)
    end
    if copies and src==copies.source then
      for i=copies.first,copies.first+copies.count-1 do
        prepare(c,i,copied_image)
      end
    end
  end
  return plan
end

function MCP.apply_frame_remaps(plan)
  for _,item in ipairs(plan) do
    local cel = item.layer:cel(item.frame)
    if not cel then fail("Missing palette remap target at frame %d",item.frame) end
    if not cel.image:isEqual(item.image) then
      writable_frame(item.layer,cel.frame)
      cel.image = item.image
    end
  end
end

local function visible(spr, background, frame)
  if spr.colorMode == ColorMode.INDEXED then
    local mask = transparent_index(spr,background)
    local palette = palette_at(spr,frame)
    local alpha = {}
    local size = #palette
    return function(px)
      if px == mask or px >= size then return false end
      if alpha[px] == nil then alpha[px] = palette:getColor(px).alpha end
      return alpha[px] > 0
    end, mask
  elseif spr.colorMode == ColorMode.GRAY then
    return function(px) return pc.grayaA(px) > 0 end, 0
  end
  return function(px) return pc.rgbaA(px) > 0 end, 0
end

local function image_layers(spr, ref)
  if ref then return {editable(MCP.layer(spr, ref))} end
  local layers = {}
  for _, e in ipairs(walk_layers(spr, {})) do
    if not e.layer.isGroup then layers[#layers+1] = editable(e.layer) end
  end
  return layers
end

handler("palette_remap", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local list, selected = scope(spr, a)
  local map = {}
  for _, pair in ipairs(a.mapping) do
    local key = pixel_value(spr, pair.from)
    if map[key] then fail("Duplicate source color") end
    map[key] = pixel_value(spr, pair.to)
  end
  local plan, total, count = {}, 0, 0
  for _, layer in ipairs(image_layers(spr, a.layer)) do
    independent(layer, selected)
    for _, n in ipairs(list) do
      local isVisible = visible(spr,layer.isBackground,n)
      for key in pairs(map) do
        if not isVisible(key) then fail("Transparent source colors cannot be remapped") end
      end
      local c = layer:cel(n)
      if c then
        total = total + c.image.width * c.image.height
        check_size(total)
        local img, changed = c.image:clone(), 0
        for it in img:pixels() do
          local px = it()
          local new = map[px]
          if new and new ~= px then
            if layer.isBackground and not isVisible(new) then fail("Cannot erase background pixels") end
            it(new)
            changed = changed + 1
          end
        end
        if changed > 0 then
          plan[#plan+1] = {cel=c, image=img}
          count = count + changed
        end
      end
    end
  end
  app.transaction("MCP remap palette", function()
    for _, v in ipairs(plan) do v.cel.image = v.image end
  end)
  return {changedPixels=count, changedCels=#plan}
end)

local function copy_properties(src,dst)
  dst.properties("",src.properties)
  for _,key in ipairs(MCP.ctx.args._pluginKeys or {}) do
    local values = src.properties(key)
    if #values>0 then dst.properties(key,values) end
  end
end

handler("mirror_animation", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local list, selected = scope(spr, a)
  local tracks = MCP.timeline_tracks(spr)
  local tag = a.tag and MCP.tag(spr, a.tag)
  if a.newTag then
    if not tag then fail("newTag requires a source tag") end
    native_integer(#spr.frames+#list,"frames",1,65535)
    for _, t in ipairs(spr.tags) do
      if t.name == a.newTag then fail("Tag already exists") end
    end
  end
  local vertical = a.axis == "vertical"
  local target, plan, total = {}, {}, 0
  local last = #spr.frames
  for i, n in ipairs(list) do target[n] = a.newTag and last+i or n end
  for _, layer in ipairs(image_layers(spr)) do
    if not a.newTag then independent(layer, selected) end
    for _, n in ipairs(list) do
      local c = layer:cel(n)
      if c then
        local b = c.bounds
        total = total + b.width*b.height
        check_size(total)
        local img = copied_image(c,target[n])
        img:flip(vertical and FlipType.VERTICAL or FlipType.HORIZONTAL)
        local pos = vertical and native_position(b.x, spr.height-b.y-b.height) or native_position(spr.width-b.x-b.width, b.y)
        plan[#plan+1] = {cel=c, image=img, pos=pos, dest=target[n]}
      end
    end
  end
  local points = tracks[anchorTrack]
  for i = 1, #points do
    local p = points[i]
    if selected[p.frame] then
      if a.newTag then
        p = copy_marker(p, target[p.frame])
        points[#points+1] = p
      end
      if vertical then p.y = MCP.anchor_difference(spr.height-1,p.y)
      else p.x = MCP.anchor_difference(spr.width-1,p.x) end
    end
  end
  app.transaction("MCP mirror animation", function()
    if a.newTag then
      for _, n in ipairs(list) do
        local f = spr:newEmptyFrame(target[n])
        MCP.set_duration_ms(f,MCP.duration_ms(spr.frames[n]))
      end
      -- Aseprite extends tags touching the old end when appending frames.
      for _, t in ipairs(spr.tags) do
        if t.toFrame.frameNumber > last then t.toFrame = spr.frames[last] end
      end
      local copy = spr:newTag(last+1, last+#list)
      copy.name, copy.aniDir, copy.repeats = a.newTag, tag.aniDir, tag.repeats
      copy.color, copy.data = tag.color, tag.data
      copy_properties(tag,copy)
    end
    for _, v in ipairs(plan) do
      local c = v.cel
      if a.newTag then
        local copy = spr:newCel(c.layer, v.dest, v.image, v.pos)
        copy.opacity, copy.zIndex = c.opacity, c.zIndex
        copy.color, copy.data = c.color, c.data
        copy_properties(c,copy)
      else
        c.image, c.position = v.image, v.pos
      end
    end
    if #points > 0 then save_track(spr, anchorTrack, points) end
    if a.newTag then
      local events = tracks[eventTrack]
      local count = #events
      for i=1,count do
        local p = events[i]
        if selected[p.frame] then events[#events+1] = copy_marker(p, target[p.frame]) end
      end
      if #events > count then save_track(spr, eventTrack, events) end
    end
  end)
  local frames = json.array({})
  for i, n in ipairs(list) do frames[i] = target[n] end
  return {frames=frames, tag=a.newTag or a.tag, mirroredCels=#plan}
end)

-- @ASSET_WORKFLOWS@

-- Inverse sampling avoids gaps when enlarging a selection. Coordinates are
-- pixel centers in canvas space, with clockwise angles on the Y-down axis.
local function sample_transform(src, area, mask, dst, origin, cx, cy, a)
  local r = math.rad(a.degrees or 0)
  local cos, sin = math.cos(r), math.sin(r)
  local sx, sy, shear = a.scaleX or 1, a.scaleY or 1, a.shearX or 0
  local centerX, centerY = area.x + area.width/2, area.y + area.height/2
  local selection = mask and Selection()
  local isVisible = visible(src.layer.sprite,false,src.frameNumber)
  local img, pos = src.image, src.position
  local written = 0
  local spr = src.layer.sprite
  local viewport = a.wrap and area or spr.bounds
  local last = viewport.x + viewport.width - 1
  for y = viewport.y, viewport.y+viewport.height-1 do
    local run
    for x = viewport.x, last do
      local dx, dy = x+0.5-cx, y+0.5-cy
      local v = dy*cos - dx*sin
      local u = dx*cos + dy*sin - v*shear
      local tx, ty = math.floor(centerX+u/sx+1e-9), math.floor(centerY+v/sy+1e-9)
      if a.wrap then
        tx = area.x + (tx-area.x) % area.width
        ty = area.y + (ty-area.y) % area.height
      end
      local inside = tx >= area.x and ty >= area.y and tx < area.x+area.width and ty < area.y+area.height
                     and (not mask or mask:contains(tx,ty))
      if a.wrap and inside ~= mask:contains(x,y) then
        fail("Wrapped move would shift pixels outside the selection")
      end
      if inside then
        if selection and not run then run = x end
        local ix, iy = tx-pos.x, ty-pos.y
        if ix >= 0 and iy >= 0 and ix < img.width and iy < img.height then
          local px = img:getPixel(ix, iy)
          if isVisible(px) then
            dst:drawPixel(x-origin.x, y-origin.y, px)
            written = written + 1
          end
        end
      end
      if run and (not inside or x == last) then
        selection:add(Rectangle(run, y, (inside and x+1 or x)-run, 1))
        run = nil
      end
    end
  end
  if written == 0 then fail("No visible transformed pixels on canvas") end
  return selection, written
end

transform_selection = function(a)
  local spr = MCP.sprite(a.sprite)
  local layer = editable(MCP.layer(spr, a.layer))
  if layer.isBackground then fail("Transform requires a transparent layer") end
  local n = MCP.frame(spr, a.frame).frameNumber
  independent(layer, {[n]=true})
  local c = layer:cel(n)
  if not c then fail("No cel on selected frame") end
  local sel = a.rect and Selection(rect_in(a.rect)) or spr.selection
  if sel.isEmpty then fail("Supply rect or make a selection") end
  local area = sel.bounds
  if area.x<0 or area.y<0 or area.x+area.width>spr.width or area.y+area.height>spr.height then
    fail("Selection must be inside the canvas")
  end
  local canvas = Rectangle(0,0,spr.width,spr.height)
  local extent = c.bounds:union(canvas)
  check_size(extent.width*extent.height)
  local img, origin = MCP.grow_image(spr, c, canvas)
  local _, clear = visible(spr,false,n)
  for y = area.y, area.y+area.height-1 do
    for x = area.x, area.x+area.width-1 do
      if sel:contains(x,y) then img:drawPixel(x-origin.x,y-origin.y,clear) end
    end
  end
  local moved, written = sample_transform(c,area,sel,img,origin,
    area.x+area.width/2+(a.dx or 0), area.y+area.height/2+(a.dy or 0), a)
  app.transaction("MCP transform selection", function()
    c.image, c.position = img, origin
    if not a.rect then spr.selection = moved end
  end)
  return {bounds=rect_out(moved.bounds), writtenPixels=written}
end
handler("transform_selection", true, transform_selection)

handler("tween_frames", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local layer = editable(MCP.layer(spr, a.layer))
  if layer.isBackground then fail("Tween requires a transparent layer") end
  local span = a.to - a.from
  if span < 2 or span > 513 then fail("Choose two keys with 1 to 512 intermediate frames") end
  local function key(n)
    local c = layer:cel(MCP.frame(spr,n))
    if not c or c.image:isEmpty() then fail("Missing key at frame %d",n) end
    local b = c.image:shrinkBounds()
    b.x, b.y = c.position.x+b.x, c.position.y+b.y
    return {cel=c, area=b, x=b.x+b.width/2, y=b.y+b.height/2}
  end
  local first, last = key(a.from), key(a.to)
  check_size((span-1)*spr.width*spr.height)
  local ids = {}
  for _, c in ipairs(layer.cels) do ids[c.image.id] = (ids[c.image.id] or 0)+1 end
  for n = a.from+1, a.to-1 do
    local c = layer:cel(n)
    if c and not a.overwrite then fail("Frame %d already has a cel",n) end
    if c and ids[c.image.id]>1 then fail("Unlink frame %d before overwriting",n) end
  end
  local frames = json.array({})
  app.transaction("MCP tween frames", function()
    for n = a.from+1, a.to-1 do
      local t = (n-a.from)/span
      if a.easing == "ease_in" then t = t*t
      elseif a.easing == "ease_out" then t = t*(2-t)
      elseif a.easing == "ease_in_out" then t = t*t*(3-2*t) end
      local function mix(x,y) return x+(y-x)*t end
      local img = new_image(spr,spr.width,spr.height)
      img:clear()
      sample_transform(first.cel,first.area,nil,img,Point(0,0),
        mix(first.x,last.x),mix(first.y,last.y),{degrees=(a.degrees or 0)*t})
      local b = img:shrinkBounds()
      local cropped, pos = Image(img,b), native_position(b.x,b.y)
      local c = layer:cel(n)
      if c then c.image, c.position = cropped, pos else c = spr:newCel(layer,n,cropped,pos) end
      c.opacity = math.floor(mix(first.cel.opacity,last.cel.opacity)+0.5)
      frames[#frames+1] = n
    end
  end)
  return {frames=frames}
end)

handler("generate_outline", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local layer = editable(MCP.layer(spr,a.layer))
  if layer.isBackground then fail("Choose a transparent layer") end
  local list, selected = scope(spr,a)
  independent(layer,selected)
  local inner = a.mode == "inner"
  local radius = a.thickness or 1
  local ink = pixel_value(spr,a.color)
  local filter = a.sourceColor and pixel_value(spr,a.sourceColor)
  local offsets = {}
  for y=-radius,radius do
    for x=-radius,radius do
      if (x~=0 or y~=0) and (a.connectivity==8 or math.abs(x)+math.abs(y)<=radius) then
        offsets[#offsets+1] = {x,y}
      end
    end
  end
  local canvas = Rectangle(0,0,spr.width,spr.height)
  local plan, total, count = {}, 0, 0
  local function outline(c, isVisible)
    local extent = c.bounds:union(canvas)
    total = total + extent.width*extent.height
    check_size(total)
    if total*#offsets > 67108864 then fail("Outline too large; reduce thickness or frame count") end
    local src, pos = c.image, c.position
    local img, origin = MCP.grow_image(spr,c,canvas)
    local changed = 0
    local function pixel(x,y)
      if x<0 or y<0 or x>=spr.width or y>=spr.height then return nil end
      x,y = x-pos.x,y-pos.y
      if x<0 or y<0 or x>=src.width or y>=src.height then return nil end
      local px = src:getPixel(x,y)
      if isVisible(px) then return px end
    end
    for y=0,spr.height-1 do
      for x=0,spr.width-1 do
        local center = pixel(x,y)
        if (inner and center and center~=ink and (not filter or center==filter)) or (not inner and not center) then
          for _,d in ipairs(offsets) do
            local near = pixel(x+d[1],y+d[2])
            if (inner and not near) or (not inner and near and (not filter or filter==near)) then
              img:drawPixel(x-origin.x,y-origin.y,ink)
              changed = changed+1
              break
            end
          end
        end
      end
    end
    if changed>0 then
      plan[#plan+1] = {cel=c,image=img,pos=origin}
      count = count+changed
    end
  end
  for _,n in ipairs(list) do
    local c = layer:cel(n)
    local isVisible = visible(spr,false,n)
    if not isVisible(ink) then fail("Outline color must be visible") end
    if c then outline(c,isVisible) end
  end
  app.transaction("MCP outline", function()
    for _,v in ipairs(plan) do v.cel.image,v.cel.position = v.image,v.pos end
  end)
  return {changedPixels=count, changedCels=#plan}
end)

handler("compose_preview", false, function(a)
  local pixels = a.width*a.height
  check_size(pixels)
  local scene = Image(a.width,a.height,ColorMode.RGB)
  scene:clear(a.background and MCP.color(a.background).rgbaPixel or 0)
  for _,item in ipairs(a.items) do
    local spr = MCP.sprite(item.sprite)
    local n = MCP.frame(spr,item.frame or 1).frameNumber
    pixels = pixels + spr.width*spr.height
    check_size(pixels)
    scene:drawImage(MCP.render(spr,n), Point(item.x,item.y),item.opacity or 255,BlendMode.NORMAL)
  end
  scene:saveAs(a.out)
  return {width=a.width,height=a.height,items=#a.items}
end)

-- Reuse two bounded RGB buffers for the whole timeline. A large canvas
-- is compared tile by tile, including the final partial row and column.
local function frame_comparator(old, current)
  local w, h = math.min(old.width,2048), math.min(old.height,2048)
  local left, right = Image(w,h,ColorMode.RGB), Image(w,h,ColorMode.RGB)
  return function(i)
    for y=0,old.height-1,h do
      for x=0,old.width-1,w do
        local offset = Point(-x,-y)
        left:clear()
        right:clear()
        left:drawSprite(old,i,offset)
        right:drawSprite(current,i,offset)
        if not left:isEqual(right) then return false end
      end
    end
    return true
  end
end

-- Image:isEqual ignores RGB under zero alpha. Compare stored pixels in
-- bounded strips, excluding padding at the end of each row.
local function same_pixels(l,r)
  if l.width ~= r.width or l.height ~= r.height or l.colorMode ~= r.colorMode then return false end
  local width = l.width*l.bytesPerPixel
  local rows = math.max(1,4194304//width)
  for y=0,l.height-1,rows do
    local a,b = l,r
    if rows < l.height then
      local rect = Rectangle(0,y,l.width,math.min(rows,l.height-y))
      a,b = Image(l,rect),Image(r,rect)
    end
    local x,z = a.bytes,b.bytes
    if x ~= z then
      if a.rowStride == width and b.rowStride == width then return false end
      for n=0,a.height-1 do
        local u,v = n*a.rowStride,n*b.rowStride
        if x:sub(u+1,u+width) ~= z:sub(v+1,v+width) then return false end
      end
    end
  end
  return true
end

local function same_cels(a,b)
  if not a or not b or a.isGroup or b.isGroup then
    return (not a or a.isGroup or #a.cels == 0) and (not b or b.isGroup or #b.cels == 0)
  end
  local left, right = a.cels, b.cels
  if #left ~= #right then return false end
  -- Image IDs are local to each document. Compare the first frame of
  -- each linked group instead of comparing the IDs themselves.
  local seenLeft, seenRight = {}, {}
  for i,c in ipairs(left) do
    local d = right[i]
    if not same_table(cel_properties(c),cel_properties(d)) then return false end
    local l,r = c.image,d.image
    if seenLeft[l.id] ~= seenRight[r.id] then return false end
    if not seenLeft[l.id] then
      if not same_pixels(l,r) then return false end
      seenLeft[l.id],seenRight[r.id] = i,i
    end
  end
  return true
end

local function layer_delta(index,before,after,cels)
  local keys,fields,omitted = {},json.array({}),json.array({})
  for k in pairs(before or {}) do keys[k] = true end
  for k in pairs(after or {}) do keys[k] = true end
  for k in pairs(keys) do
    if k ~= "index" and not same_table((before or {})[k],(after or {})[k]) then
      fields[#fields+1] = k
    end
  end
  table.sort(fields)
  local function summary(layer)
    if not layer then return json.null end
    return {name=#layer.name<=512 and layer.name or nil,visible=layer.visible,
            type=layer.type,celCount=layer.celCount}
  end
  local left,right = summary(before),summary(after)
  local function large(v) return type(v)=="string" and #v>512 end
  for _,k in ipairs(fields) do
    local a,b = (before or {})[k],(after or {})[k]
    if k=="properties" or large(a) or large(b) then
      omitted[#omitted+1] = k
    else
      if before then left[k] = a == nil and json.null or a end
      if after then right[k] = b == nil and json.null or b end
    end
  end
  return {index=index,before=left,after=right,celsChanged=cels,changedFields=fields,omittedFields=omitted}
end

-- A stack position is not a stable layer identity. Report both sides of
-- each changed position instead of guessing whether a layer was renamed.
local function layer_changes(old,current)
  local left,right = walk_layers(old,{}),walk_layers(current,{})
  local changes,count = json.array({}),0
  for i=1,math.max(#left,#right) do
    local a,b = left[i],right[i]
    local before = a and MCP.layer_info(a.layer,i,a.path)
    local after = b and MCP.layer_info(b.layer,i,b.path)
    local cels = not same_cels(a and a.layer,b and b.layer)
    if cels or not same_table(before,after) then
      count = count+1
      if count <= 64 then
        changes[#changes+1] = layer_delta(i,before,after,cels)
      end
    end
  end
  return {before=#left,after=#right,count=count,entries=changes,truncated=count>#changes}
end

local function same_palettes(a,b)
  local left,right = a.palettes,b.palettes
  if #left ~= #right then return false end
  -- The Palettes userdata throws on the extra lookup made by ipairs.
  for i=1,#left do
    local p,q = left[i],right[i]
    if #p ~= #q or p.frameNumber ~= q.frameNumber then return false end
    for j=0,#p-1 do
      if p:getColor(j).rgbaPixel ~= q:getColor(j).rgbaPixel then return false end
    end
  end
  return true
end

-- Compare tile user data in place, without retaining a table per tile.
local function same_tile_metadata(old,current)
  if #old.tilesets ~= #current.tilesets then return false end
  for i=1,#old.tilesets do
    local a,b = old.tilesets[i],current.tilesets[i]
    if #a ~= #b then return false end
    for index=0,#a-1 do
      local l,r = a:tile(index),b:tile(index)
      if (l == nil) ~= (r == nil) then return false end
      if l and (l.data ~= r.data or not same_table(props_out(l),props_out(r))) then return false end
    end
  end
  return true
end

local function snapshot_metadata(s)
  local out = {mode=color_mode_name(s.colorMode),transparent=s.transparentColor,
    pixelRatio=size_out(s.pixelRatio),grid=rect_out(s.gridBounds),uuids=s.useLayerUuids,
    data=nonempty(s.data),properties=props_out(s),slices={},tilesets={}}
  if s.color then out.color = MCP.color_out(s.color) end
  for i,v in ipairs(s.slices) do out.slices[i] = MCP.slice_info(v) end
  for i,v in ipairs(s.tilesets) do out.tilesets[i] = MCP.tileset_info(v,i) end
  return out
end

-- The Lua API can fetch a named property map, but cannot list namespace
-- names. A private native copy also describes unsaved plugin properties.
handler("asset_target",false,function(a)
  local src = resolve_sprite(a.sprite)
  if a.file then
    native_document(src)
    if src:saveCopyAs(a.file)==false then fail("Could not inspect sprite metadata") end
  end
  local doc = documents[src.id]
  return {id=src.id,filename=src.filename,source=doc and doc.source,
          temporary=MCP.ctx.query and #MCP.ctx.query.opened>0,revision=MCP.revision(src.id)}
end)

handler("snapshot", false, function(a)
  if a.action=="create" then
    local src = MCP.sprite(a.sprite)
    native_document(src)
    if src:saveCopyAs(a.file) == false then fail("Could not write snapshot") end
    return {frames=#src.frames}
  end
  local current = a.action=="compare" and MCP.sprite(a.sprite)
  local old = MCP.sprite(a.file)
  if a.action=="restore" then return {frames=#old.frames} end
  local left,right = old.frames,current.frames
  local length = math.max(#left,#right)
  local resized = old.width~=current.width or old.height~=current.height
  local equal = not resized and frame_comparator(old,current)
  local diff, timing = json.array({}), json.array({})
  for i=1,length do
    local absent = i>#left or i>#right
    if absent or resized or not equal(i) then diff[#diff+1]=i end
    if absent or MCP.duration_ms(left[i])~=MCP.duration_ms(right[i]) then timing[#timing+1]=i end
  end
  local function tags(s)
    local out = {}
    for i,t in ipairs(s.tags) do out[i] = MCP.tag_info(t) end
    return out
  end
  return {changedFrames=diff, timingChanges=timing, canvasChanged=resized,
          layerChanges=layer_changes(old,current),
          paletteChanged=not same_palettes(old,current),
          metadataChanged=not same_table(snapshot_metadata(old),snapshot_metadata(current))
            or not same_tile_metadata(old,current),
          limitations=json.array({"Layer entries compare stack positions, up to 64 changes. Names over 512 bytes are omitted.",
            "Tile artwork, color profiles and private extension properties are not fully compared."}),
          anchorsChanged=not same_table(MCP.inspect_track(old,anchorTrack),MCP.inspect_track(current,anchorTrack)),
          eventsChanged=not same_table(MCP.inspect_track(old,eventTrack),MCP.inspect_track(current,eventTrack)),
          tagsChanged=not same_table(tags(old),tags(current)),
          frames=#current.frames, snapshotFrames=#old.frames}
end)
end

local function playback_order(list, dir)
  if MCP.reverse_playback(dir) then
    for i = 1, #list // 2 do
      local j = #list - i + 1
      list[i], list[j] = list[j], list[i]
    end
  end
  if dir == "ping_pong" or dir == "ping_pong_reverse" then
    for i = #list - 1, 2, -1 do list[#list+1] = list[i] end
  end
end

-- Preserve each physical cell once. Each clip describes a cycle of playback,
-- including repeated cells in ping-pong tags and overlapping source tags.
local function atlas_tracks(spr, tag, first, last)
  local function selected(track)
    local result = json.array({})
    for _, p in ipairs(read_track(spr,track)) do
      if p.frame >= first and p.frame <= last then result[#result+1] = p end
    end
    return result
  end
  local clips, total = json.array({}), 0
  for _, t in ipairs(spr.tags) do
    if not tag or t.name == tag then
      local from,to = t.fromFrame.frameNumber,t.toFrame.frameNumber
      if from < first or to > last or (tag and #clips>0) then fail("Ambiguous tag '%s'",t.name) end
      local cells = json.array({})
      for n=from,to do cells[#cells+1] = n-first end
      local dir = ani_dir_name(t.aniDir)
      playback_order(cells,dir)
      total = total+#cells
      if total > 16384 then fail("Too many clip entries; export one tag at a time") end
      clips[#clips+1] = {name=t.name, direction=dir, repeats=t.repeats, cells=cells}
    end
  end
  return {anchors=selected(anchorTrack),events=selected(eventTrack),clips=clips}
end

-- Keep explicit layouts exact. For an engine-limited atlas, prefer the
-- usual eight columns, then the nearest layout that fits both axes.
local function atlas_layout(spr, count, a)
  local limit = a.atlasLimit or 65535
  local preferred = a.atlas and math.min(8,count) or math.ceil(math.sqrt(count))
  local function fits(cols)
    local w,h = cols*spr.width, math.ceil(count/cols)*spr.height
    return w <= limit and h <= limit and w*h <= 8388608
  end
  local cols = a.columns or preferred
  if not fits(cols) then
    if not a.atlasLimit then fail("Frame atlas too large; select fewer frames or a smaller sprite") end
    if a.columns then
      fail("Unity atlas with %d columns exceeds %d px per side or 8 megapixels; omit columns for automatic layout",cols,limit)
    end
    local best
    for candidate=1,count do
      if fits(candidate) and (not best or math.abs(candidate-preferred)<math.abs(best-preferred)) then
        best = candidate
      end
    end
    if not best then fail("Unity atlas cannot fit %d px per side and 8 megapixels; reduce dimensions or frame count",limit) end
    cols = best
  end
  return cols,cols*spr.width,math.ceil(count/cols)*spr.height
end

-- Render a bounded, gapless atlas in a single editor call.
function MCP.inspect_frames(spr, a)
  if a.frames and a.tag then fail("Choose frames or tag, not both") end
  if not (a.frames or a.tag or a.frame or a.active) then a.frames = "all" end
  local list = MCP.frame_list(spr, a)
  if a.uniqueFrames then
    local physical, seen = {}, {}
    for _,n in ipairs(list) do
      if not seen[n] then physical[#physical+1],seen[n] = n,true end
    end
    list = physical
  elseif a.tag and not a.atlas then
    playback_order(list,ani_dir_name(MCP.tag(spr, a.tag).aniDir))
  end
  if #list < 1 or #list > 512 then fail("Choose 1 to 512 playback frames") end
  local cols, width, height = atlas_layout(spr,#list,a)
  local tracks
  if a.atlas then
    tracks = atlas_tracks(spr,a.tag,list[1],list[#list])
  end
  local sheet = Image(width, height, ColorMode.RGB)
  sheet:clear()
  local duration, markers, outside = json.array({}), json.array({}), json.array({})
  local track = {}
  if a.anchor then
    for _, p in ipairs(read_track(spr,anchorTrack)) do
      if p.name == a.anchor then track[p.frame] = p end
    end
  end
  local clipped = {}
  if a.checkBounds then
    for _, cel in ipairs(spr.cels) do
      local b = cel.bounds
      if b.x < 0 or b.y < 0 or b.x + b.width > spr.width or b.y + b.height > spr.height then
        clipped[cel.frameNumber] = true
      end
    end
  end
  for i, n in ipairs(list) do
    local pos = Point((i-1) % cols * spr.width, (i-1) // cols * spr.height)
    sheet:drawImage(MCP.render(spr, n), pos, 255, BlendMode.SRC)
    duration[i] = MCP.duration_ms(spr.frames[n])
    markers[i] = track[n] or json.null
    outside[i] = clipped[n] or false
  end
  sheet:saveAs(a.out)
  return {filename=spr.filename, width=spr.width, height=spr.height, columns=cols, frames=json.array(list),
          durationsMs=duration, markers=markers, outside=outside, tracks=tracks}
end

handler("inspect_frames", false, function(a)
  local spr = MCP.sprite(a.sprite, a.singleImage)
  -- Session and Live can already hold a numbered image sequence. Never
  -- reopen the disk file over edits, or silently include adjacent images.
  if a.singleImage and #spr.frames > 1 and single_image[app.fs.fileExtension(spr.filename):lower()] then
    if a.tag or (a.frame and a.frame ~= 1) then fail("Choose sequence=true for image sequences") end
    for _, n in ipairs(a.frames or {}) do
      if n ~= 1 then fail("Choose sequence=true for image sequences") end
    end
    if not a.frames then a.frame = 1 end
  end
  local result = MCP.inspect_frames(spr, a)
  if a.style and MCP.mode == "live" and MCP.ctx.query and #MCP.ctx.query.opened == 0 then
    result.styleRevision = MCP.revision(spr.id)
  end
  return result
end)

-- Renders frames to a PNG strip at a.out (the MCP server upscales it for viewing).
handler("render", false, function(a)
  local spr = MCP.sprite(a.sprite)
  if MCP.mode == "live" then MCP.ctx.target = spr end
  local layer = a.layer ~= nil and MCP.layer(spr, a.layer) or nil
  local list = MCP.frame_list(spr, a)
  if #list > 64 then fail("At most 64 frames per preview") end
  local cols = math.min(#list, a.columns or math.ceil(math.sqrt(#list)))
  local rows = math.ceil(#list / cols)
  local gap = (#list > 1) and 1 or 0
  local W = cols * spr.width + (cols - 1) * gap
  local H = rows * spr.height + (rows - 1) * gap
  local area = a.crop or {x=0,y=0,width=W,height=H}
  if area.width < 1 or area.height < 1 or area.width > 65535 or area.height > 65535
     or area.width*area.height > 16777216 then
    fail("Preview exceeds 16 megapixels or invalid dimensions; request a smaller crop")
  end
  if math.abs(area.x) > 2147483647 or math.abs(area.y) > 2147483647 then fail("Invalid crop origin") end
  local sheet = Image(area.width, area.height, ColorMode.RGB)
  sheet:clear()
  for i, fn in ipairs(list) do
    local x = (i-1) % cols * (spr.width+gap) - area.x
    local y = (i-1) // cols * (spr.height+gap) - area.y
    local left, top = math.max(0,x), math.max(0,y)
    local w = math.min(area.width,x+spr.width)-left
    local h = math.min(area.height,y+spr.height)-top
    if w > 0 and h > 0 then
      local img = MCP.render(spr, fn, layer, {x=left-x,y=top-y,width=w,height=h})
      sheet:drawImage(img, Point(left,top), 255, BlendMode.SRC)
    end
  end
  sheet:saveAs(a.out)
  return { file = a.out, frames = json.array(list), columns = cols, rows = rows, gap = gap,
           frameWidth = spr.width, frameHeight = spr.height, width = sheet.width, height = sheet.height }
end)

----------------------------------------------------------------------
-- Handlers: preferences
----------------------------------------------------------------------

handler("preferences", function(a) return a.action == "set" end, function(a)
  local root
  local section = a.section or ""
  if section:sub(1, 5) == "tool." then
    section = section:sub(6)
    root = app.preferences.tool(a.tool or (app.tool and app.tool.id) or "pencil")
  elseif section:sub(1, 9) == "document." then
    section = section:sub(10)
    root = app.preferences.document(MCP.sprite(a.sprite))
  elseif a.tool then root = app.preferences.tool(a.tool)
  elseif a.document then root = app.preferences.document(MCP.sprite(a.sprite))
  else root = app.preferences end
  local sec = root[section]
  if sec == nil then fail("Unknown preferences section '%s'", tostring(a.section)) end
  local target, key = sec, a.option
  if key and key:find("%.") then
    for part in key:gmatch("[^.]+") do
      if target[part] ~= nil and type(target[part]) == "userdata" and part ~= key:match("[^.]+$") then
        target = target[part]
      end
    end
    key = key:match("[^.]+$")
  end
  if a.action == "set" then
    local v = a.value
    if type(v) == "string" and v:match("^#%x+$") then v = MCP.color(v) end
    target[key] = v
  end
  local v = target[key]
  if type(v) == "userdata" then
    local okc, c = pcall(MCP.color_out, v)
    v = okc and c or MCP.describe(v)
  end
  return { section = a.section, option = a.option, value = v }
end)

----------------------------------------------------------------------
-- Text
----------------------------------------------------------------------

-- Built-in 5x7 font for printable ASCII (column-major, bit 0 = top row).
-- Used in batch mode, where Aseprite does not load its fonts.
local FONT5x7 = {
  "0000000000", "00005F0000", "0007000700", "147F147F14", "242A7F2A12", "2313086462",
  "3649552250", "0005030000", "001C224100", "0041221C00", "082A1C2A08", "08083E0808",
  "0050300000", "0808080808", "0060600000", "2010080402", "3E5149453E", "00427F4000",
  "4261514946", "2141454B31", "1814127F10", "2745454539", "3C4A494930", "0171090503",
  "3649494936", "064949291E", "0036360000", "0056360000", "0814224100", "1414141414",
  "0041221408", "0201510906", "324979413E", "7E1111117E", "7F49494936", "3E41414122",
  "7F4141221C", "7F49494941", "7F09090101", "3E41415132", "7F0808087F", "00417F4100",
  "2040413F01", "7F08142241", "7F40404040", "7F0204027F", "7F0408107F", "3E4141413E",
  "7F09090906", "3E4151215E", "7F09192946", "4649494931", "01017F0101", "3F4040403F",
  "1F2040201F", "7F2018207F", "6314081463", "0304780403", "6151494543", "007F414100",
  "0204081020", "0041417F00", "0402010204", "4040404040", "0001020400", "2054545478",
  "7F48444438", "3844444420", "384444487F", "3854545418", "087E090102", "0814545430",
  "7F08040478", "00447D4000", "2040443D00", "007F102844", "00417F4000", "7C04180478",
  "7C08040478", "3844444438", "7C14141408", "081414187C", "7C08040408", "4854545420",
  "043F444020", "3C4040207C", "1C2040201C", "3C4030403C", "4428102844", "0C5050503C",
  "4464544C44", "0008364100", "00007F0000", "0041360800", "0804081008",
}

local function builtin_text_image(text, color, scale, spacing, lineSpacing)
  scale = math.max(1, math.floor(scale or 1))
  spacing = spacing or 1
  lineSpacing = lineSpacing or 1
  local lines = {}
  for line in (text .. "\n"):gmatch("(.-)\r?\n") do lines[#lines + 1] = line end
  local maxLen = 0
  for _, l in ipairs(lines) do maxLen = math.max(maxLen, #l) end
  local w = math.max(1, (maxLen * (5 + spacing) - spacing) * scale)
  local h = math.max(1, (#lines * (7 + lineSpacing) - lineSpacing) * scale)
  local img = Image(w, h, ColorMode.RGB)
  img:clear()
  local px = color.rgbaPixel
  for li, line in ipairs(lines) do
    for ci = 1, #line do
      local code = line:byte(ci)
      local glyph = FONT5x7[code - 31] or FONT5x7[32] -- unknown chars draw as '?'
      for col = 0, 4 do
        local bits = tonumber(glyph:sub(col * 2 + 1, col * 2 + 2), 16)
        for row = 0, 6 do
          if (bits >> row) & 1 == 1 then
            local x0 = ((ci - 1) * (5 + spacing) + col) * scale
            local y0 = ((li - 1) * (7 + lineSpacing) + row) * scale
            for dy = 0, scale - 1 do
              for dx = 0, scale - 1 do img:drawPixel(x0 + dx, y0 + dy, px) end
            end
          end
        end
      end
    end
  end
  return img
end

-- Renders one line with an Aseprite/system font through the PasteText command (GUI only).
local function font_line_image(text, color, fontName, fontSize)
  local w = math.min(4096, math.max(64, math.floor(#text * fontSize * 1.5 + 32)))
  local h = math.min(4096, math.max(32, math.floor(fontSize * 3 + 16)))
  local prev = app.sprite
  local tmp = Sprite(w, h, ColorMode.RGB)
  app.sprite = tmp
  local ok, err = pcall(function()
    app.command.PasteText{ ui = false, text = text, fontName = fontName, fontSize = fontSize,
                           color = color, x = 0, y = 0 }
  end)
  local img = tmp.cels[1] and tmp.cels[1].image:clone() or nil
  tmp:close()
  if prev and prev.isValid then app.sprite = prev end
  if not ok then fail("Text rendering failed: %s", tostring(err)) end
  if not img or img:isEmpty() then return nil end
  local b = img:shrinkBounds()
  return Image(img, Rectangle(0, 0, b.x + b.width, b.y + b.height))
end

handler("draw_text", function(a) return not a.measureOnly end, function(a)
  local spr = MCP.sprite(a.sprite)
  local layer = MCP.layer(spr, a.layer)
  local frame = MCP.frame(spr, a.frame)
  if type(a.text) ~= "string" or a.text == "" then fail("'text' is required") end
  local color = MCP.color(a.color or "#000000")
  local font = a.font or (app.isUIAvailable and "Aseprite" or "builtin")
  local img, used, note
  if font ~= "builtin" then
    if not app.isUIAvailable then
      note = "Aseprite only loads fonts when its window is open; used the built-in 5x7 font"
    else
      local size = a.size or 6
      local lines, imgs, width, height = {}, {}, 0, 0
      for line in (a.text .. "\n"):gmatch("(.-)\r?\n") do lines[#lines + 1] = line end
      local lineHeight = a.lineHeight
      for i, line in ipairs(lines) do
        local li = line ~= "" and font_line_image(line, color, font, size) or nil
        imgs[i] = li
        lineHeight = lineHeight or (li and li.height or math.ceil(size)) + 1
        if li then width = math.max(width, li.width) end
      end
      if width == 0 then
        note = "Font '" .. font .. "' produced no pixels; used the built-in 5x7 font"
      else
        height = lineHeight * #lines
        img = Image(width, height, ColorMode.RGB)
        img:clear()
        for i, li in pairs(imgs) do img:drawImage(li, Point(0, (i - 1) * lineHeight)) end
        used = font
      end
    end
  end
  if not img then
    img = builtin_text_image(a.text, color, a.scale, a.letterSpacing, a.lineSpacing)
    used = "builtin"
  end
  local x, y = a.x or 0, a.y or 0
  if a.align == "center" then x = x - img.width // 2 elseif a.align == "right" then x = x - img.width + 1 end
  if a.measureOnly then
    return { font = used, width = img.width, height = img.height, note = note }
  end
  local cel = MCP.place_image(spr, layer, frame, img, Point(x, y), { opacity = a.opacity })
  return { font = used, bounds = { x = x, y = y, width = img.width, height = img.height },
           cel = cel and MCP.cel_info(cel), note = note }
end)

----------------------------------------------------------------------
-- Vector shapes (GraphicsContext): lines, curves, polygons, ovals, rounded rects
----------------------------------------------------------------------

handler("draw_shapes", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local layer = MCP.layer(spr, a.layer)
  local frame = MCP.frame(spr, a.frame)
  if type(a.shapes) ~= "table" or #a.shapes == 0 then fail("'shapes' must be a non-empty list") end
  local img = Image(spr.width, spr.height, ColorMode.RGB)
  img:clear()
  local gc = img.context
  for i, s in ipairs(a.shapes) do
    local kind = s.type or fail("shape %d needs a 'type'", i)
    local fill = s.fill == true
    local width = s.width or a.width or 1
    gc.antialias = (s.antialias == nil) and (a.antialias == true) or s.antialias
    gc.color = MCP.color(s.color or a.color or "#000000")
    gc.strokeWidth = width
    gc.opacity = s.opacity or 255
    -- Odd stroke widths sit on pixel centers, so offset outlines by half a pixel.
    local o = (not fill and width % 2 == 1) and 0.5 or 0
    local function P(p) local q = point_in(p); return q.x + o, q.y + o end
    gc:beginPath()
    if kind == "rect" or kind == "oval" or kind == "ellipse" or kind == "rounded_rect" then
      local r = rect_in(s.rect, "rect") or fail("shape %d needs 'rect'", i)
      if not fill then
        -- Outline inside the rect bounds, like Aseprite's own rectangle tool.
        local inset = width / 2
        local x0, y0 = r.x + inset, r.y + inset
        local x1, y1 = r.x + r.width - inset, r.y + r.height - inset
        if kind == "rect" then
          gc:moveTo(x0, y0); gc:lineTo(x1, y0); gc:lineTo(x1, y1); gc:lineTo(x0, y1); gc:closePath()
        else
          r = Rectangle(r.x, r.y, r.width, r.height)
          if kind == "rounded_rect" then gc:roundedRect(r, s.radius or 2, s.radiusY or s.radius or 2)
          else gc:oval(r) end
        end
      elseif kind == "rect" then gc:rect(r)
      elseif kind == "rounded_rect" then gc:roundedRect(r, s.radius or 2, s.radiusY or s.radius or 2)
      else gc:oval(r) end
    elseif kind == "line" or kind == "polyline" or kind == "polygon" then
      local pts = s.points or fail("shape %d needs 'points'", i)
      if #pts < 2 then fail("shape %d needs at least 2 points", i) end
      gc:moveTo(P(pts[1]))
      for j = 2, #pts do gc:lineTo(P(pts[j])) end
      if kind == "polygon" then gc:closePath() end
    elseif kind == "bezier" then
      local pts = s.points or fail("shape %d needs 'points'", i)
      if #pts < 4 or (#pts - 1) % 3 ~= 0 then fail("bezier needs 1 + 3n points (start, then control1, control2, end per segment)") end
      gc:moveTo(P(pts[1]))
      for j = 2, #pts, 3 do
        local ax, ay = P(pts[j]); local bx, by = P(pts[j + 1]); local cx, cy = P(pts[j + 2])
        gc:cubicTo(ax, ay, bx, by, cx, cy)
      end
      if s.closed then gc:closePath() end
    elseif kind == "path" then
      for _, op in ipairs(s.ops or {}) do
        local c = op.op or op[1]
        if c == "move" then gc:moveTo(op.x + o, op.y + o)
        elseif c == "line" then gc:lineTo(op.x + o, op.y + o)
        elseif c == "cubic" then gc:cubicTo(op.c1x + o, op.c1y + o, op.c2x + o, op.c2y + o, op.x + o, op.y + o)
        elseif c == "close" then gc:closePath()
        else fail("Unknown path op '%s'", tostring(c)) end
      end
    else
      fail("Unknown shape type '%s'", kind)
    end
    if fill then gc:fill() else gc:stroke() end
  end
  if img:isEmpty() then return { drawn = 0, note = "Shapes produced no pixels inside the canvas" } end
  local b = img:shrinkBounds()
  local part = Image(img, b)
  local cel = MCP.place_image(spr, layer, frame, part, Point(b.x, b.y),
                              { opacity = a.opacity, blendMode = a.blendMode })
  return { drawn = a.opacity == 0 and 0 or #a.shapes, bounds = rect_out(b), cel = cel and MCP.cel_info(cel) }
end)

----------------------------------------------------------------------
-- Linked cels
----------------------------------------------------------------------

handler("link_cels", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local layers = {}
  if a.layers then for i, ref in ipairs(a.layers) do layers[i] = MCP.layer(spr, ref) end
  else layers[1] = MCP.layer(spr, a.layer) end
  for _,layer in ipairs(layers) do writable(layer) end
  local frames = edit_frames(spr, a)
  local action = a.action or "link"
  if action == "link" then
    if #frames < 2 then fail("Linking needs at least 2 frames") end
    if not app.isUIAvailable then
      fail("Linking cels requires a live timeline. Use prepare_editor (kind=launch) for live mode. In batch, duplicate frames on a continuous layer with edit_layers (kind=update, continuous=true) then edit_frames (kind=add).")
    end
    MCP.activate(spr, layers[1], spr.frames[frames[1]])
    -- The range only takes effect while the timeline is open.
    app.command.Timeline{ open = true }
    app.range.layers = layers
    app.range.frames = frames
    app.command.LinkCels()
    app.range:clear()
  elseif action == "unlink" then
    for _, l in ipairs(layers) do
      for _, fn in ipairs(frames) do
        if l:cel(fn) then
          MCP.activate(spr, l, spr.frames[fn])
          app.command.UnlinkCel()
        end
      end
    end
  else
    fail("action must be link or unlink")
  end
  local res = {}
  for _, l in ipairs(layers) do
    for _, fn in ipairs(frames) do
      local c = l:cel(fn)
      if c then res[#res + 1] = MCP.cel_info(c) end
    end
  end
  return json.array(res)
end)

----------------------------------------------------------------------
-- Palette editing (keeps indexed pixels pointing at the same colors)
----------------------------------------------------------------------

-- map[old] = new for 0-based indices; applies to indexed cels and tiles.
local function remap_indices(spr, map)
  if spr.colorMode ~= ColorMode.INDEXED then return 0 end
  local changed = 0
  local function remap_image(img)
    local copy = img:clone()
    local n = 0
    for it in copy:pixels() do
      local v = it()
      local nv = map[v]
      if nv ~= nil and nv ~= v then it(nv); n = n + 1 end
    end
    return copy, n
  end
  app.transaction("MCP remap palette", function()
    for _, owner in ipairs(indexed_images(spr)) do
      local img, n = remap_image(owner.image)
      if n > 0 then owner.image = img; changed = changed + n end
    end
    local tc = map[spr.transparentColor]
    if tc ~= nil and tc ~= spr.transparentColor then spr.transparentColor = tc end
  end)
  return changed
end

local function color_key(c, by)
  if by == "hue" then return c.hsvHue + (c.hsvSaturation == 0 and -1 or 0)
  elseif by == "saturation" then return c.hsvSaturation
  elseif by == "value" or by == "brightness" then return c.hsvValue
  elseif by == "lightness" then return c.hslLightness
  elseif by == "luminance" then return 0.2126 * c.red + 0.7152 * c.green + 0.0722 * c.blue
  elseif by == "red" then return c.red elseif by == "green" then return c.green
  elseif by == "blue" then return c.blue elseif by == "alpha" then return c.alpha end
  fail("Unknown sort key '%s'", tostring(by))
end

local function nearest_index(cols, c, exclude)
  local best, bestD = nil, math.huge
  for i, o in ipairs(cols) do
    if not exclude[i] then
      local d = (o.red - c.red)^2 + (o.green - c.green)^2 + (o.blue - c.blue)^2 + (o.alpha - c.alpha)^2
      if d < bestD then best, bestD = i, d end
    end
  end
  return best
end

handler("palette_edit", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local pal = spr.palettes[1]
  local n = #pal
  -- entries[i] = { color = Color, old = 0-based original index or nil }
  local entries = {}
  for i = 0, n - 1 do entries[i + 1] = { color = pal:getColor(i), old = i } end
  local function range()
    local from = a.from or 0
    local to = a.to or (n - 1)
    if from < 0 or to >= n or from > to then fail("Palette range %d..%d is outside 0..%d", from, to, n - 1) end
    return from, to
  end
  local act = a.action
  local removedMap = {}
  local transparent = spr.colorMode == ColorMode.INDEXED and spr.transparentColor or nil
  local function selected_indices()
    local idx, set = {}, {}
    if a.indices then
      if a.from ~= nil or (act == "remove" and a.to ~= nil) then fail("Choose indices or a range") end
      if #a.indices == 0 then fail("Empty palette index list") end
      for _,i in ipairs(a.indices) do
        if i < 0 or i >= n then fail("Palette index %d out of range",i) end
        if set[i+1] then fail("Duplicate palette index %d",i) end
        idx[#idx+1], set[i+1] = i, true
      end
      table.sort(idx)
    else
      local first,last = range()
      for i=first,last do idx[#idx+1], set[i+1] = i, true end
    end
    return idx,set
  end
  if act == "add" or act == "insert" then
    local at = act == "add" and n or (a.at or n)
    if at < 0 or at > n then fail("'at' must be 0..%d", n) end
    local new = {}
    for i, c in ipairs(a.colors or fail("'colors' is required")) do new[i] = { color = MCP.color(c) } end
    for i = #new, 1, -1 do table.insert(entries, at + 1, new[i]) end
  elseif act == "remove" then
    local _, drop = selected_indices()
    if transparent and drop[transparent+1] then fail("Cannot remove the transparent palette index") end
    local kept = {}
    for i, e in ipairs(entries) do if not drop[i] then kept[#kept + 1] = e end end
    if #kept == 0 then fail("Cannot remove every color") end
    -- Pixels using removed colors move to the nearest remaining color.
    local cols = {}
    for i, e in ipairs(entries) do cols[i] = e.color end
    if a.remapPixels ~= false then
      local exclude = {}
      for i in pairs(drop) do exclude[i] = true end
      if transparent then exclude[transparent+1] = true end
      for i in pairs(drop) do
        local near = nearest_index(cols, entries[i].color, exclude)
        if not near then fail("Keep at least one non-transparent palette entry") end
        removedMap[i - 1] = entries[near].old
      end
    end
    entries = kept
  elseif act == "move" then
    if a.indices and a.at ~= nil then fail("Use to for the destination with indices") end
    if not a.indices and (a.from == nil or a.to == nil or a.at == nil) then
      fail("Move requires indices and to, or a from/to range and at")
    end
    local idx, set = selected_indices()
    local moving = {}
    for _, i in ipairs(idx) do moving[#moving + 1] = entries[i + 1] end
    local rest = {}
    for i, e in ipairs(entries) do if not set[i] then rest[#rest + 1] = e end end
    local at = a.at or a.to or fail("'to' (destination index) is required")
    if at < 0 or at > #rest then fail("Palette destination out of range (0..%d)",#rest) end
    for k = #moving, 1, -1 do table.insert(rest, at + 1, moving[k]) end
    entries = rest
  elseif act == "sort" or act == "reverse" then
    local f, t = range()
    local seg = {}
    for i = f, t do seg[#seg + 1] = entries[i + 1] end
    if act == "sort" then
      local by = a.by or "hue"
      table.sort(seg, function(x, y)
        local kx, ky = color_key(x.color, by), color_key(y.color, by)
        if kx == ky then return x.old < y.old end
        if a.descending then return kx > ky end
        return kx < ky
      end)
    else
      for i = 1, #seg // 2 do seg[i], seg[#seg - i + 1] = seg[#seg - i + 1], seg[i] end
    end
    for i = f, t do entries[i + 1] = seg[i - f + 1] end
  elseif act == "ramp" then
    local c1, c2 = MCP.color(a.fromColor or fail("'fromColor' is required")), MCP.color(a.toColor or fail("'toColor' is required"))
    local steps = a.steps or 8
    if steps < 2 then fail("steps must be at least 2") end
    local at = a.at or n
    if at < 0 or at > n then fail("Ramp start out of range (0..%d)",n) end
    if spr.colorMode == ColorMode.INDEXED and steps > 256 - (a.insert and n or at) then
      fail("Indexed palettes hold at most 256 colors")
    end
    local hsv = a.space == "hsv"
    for k = 0, steps - 1 do
      local t = k / (steps - 1)
      local c
      if hsv then
        local h1, h2 = c1.hsvHue, c2.hsvHue
        if math.abs(h2 - h1) > 180 then if h2 > h1 then h1 = h1 + 360 else h2 = h2 + 360 end end
        c = Color{ h = (h1 + (h2 - h1) * t) % 360, s = c1.hsvSaturation + (c2.hsvSaturation - c1.hsvSaturation) * t,
                   v = c1.hsvValue + (c2.hsvValue - c1.hsvValue) * t, a = math.floor(c1.alpha + (c2.alpha - c1.alpha) * t + 0.5) }
      else
        local function lerp(p, q) return math.floor(p + (q - p) * t + 0.5) end
        c = Color{ r = lerp(c1.red, c2.red), g = lerp(c1.green, c2.green), b = lerp(c1.blue, c2.blue), a = lerp(c1.alpha, c2.alpha) }
      end
      local pos = at + k + 1
      if a.insert then table.insert(entries, pos, { color = c })
      elseif pos <= #entries then entries[pos] = { color = c, old = entries[pos].old }
      else entries[pos] = { color = c } end
    end
  elseif act == "dedupe" then
    local seenColor, kept = {}, {}
    for _, e in ipairs(entries) do
      local key = e.color.rgbaPixel
      if e.old == transparent or seenColor[key] == nil then
        if e.old ~= transparent then seenColor[key] = e.old end
        kept[#kept + 1] = e
      else
        removedMap[e.old] = seenColor[key]
      end
    end
    entries = kept
  else
    fail("Unknown palette_edit action '%s'", tostring(act))
  end
  palette_size(spr,#entries)

  -- Build the new palette and the old->new index map.
  local newPal = Palette(#entries)
  local map = {}
  for i, e in ipairs(entries) do
    newPal:setColor(i - 1, e.color)
    if e.old ~= nil then map[e.old] = i - 1 end
  end
  for old, target in pairs(removedMap) do map[old] = map[target] end
  local remapped = 0
  app.transaction("MCP palette edit", function()
    if a.remapPixels ~= false then remapped = remap_indices(spr, map)
    else check_palette(spr,#entries,n) end
    spr:setPalette(newPal)
  end)
  local colors = {}
  for i = 0, #newPal - 1 do colors[i + 1] = MCP.color_out(newPal:getColor(i)) end
  return { size = #newPal, colors = json.array(colors), remappedPixels = remapped }
end)

----------------------------------------------------------------------
-- View settings (grid, symmetry, tiled mode, onion skin, overlays, playback)
----------------------------------------------------------------------

local SYMMETRY = { none = 0, horizontal = 1, vertical = 2, both = 3, right_diag = 4, left_diag = 8, both_diag = 12, all = 15 }
local TILED = { none = 0, x = 1, y = 2, both = 3 }

handler("view_settings", false, function(a)
  local spr = MCP.sprite(a.sprite)
  local doc = app.preferences.document(spr)
  local function set(sec, key, v)
    if v ~= nil then doc[sec][key] = v end
  end
  if a.grid then
    local g = a.grid
    set("show", "grid", g.show)
    set("grid", "snap", g.snap)
    if g.bounds then
      local r = rect_in(g.bounds)
      doc.grid.bounds = r
      spr.gridBounds = r
    end
    if g.color then doc.grid.color = MCP.color(g.color) end
    set("grid", "opacity", g.opacity)
  end
  if a.pixelGrid then
    set("show", "pixel_grid", a.pixelGrid.show)
    if a.pixelGrid.color then doc.pixel_grid.color = MCP.color(a.pixelGrid.color) end
    set("pixel_grid", "opacity", a.pixelGrid.opacity)
  end
  if a.symmetry then
    local s = a.symmetry
    if s.mode then
      local m = SYMMETRY[s.mode] or fail("symmetry.mode must be one of none, horizontal, vertical, both, right_diag, left_diag, both_diag, all")
      doc.symmetry.mode = m
      pcall(function() app.preferences.symmetry_mode.enabled = (m ~= 0) end)
    end
    set("symmetry", "x_axis", s.x)
    set("symmetry", "y_axis", s.y)
  end
  if a.tiledMode then
    doc.tiled.mode = TILED[a.tiledMode] or fail("tiledMode must be none, x, y or both")
  end
  if a.onionSkin then
    local o = a.onionSkin
    set("onionskin", "active", o.active)
    set("onionskin", "prev_frames", o.prevFrames)
    set("onionskin", "next_frames", o.nextFrames)
    set("onionskin", "opacity_base", o.opacityBase)
    set("onionskin", "opacity_step", o.opacityStep)
    set("onionskin", "loop_tag", o.loopTag)
    set("onionskin", "current_layer", o.currentLayer)
    if o.type then doc.onionskin.type = (o.type == "red_blue_tint") and 1 or 0 end
    if o.position then doc.onionskin.position = (o.position == "infront") and 1 or 0 end
  end
  if a.show then
    local s = a.show
    set("show", "layer_edges", s.layerEdges)
    set("show", "selection_edges", s.selectionEdges)
    set("show", "slices", s.slices)
    set("show", "auto_guides", s.autoGuides)
    set("show", "tile_numbers", s.tileNumbers)
    set("show", "brush_preview", s.brushPreview)
  end
  if a.background then
    local b = a.background
    if b.color1 then doc.bg.color1 = MCP.color(b.color1) end
    if b.color2 then doc.bg.color2 = MCP.color(b.color2) end
    if b.size then doc.bg.size = Size(b.size, b.size) end
  end
  if app.isUIAvailable then
    if a.zoom and app.editor then app.editor.zoom = a.zoom end
    if a.scroll and app.editor then app.editor.scroll = point_in(a.scroll) end
    if a.fitScreen then app.command.FitScreen() end
    if a.playback == "toggle" or a.playback == "play" or a.playback == "stop" then app.command.PlayAnimation() end
    if a.timeline ~= nil then app.command.Timeline{ open = a.timeline == true, close = a.timeline == false } end
    if a.togglePreview then app.command.TogglePreview() end
    pcall(app.refresh)
  elseif a.zoom or a.scroll or a.fitScreen or a.playback or a.timeline ~= nil or a.togglePreview then
    fail("zoom, scroll, fitScreen, playback, timeline and togglePreview need live mode")
  end
  local function name_of(tbl, v) for k, x in pairs(tbl) do if x == v then return k end end return v end
  local res = {
    grid = { show = doc.show.grid, snap = doc.grid.snap, bounds = rect_out(spr.gridBounds), opacity = doc.grid.opacity },
    pixelGrid = { show = doc.show.pixel_grid, opacity = doc.pixel_grid.opacity },
    symmetry = { mode = name_of(SYMMETRY, doc.symmetry.mode), x = doc.symmetry.x_axis, y = doc.symmetry.y_axis },
    tiledMode = name_of(TILED, doc.tiled.mode),
    onionSkin = { active = doc.onionskin.active, prevFrames = doc.onionskin.prev_frames, nextFrames = doc.onionskin.next_frames,
                  opacityBase = doc.onionskin.opacity_base, opacityStep = doc.onionskin.opacity_step },
    show = { layerEdges = doc.show.layer_edges, selectionEdges = doc.show.selection_edges, slices = doc.show.slices,
             autoGuides = doc.show.auto_guides, tileNumbers = doc.show.tile_numbers, brushPreview = doc.show.brush_preview },
  }
  if app.isUIAvailable and app.editor then
    res.zoom = app.editor.zoom
    local okS, s = pcall(function() return app.editor.scroll end)
    if okS and s then res.scroll = { x = s.x, y = s.y } end
  end
  return res
end)

----------------------------------------------------------------------
-- Clipboard
----------------------------------------------------------------------

handler("clipboard", false, function(a)
  local cb = app.clipboard
  local act = a.action or "info"
  if act == "info" then
    local t = cb.text
    return { hasText = cb.hasText, hasImage = cb.hasImage,
             text = t and (#t > 2000 and t:sub(1, 2000) .. "..." or t) or nil }
  elseif act == "get_text" then
    return { text = cb.text }
  elseif act == "set_text" then
    if type(a.text) ~= "string" then fail("'text' is required") end
    cb.text = a.text
    return { ok = true }
  elseif act == "clear" then
    cb.clear()
    return { ok = true }
  elseif act == "get_image" then
    local img = cb.image
    if not img then fail("The clipboard has no image") end
    if not a.out then fail("'out' (a file path) is required") end
    -- Inline previews already use a private Rust-owned output.
    local path = MCP.ctx.stage.out or a.out
    if img.colorMode == ColorMode.INDEXED and app.sprite then
      img:saveAs{ filename = path, palette = app.sprite.palettes[1] }
    else
      img:saveAs(path)
    end
    return { file = a.out, width = img.width, height = img.height, colorMode = color_mode_name(img.colorMode) }
  elseif act == "set_image" then
    local img
    if a.file then
      img = MCP.image_from_spec(a.file)
    else
      local spr = MCP.sprite(a.sprite)
      local frame = MCP.frame(spr, a.frame)
      img = MCP.render(spr, frame.frameNumber, a.layer ~= nil and MCP.layer(spr, a.layer) or nil)
      if a.rect then img = Image(img, rect_in(a.rect)) end
    end
    cb.image = img
    return { width = img.width, height = img.height }
  end
  fail("Unknown clipboard action '%s'", tostring(act))
end)

----------------------------------------------------------------------
-- Sprites: duplicate
----------------------------------------------------------------------

handler("duplicate_sprite", false, function(a)
  local spr = MCP.sprite(a.sprite)
  if MCP.mode == "batch" and not a.file then fail("In batch mode duplicate_sprite needs 'file'") end
  local copy = created_sprite(Sprite(spr))
  if a.file and save_document(copy,a.file,"file") == false then fail("Save failed for " .. a.file) end
  app.sprite = copy
  return MCP.sprite_summary(copy)
end)

----------------------------------------------------------------------
-- User and extension properties on any object
----------------------------------------------------------------------

local function property_target(spr, a)
  local kind = a.target or "sprite"
  if kind == "sprite" then return spr
  elseif kind == "layer" then
    local l = MCP.layer(spr, a.layer)
    if a.action ~= "get" then writable(l) end
    return l
  elseif kind == "cel" then
    local l, f = MCP.layer(spr, a.layer), MCP.frame(spr, a.frame)
    if a.action ~= "get" then writable_frame(l, f) end
    local c = l:cel(f)
    return c or fail("No cel at that layer/frame")
  elseif kind == "tag" then return MCP.tag(spr, a.tag)
  elseif kind == "slice" then return MCP.slice(spr, a.slice)
  elseif kind == "tileset" or kind == "tile" then
    local ts = MCP.tileset(spr, a.tileset)
    if a.action ~= "get" then writable_tileset(spr, ts) end
    if kind == "tileset" then return ts end
    return ts:tile(a.index or fail("'index' is required for tiles")) or fail("No tile %s", tostring(a.index))
  end
  fail("target must be sprite, layer, cel, tag, slice, tileset or tile")
end

local function props_table(p)
  local t, any = {}, false
  for k, v in pairs(p) do t[k] = v; any = true end
  return any and t or json.object({})
end

-- Compare the addressed namespace, including false values and nested maps.
-- In a mixed transaction, inspect again after the preceding steps have run.
function MCP.property_change(spr,a)
  local obj = property_target(spr, a)
  local p = a.pluginKey and obj.properties(a.pluginKey) or obj.properties
  if a.action=="set" or a.action=="replace" then
    local count = 0
    for k,v in pairs(a.values or fail("'values' is required")) do
      if not same_table(p[k],v) then return true,obj,p end
      count = count+1
    end
    return a.action=="replace" and count~=#p,obj,p
  elseif a.action=="delete" then
    for _,k in ipairs(a.keys or fail("'keys' is required")) do
      if p[k]~=nil then return true,obj,p end
    end
  elseif a.action~="get" then
    fail("action must be get, set, delete or replace")
  end
  return false,obj,p
end

metadata_handler("properties", function(a) return a.action ~= "get" end, function(spr,a)
  local changed,obj,p = MCP.property_change(spr,a)
  local key = a.pluginKey
  if changed then
    if MCP.ctx.noChange then fail("Properties changed during inspection") end
    if obj == spr and key and (a.action=="set" or a.action=="replace") then
      for _,track in ipairs({anchorTrack,eventTrack}) do
        if key == track.key then MCP.decode_track(track,a.values[track.field],#spr.frames) end
      end
    end
    if a.action=="set" then
      for k,v in pairs(a.values) do if not same_table(p[k],v) then p[k]=v end end
    elseif a.action=="delete" then
      for _,k in ipairs(a.keys) do if p[k]~=nil then p[k]=nil end end
    elseif key then obj.properties(key,a.values)
    else obj.properties = a.values end
  end
  local png = documents[spr.id] and documents[spr.id].png
  if key and changed and png then
    png.namespaces = png.namespaces or {}
    png.namespaces[key] = true
  end
  return { target = a.target or "sprite", pluginKey = key, properties = props_table(p) }
end)

----------------------------------------------------------------------
-- Event log (live mode): what the user did between calls
----------------------------------------------------------------------

MCP.events = { seq = 0, log = {}, max = 500 }

local function log_event(kind, data)
  local ev = MCP.events
  ev.seq = ev.seq + 1
  data = data or {}
  data.seq = ev.seq
  data.type = kind
  data.time = os.time()
  data.byMcp = MCP.ctx and MCP.ctx.inCall or nil
  ev.log[#ev.log + 1] = data
  if #ev.log > ev.max then table.remove(ev.log, 1) end
end

function MCP.start_events()
  if not app.isUIAvailable then return end
  -- Drop listeners left by a previous runtime load (the bridge reloads it on reconnect).
  rawset(_G, "__aseprite_mcp_documents", documents)
  local old = rawget(_G, "__aseprite_mcp_listeners")
  if old then
    for _, l in ipairs(old) do l.events:off(l.id) end
    -- Closing a sprite destroys its native Events object. Even a protected
    -- call to a stale events:off() crashes the editor during a reconnect.
    for _, spr in ipairs(app.sprites) do
      local id = old.watched and old.watched[spr.id]
      if id then spr.events:off(id) end
    end
  end
  local listeners = { watched = {} }
  rawset(_G, "__aseprite_mcp_listeners", listeners)
  local watched = listeners.watched
  local function watch(spr)
    if not spr or watched[spr.id] then return end
    local id = spr.id
    watched[id] = spr.events:on("change", function(ev)
      MCP.revisions[id] = (MCP.revisions[id] or 0) + 1
      if pending_save and pending_save.id == spr.id then pending_save = nil end
      log_event("sprite_change", { sprite = spr.isValid and spr.filename or nil, fromUndo = ev and ev.fromUndo or nil })
    end)
  end
  for _, s in ipairs(app.sprites) do watch(s) end
  listeners[#listeners + 1] = { events = app.events, id = app.events:on("sitechange", function()
    local s = app.sprite
    watch(s)
    log_event("site_change", { sprite = s and s.filename or nil,
                                layer = app.layer and MCP.layer_path(app.layer) or nil,
                                frame = app.frame and app.frame.frameNumber or nil })
  end) }
  listeners[#listeners + 1] = { events = app.events, id = app.events:on("aftercommand", function(ev)
    log_event("command", { name = ev.name })
  end) }
  listeners[#listeners + 1] = { events = app.events, id = app.events:on("fgcolorchange", function()
    log_event("fg_color", { color = MCP.color_out(app.fgColor) })
  end) }
  listeners[#listeners + 1] = { events = app.events, id = app.events:on("bgcolorchange", function()
    log_event("bg_color", { color = MCP.color_out(app.bgColor) })
  end) }
end

handler("recent_events", false, function(a)
  if not app.isUIAvailable then fail("The event log only exists in live mode") end
  local out = {}
  local since = a.since or 0
  for _, e in ipairs(MCP.events.log) do
    if e.seq > since and (a.includeMcp or not e.byMcp) and (not a.types or (function()
      for _, t in ipairs(a.types) do if t == e.type then return true end end
      return false
    end)()) then
      out[#out + 1] = e
    end
  end
  local limit = a.limit or 100
  if #out > limit then
    local trimmed = {}
    for i = #out - limit + 1, #out do trimmed[#trimmed + 1] = out[i] end
    out = trimmed
  end
  return { lastSeq = MCP.events.seq, events = json.array(out) }
end)

----------------------------------------------------------------------
-- Asking the user (live mode)
----------------------------------------------------------------------

handler("ask_user", false, function(a)
  if not app.isUIAvailable then fail("ask_user needs live mode (the Aseprite window)") end
  local dlg = Dialog{ title = a.title or "Claude" }
  if a.text then
    local i = 0
    for line in (a.text .. "\n"):gmatch("(.-)\r?\n") do
      i = i + 1
      dlg:label{ id = "__text" .. i, text = line }
      dlg:newrow()
    end
  end
  for _, f in ipairs(a.fields or {}) do
    local t = f.type or "entry"
    local id = f.id or fail("Every field needs an 'id'")
    if t == "entry" then dlg:entry{ id = id, label = f.label, text = f.value or "" }
    elseif t == "number" then dlg:number{ id = id, label = f.label, text = tostring(f.value or 0), decimals = f.decimals or 0 }
    elseif t == "slider" then dlg:slider{ id = id, label = f.label, min = f.min or 0, max = f.max or 100, value = f.value or f.min or 0 }
    elseif t == "check" then dlg:check{ id = id, label = f.label, text = f.text, selected = f.value == true }
    elseif t == "combobox" then dlg:combobox{ id = id, label = f.label, option = f.value, options = f.options or {} }
    elseif t == "color" then dlg:color{ id = id, label = f.label, color = MCP.color(f.value or "#000000") }
    elseif t == "label" then dlg:label{ id = id, label = f.label, text = f.value or "" }
    else fail("Unknown field type '%s'", t) end
    dlg:newrow()
  end
  local buttons = a.buttons or { "OK", "Cancel" }
  for i, b in ipairs(buttons) do dlg:button{ id = "__button" .. i, text = b, focus = i == 1 } end
  -- Close the dialog on timeout so it never outlives the caller's wait.
  local timedOut = false
  local timer
  timer = Timer{ interval = a.timeoutSeconds, ontick = function()
    timer:stop()
    timedOut = true
    dlg:close()
  end }
  timer:start()
  dlg:show{ wait = true }
  timer:stop()
  local data = dlg.data
  local pressed
  for i, b in ipairs(buttons) do if data["__button" .. i] then pressed = b end end
  local values = {}
  for _, f in ipairs(a.fields or {}) do
    local v = data[f.id]
    if type(v) == "userdata" then
      local ok, c = pcall(MCP.color_out, v)
      v = ok and c or MCP.describe(v)
    end
    values[f.id] = v
  end
  return { button = pressed, values = values, timedOut = timedOut or nil }
end)

if app.isUIAvailable then MCP.start_events() end

return MCP
