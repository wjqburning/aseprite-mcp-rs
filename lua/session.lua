-- One request at a time. The Rust owner sends a fresh sequence number
-- and only accepts tagged replies. No GUI event loop or polling is needed.
local m = dofile(app.params.runtime)
assert(not app.isUIAvailable)
m.mode = "session"
-- Leave room for the sequence prefix, line terminators and framing.
m.maxReply = assert(tonumber(app.params.maxFrame)) - 64
for line in io.lines() do
  local seq, body = line:match("^(%d+) (.+)$")
  assert(seq, "Invalid session frame")
  local response = m.dispatch(body)
  assert(io.stdout:write("\n@ase-mcp ", seq, " ", response, "\n"))
  assert(io.stdout:flush())
end
