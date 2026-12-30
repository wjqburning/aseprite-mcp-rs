# Skills over MCP for pixel art

Aseprite MCP RS bundles six workflow guides. An agent can read the relevant guide before choosing tools. Skills grant no new permissions and do not increase the 42-tool catalog.

## Choose a workflow

| Skill | Example request |
| --- | --- |
| `aseprite-workspace` | Snapshot the active canvas before an edit. |
| `aseprite-drawing` | Draw a pixel on a named layer and read it back. |
| `aseprite-animation` | Mirror a walk cycle into a new tag. |
| `aseprite-inspection` | Check a planted foot for drift. |
| `aseprite-palette` | Remap two colors across a frame range. |
| `aseprite-export` | Export a tagged animation to Paper2D. |

## Discover a skill over MCP

Check support for the [Skills over MCP extension](https://skills.extensions.modelcontextprotocol.io/) in the client. The server advertises `io.modelcontextprotocol/skills`. Call `skills/list` with `{}`. Send these parameters first to `skills/get` for the file manifest, then to `resources/read` for the Markdown.

```json
{"uri":"skill://aseprite-inspection/SKILL.md"}
```

The manifest includes a byte count and SHA-256 digest. The same six files appear in `resources/list`. A client may list tools without loading skills automatically.

## Use local discovery instead

For a client with local skills, copy or symlink the six [skill folders](https://github.com/wjqburning/aseprite-mcp-rs/tree/main/skills) from the matching release into its discovery directory. Keep the MCP server configured. Choose one source per client to avoid duplicates. In Codex try this with the [sample animation](../animation/).

> Use $aseprite-inspection to check the loop in moonrun.aseprite. Report the frame pair with the problem and leave the file unchanged.
