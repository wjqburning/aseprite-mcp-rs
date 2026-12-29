# Security policy

Please report issues affecting the latest release or `main`. Include the server version, OS, affected backend, impact and a minimal reproduction using disposable files.

Use **Security → Report a vulnerability** on GitHub when available. If that option is unavailable, open a public issue titled **Private security contact requested** with no technical details and ask the maintainer for a private channel. Keep exploit details, private artwork, access tokens, bridge files and full client configurations out of public threads.

## Local trust boundary

Run the server as an unprivileged user and connect only trusted MCP clients. It can run scripts and editor commands, modify files and access the system clipboard. The working directory is not a sandbox. Use `ASEPRITE_MCP_PORT=0` when live editing is unnecessary. See the [editing guide](docs/guide.md) for bridge permissions and file safeguards.
