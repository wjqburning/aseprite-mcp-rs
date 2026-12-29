-- Batch-mode entry point:
--   aseprite -b --script-param runtime=<runtime.lua> --script-param request=<req.json>
--            --script-param response=<resp.json> --script runner.lua
local p = app.params
local MCP = dofile(p.runtime)
MCP.mode = "batch"

local f = assert(io.open(p.request, "rb"))
local req = f:read("a")
f:close()

local resp = MCP.dispatch(req)

-- Publish the completion signal only after the entire reply has been closed.
local partial = p.response .. ".part"
local o = assert(io.open(partial, "wb"))
assert(o:write(resp))
assert(o:close())
assert(os.rename(partial, p.response))
