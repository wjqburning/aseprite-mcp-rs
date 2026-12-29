"""Exercise the real MCP transport and process supervisor with deterministic child failures."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from acceptance import SERVER, TIMEOUTS, RPC_MARGIN, read_rpc_line, session

# No AppKit timing dependency. Simulate the runner's atomic reply publication,
# including the case where an apparently valid response precedes a failed exit.
EDITOR = r'''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import subprocess
import sys
import time

mode = Path("scenario").read_text()
with Path("children").open("a") as f:
    print(os.getpid(), file=f)
assert sys.argv[1] == "-b"
if "--script" not in sys.argv:
    if mode == "profile":
        assert os.environ["ASEPRITE_USER_FOLDER"] == os.environ["ASEPRITE_USER_DIR"]
        print(os.environ["ASEPRITE_USER_FOLDER"])
        sys.exit(0)
    if mode == "cli_hang":
        time.sleep(15)
    if mode == "cli_slow":
        time.sleep(1)
    if mode == "cli_long":
        time.sleep(3.4)
    print("cli")
    sys.exit(0)
params = dict(v.split("=", 1) for v in sys.argv if "=" in v)
args = json.loads(Path(params["request"]).read_text())["args"]
reply = Path(params["response"])
part = Path(str(reply) + ".part")
if "_stage" in args:
    Path(args["_stage"]["file"]).write_bytes(b"replacement")
part.write_text('{"ok":true,"result":42}')
if mode == "missing":
    sys.exit(0)
if mode == "partial":
    time.sleep(15)
if mode == "overflow":
    sys.stdout.buffer.write(b"x" * ((4 << 20) + 1))
    sys.stdout.flush()
    time.sleep(15)
if mode == "slow_write":
    time.sleep(float(os.environ["SLOW_WRITE"]))
if mode == "bad_json":
    part.write_text("{")
if mode == "lua_error":
    part.write_text('{"ok":false,"error":"script failed"}')
if mode == "flood":
    for stream in (sys.stderr, sys.stdout):
        stream.write("x" * 262144)
        stream.flush()
part.rename(reply)
if mode == "hang":
    os.close(1)
    os.close(2)
    time.sleep(15)
if mode == "failed":
    print("exit failure", file=sys.stderr)
    sys.exit(7)
if mode == "pipe":
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3)"])
'''


class ClientDeadline(unittest.TestCase):
    def test_partial_line_and_buffered_messages(self):
        reader, writer = os.pipe()
        with os.fdopen(reader, "rb", buffering=0) as stream, os.fdopen(writer, "wb", buffering=0) as sender:
            pending = bytearray()
            sender.write(b'{"id":')
            with self.assertRaises(TimeoutError):
                read_rpc_line(stream, pending, time.monotonic() + 0.1)
            sender.write(b'1}\n{"id":2}\n')
            deadline = time.monotonic() + 1
            self.assertEqual(read_rpc_line(stream, pending, deadline), b'{"id":1}')
            self.assertEqual(read_rpc_line(stream, pending, deadline), b'{"id":2}')
            self.assertFalse(pending)


class BatchProcess(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        self.exe = self.folder / "editor"
        self.exe.write_text(EDITOR)
        self.exe.chmod(0o700)
        self.grace = TIMEOUTS["exit_ms"] / 1000

    def server(self, limit=8000):
        return session(SERVER, self.folder, False, {
            "ASEPRITE_PATH": str(self.exe),
            "ASEPRITE_MCP_BATCH_TIMEOUT_MS": str(limit),
            "SLOW_WRITE": str(self.grace + 0.3),
        })

    def call(self, c, mode, tool="run_lua", **args):
        (self.folder / "scenario").write_text(mode)
        log = self.folder / "children"
        before = log.read_text().splitlines() if log.exists() else []
        if tool == "run_lua":
            args = dict(code="return 42", backend="batch", mutates=False)
        try:
            return c.call(tool, **args)
        finally:
            children = log.read_text().splitlines()
            self.assertEqual(len(children), len(before) + 1, "unexpected retry")
            with self.assertRaises(ProcessLookupError):
                os.kill(int(children[-1]), 0)  # Exited and reaped before the RPC returned.

    def test_batch_profiles_are_private_and_removed(self):
        with patch.dict(os.environ, ASEPRITE_USER_DIR="/unused", ASEPRITE_USER_FOLDER="/unused"):
            with self.server() as first, self.server() as second:
                profiles = [Path(self.call(c, "profile", "run_cli", args=[])["stdout"].strip())
                            for c in (first, second)]
                self.assertNotEqual(*profiles)
                for profile in profiles:
                    self.assertEqual(profile.parent, self.folder)
                    self.assertTrue(profile.is_dir())
            for profile in profiles:
                self.assertFalse(profile.exists())

    def test_exit_timeout_preserves_target_and_releases_lock(self):
        target = self.folder / "existing.png"
        target.write_bytes(b"original")
        args = dict(backend="batch", operation=dict(kind="blank", width=2, height=2, file=str(target)))
        with self.server() as c:
            start = time.monotonic()
            with self.assertRaisesRegex(RuntimeError, "exit after script completion"):
                self.call(c, "hang", "create_sprite", **args)
            elapsed = time.monotonic() - start
            self.assertGreaterEqual(elapsed, self.grace)
            self.assertLess(elapsed, self.grace + 3)
            self.assertEqual(target.read_bytes(), b"original")
            with self.assertRaisesRegex(RuntimeError, "exit failure"):
                self.call(c, "failed", "create_sprite", **args)
            self.assertEqual(target.read_bytes(), b"original")
            self.call(c, "normal", "create_sprite", **args)
            self.assertEqual(target.read_bytes(), b"replacement")

    def test_partial_reply_and_total_deadline(self):
        with self.server(650) as c:
            for mode, phase in [("partial", "waiting for script completion"), ("hang", "exit after script completion")]:
                start = time.monotonic()
                with self.assertRaisesRegex(RuntimeError, phase):
                    self.call(c, mode)
                self.assertLess(time.monotonic() - start, self.grace)
            self.assertEqual(self.call(c, "normal"), 42)

    def test_completion_requires_publication_and_clean_exit(self):
        with self.server() as c:
            for mode, error in [("missing", "missing response"), ("bad_json", "invalid Aseprite reply"),
                                ("lua_error", "script failed"), ("pipe", "draining output after process exit"),
                                ("overflow", "output exceeded 4 MiB")]:
                with self.subTest(mode=mode), self.assertRaisesRegex(RuntimeError, error):
                    self.call(c, mode)
            self.assertEqual(self.call(c, "slow_write"), 42)
            self.assertEqual(self.call(c, "flood"), 42)

    def test_simple_cli_timeout_and_recovery(self):
        with self.server() as c:
            for args in ([], ["--version"], ["--help"]):
                with self.subTest(args=args):
                    params = {"name": "run_cli", "arguments": {"args": args}}
                    self.assertEqual(c.rpc_timeout(params), 3 + RPC_MARGIN)
                    start = time.monotonic()
                    with self.assertRaisesRegex(RuntimeError, "timed out running CLI"):
                        self.call(c, "cli_hang", "run_cli", args=args)
                    elapsed = time.monotonic() - start
                    self.assertGreaterEqual(elapsed, 2.95)
                    self.assertLess(elapsed, 5)
                    self.assertEqual(self.call(c, "normal", "run_cli", args=args)["stdout"], "cli")

    def test_simple_cli_exact_match_and_override(self):
        with self.server() as c:
            for args in (["--version", "file.aseprite"], ["--help", "--version"],
                         ["--helpful"], ["--script", "work.lua"], ["--scale", "4"]):
                params = {"name": "run_cli", "arguments": {"args": args}}
                self.assertEqual(c.rpc_timeout(params), 8 + RPC_MARGIN)
            for fields in (dict(args=["--help", "--version"]), dict(args=["--version"], timeoutSeconds=6)):
                with self.subTest(fields=fields):
                    self.assertEqual(self.call(c, "cli_long", "run_cli", **fields)["stdout"], "cli")

    def test_cli_and_client_budgets(self):
        with self.server(650) as c:
            self.assertEqual(c.rpc_timeout({"name": "get_status"}), 0.65 + RPC_MARGIN)
            cli = {"name": "run_cli", "arguments": {"args": []}}
            self.assertEqual(c.rpc_timeout(cli), 0.65 + RPC_MARGIN)
            with self.assertRaisesRegex(RuntimeError, "running CLI"):
                self.call(c, "cli_slow", "run_cli", args=[])
            cli["arguments"]["timeoutSeconds"] = 175
            self.assertEqual(c.rpc_timeout(cli), 175 + RPC_MARGIN)
            with self.assertRaisesRegex(RuntimeError, "running CLI"):
                self.call(c, "cli_hang", "run_cli", args=[], timeoutSeconds=1)
            self.assertEqual(self.call(c, "cli_slow", "run_cli", args=[], timeoutSeconds=3)["stdout"], "cli")


if __name__ == "__main__":
    unittest.main()
