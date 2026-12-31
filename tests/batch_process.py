"""Exercise the real MCP transport and process supervisor with deterministic child failures."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from acceptance import ROOT, SERVER, TIMEOUTS, RPC_MARGIN, read_rpc_line, session


def exited(pid):
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        return False
    # os.kill(pid, 0) would terminate a running child on Windows.
    import ctypes
    from ctypes import wintypes
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.OpenProcess.restype = wintypes.HANDLE
    handle = api.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        if ctypes.get_last_error() == 87:  # No process with this ID.
            return True
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return api.WaitForSingleObject(wintypes.HANDLE(handle), 0) == 0
    finally:
        api.CloseHandle(wintypes.HANDLE(handle))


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
    @classmethod
    def setUpClass(cls):
        subprocess.run(["cargo", "build", "--locked", "--release", "--example", "test-editor"],
                       cwd=ROOT, check=True)
        cls.exe = SERVER.parent / "examples" / ("test-editor" + SERVER.suffix)

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="MCP 测试 ")
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        self.grace = TIMEOUTS["exit_ms"] / 1000

    def server(self, limit=8000):
        return session(SERVER, self.folder, False, {
            "ASEPRITE_PATH": str(self.exe),
            "ASEPRITE_MCP_BATCH_TIMEOUT_MS": str(limit),
            "SLOW_WRITE_MS": str(TIMEOUTS["exit_ms"] + 300),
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
            self.assertTrue(exited(int(children[-1])), "process still running after RPC returned")

    def test_session_frame_faults_reap_without_replay(self):
        with self.server(900) as c:
            for mode, error in [("session_timeout", "timed out"), ("session_wrong_id", "ID mismatch"),
                                ("session_broken", "expected value"), ("session_eof", "session closed")]:
                with self.subTest(mode=mode), self.assertRaisesRegex(RuntimeError, error):
                    self.call(c, mode, "open_sprite", backend="session", file="input.aseprite")
        self.assertEqual((self.folder / "session-log").read_text().splitlines(),
                         ["ping", "open_sprite"] * 4)

    def test_repeated_replacement_during_save_as_confirmation(self):
        (self.folder / "scenario").write_text("session_conflict")
        (self.folder / "resume").touch()
        canvas = (ROOT / "docs/assets/moonrun.aseprite").read_bytes()
        (self.folder / "canvas.aseprite").write_bytes(canvas)
        original = self.folder / "input.aseprite"
        original.write_bytes(b"original")
        with self.server() as c:
            h = c.call("open_sprite", backend="session", file=str(original))["handle"]
            target = dict(backend="session", sprite=h)
            paths = [original]
            for i in range(20):
                path = self.folder / f"target-{i}.aseprite"
                paths.append(path)
                (self.folder / "external").write_bytes(b"external")
                with self.assertRaisesRegex(RuntimeError, "during save confirmation"):
                    c.call("save_sprite", **target, file=str(path))
                status = c.call("get_status")["session"]
                self.assertTrue(status["saveConflict"])
                self.assertEqual(Path(status["file"]),path)
                self.assertCountEqual(list(map(Path,status["conflictFiles"])),paths)
                info = c.call("inspect_sprite", **target, operation={"kind":"info"})
                self.assertTrue(info["saveConflict"] and info["modified"])
                with self.assertRaisesRegex(RuntimeError, "Save conflict"):
                    c.call("close_sprite", **target)
                for protected in [original,paths[1],path]:
                    with self.assertRaisesRegex(RuntimeError, "open sprite"):
                        c.call("export_assets", **target, operation=dict(kind="image",file=str(protected)))
            fresh = self.folder / "safe.aseprite"
            c.call("save_sprite", **target, file=str(fresh))
            self.assertFalse(c.call("get_status")["session"]["saveConflict"])
            self.assertEqual(fresh.read_bytes(), canvas)
            self.assertEqual(original.read_bytes(), b"original")
            for path in paths[1:]:
                self.assertEqual(path.read_bytes(), b"external")

    def test_cancel_during_session_save(self):
        self.cancel_save({})

    def test_tracked_save_is_queryable_and_never_replayed_during_cancel(self):
        self.cancel_save(dict(requestId="save-1"))

    def cancel_save(self, tracking):
        (self.folder / "scenario").write_text("session_cancel")
        with self.server() as c:
            h = c.call("open_sprite", backend="session", file="input.aseprite")["handle"]
            def send(request_id, tool, **args):
                req = dict(jsonrpc="2.0", id=request_id, method="tools/call",
                           params=dict(name=tool, arguments=dict(backend="session", sprite=h, **args)))
                c.p.stdin.write(json.dumps(req).encode() + b"\n")
            send(501, "save_sprite", file="saved.png", **tracking)
            deadline = time.monotonic() + 5
            while not (self.folder / "dispatched").exists():
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.01)
            if tracking:
                # The fake editor is waiting to publish. Neither query nor retry
                # should wait for the editor lock or dispatch another save.
                self.assertEqual(c.call("get_status", **tracking)["state"], "running")
                with self.assertRaisesRegex(RuntimeError, "already registered.*running"):
                    c.call("save_sprite", backend="session", sprite=h, file="saved.png", **tracking)
            c.rpc("notifications/cancelled", {"requestId":501, "reason":"test"}, notice=True)
            send(502, "inspect_sprite", operation={"kind":"info"})
            (self.folder / "resume").touch()
            while True:
                reply = json.loads(read_rpc_line(c.p.stdout, c.pending, deadline))
                if reply.get("id") == 502:
                    self.assertIn("result", reply)
                    self.assertFalse(reply["result"].get("isError"), reply)
                    break
            if tracking:
                self.assertEqual(c.call("get_status", **tracking)["state"], "completed")
                c.call("save_sprite", backend="session", sprite=h, file="saved.png", **tracking)
            self.assertEqual((self.folder / "saved.png").read_bytes(), b"replacement")
            self.assertEqual((self.folder / "session-log").read_text().splitlines(),
                             ["ping","open_sprite","save_sprite","finish_save","get_sprite_info"])

    def test_cancel_queued_saves_before_dispatch(self):
        # The first save holds the editor until the test releases it. No
        # timing assumption about when a second save would reach the worker.
        (self.folder / "scenario").write_text("session_cancel")
        with self.server(limit=30000) as c:
            handle = c.call("open_sprite", backend="session", file="input.aseprite")["handle"]
            def send(i, tool, **args):
                msg = dict(jsonrpc="2.0", id=i, method="tools/call", params=dict(name=tool, arguments=args))
                c.p.stdin.write(json.dumps(msg).encode()+b"\n")

            target = dict(backend="session", sprite=handle)
            deadline = time.monotonic()+20
            send(500, "save_sprite", **target, file="first.png")
            while not (self.folder/"dispatched").exists():
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.01)

            queued = {i:dict(target, file=f"queued-{i}.png", requestId=f"q-{i}") for i in range(501, 533)}
            try:
                send(533, "save_sprite", **target, file="untracked.png")
                for i, args in queued.items():
                    send(i, "save_sprite", **args)
                    while c.call("get_status", requestId=args["requestId"])["state"] != "queued":
                        self.assertLess(time.monotonic(), deadline)
                with self.assertRaisesRegex(RuntimeError, "already registered.*queued"):
                    c.call("save_sprite", **queued[501])
                for i in [533, *queued]:
                    c.rpc("notifications/cancelled", {"requestId": i, "reason":"still queued"}, notice=True)
                # Cancelled calls need not reply. Check the ledger while the
                # first save still owns the worker, then verify actual dispatch.
                for args in queued.values():
                    while True:
                        receipt = c.call("get_status", requestId=args["requestId"])
                        if receipt["state"] != "queued":
                            break
                        self.assertLess(time.monotonic(), deadline)
                    self.assertEqual(receipt["state"], "cancelled")
                    self.assertFalse(receipt["replayable"])
            finally:
                (self.folder/"resume").touch()
            first = json.loads(read_rpc_line(c.p.stdout, c.pending, deadline))
            self.assertEqual(first["id"], 500)
            self.assertFalse(first["result"].get("isError"))
            with self.assertRaisesRegex(RuntimeError, "already registered.*cancelled"):
                c.call("save_sprite", **queued[501])
            c.call("save_sprite", **target, requestId="new", file="last.png")
            self.assertEqual(sorted(p.name for p in self.folder.glob("*.png")), ["first.png", "last.png"])
            self.assertEqual((self.folder/"session-log").read_text().splitlines(),
                             ["ping","open_sprite"]+["save_sprite","finish_save"]*2)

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
        args = dict(backend="batch", overwrite=True, operation=dict(kind="blank", width=2, height=2, file=str(target)))
        with self.server() as c:
            start = time.monotonic()
            with self.assertRaisesRegex(RuntimeError, "exit after script completion"):
                self.call(c, "hang", "create_sprite", requestId="lost", **args)
            elapsed = time.monotonic() - start
            self.assertGreaterEqual(elapsed, self.grace)
            self.assertLess(elapsed, self.grace + 3)
            self.assertEqual(c.call("get_status", requestId="lost")["state"], "unknown")
            with self.assertRaisesRegex(RuntimeError, "exit after script completion"):
                c.call("create_sprite", requestId="lost", **args)
            self.assertEqual(len((self.folder / "children").read_text().splitlines()), 1)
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
