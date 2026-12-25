"""Exercise the installed analysis client with synthetic model replies, offline."""
import base64
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

WORK = Path(__file__).resolve().parents[1] / "赛博打工崽/workbench"
sys.path[:0] = [str(WORK), str(WORK.parents[1] / "templates/medical-tablet")]
import cover_reference as cover

PICTURE = WORK / "public/studio.png"
SAMPLE = "人物居中，主标题位于下方，留出完整脸部。"


def fixture(mode):
    def emit(**packet):
        print(json.dumps(packet), flush=True)
    for line in sys.stdin:
        msg = json.loads(line)
        method, params = msg["method"], msg["params"]
        if method == "initialized":
            continue
        if method == "initialize":
            emit(id=msg["id"], result={})
        elif method == "thread/start":
            assert params["sandbox"] == "read-only" and params["approvalPolicy"] == "never"
            assert params["ephemeral"] and params["isolatedDynamicTools"]
            assert not params["dynamicTools"] and not params["environments"]
            emit(id=msg["id"], result=dict(
                thread={"id": "sample"}, sandbox={"type": "readOnly", "networkAccess": False},
                approvalPolicy="never", isolatedDynamicTools=mode != "unsupported",
                model="test-model"))
        elif method == "turn/start":
            assert mode != "unsupported"
            prompt, image = params["input"]
            assert cover.instruction() in prompt["text"] and image["type"] == "image"
            assert base64.b64decode(image["url"].split(",")[1]) == PICTURE.read_bytes()
            if mode == "request":
                emit(id=103, method="item/commandExecution/requestApproval", params={})
                continue
            emit(id=msg["id"], result={"turn": {"id": "fake"}})
            data = {"threadId": "sample", "turnId": "fake"}
            message = {"type": "agentMessage", "text": json.dumps({"rules": SAMPLE, "error": ""})}
            emit(method="item/completed", params=dict(data, item=message))
            emit(method="turn/completed", params=dict(data, turn={
                "id": "fake", "status": "failed" if mode == "failed" else "completed"}))
        else:
            raise AssertionError(method)


class TestAnalysis(unittest.TestCase):
    def analyze(self, mode):
        popen = subprocess.Popen

        def local(_args, **kwargs):
            return popen([sys.executable, "-B", str(Path(__file__).resolve()), "--offline", mode],
                         **kwargs)
        with patch.object(subprocess, "Popen", side_effect=local) as run:
            try:
                return cover.analyze(PICTURE)
            finally:
                run.assert_called_once()

    def test_returns_rules(self):
        self.assertEqual(self.analyze("ok"), SAMPLE)

    def test_fail_closed(self):
        for mode, expected in (("request", "拒绝"), ("unsupported", "未发送图片"), ("failed", "未能完成")):
            with self.subTest(mode=mode), self.assertRaisesRegex(RuntimeError, expected):
                self.analyze(mode)
        with patch.object(cover, "TIMEOUT", 0), self.assertRaisesRegex(RuntimeError, "超时"):
            self.analyze("timeout")

    def test_validate(self):
        for value in ("", "not JSON", '{"rules":"封面"}',
                      json.dumps({"rules": "字" * 12001, "error": ""}),
                      json.dumps({"rules": "", "error": "看不清"})):
            with self.assertRaises(RuntimeError):
                cover._rules(value)
        with tempfile.TemporaryDirectory() as folder, patch.object(subprocess, "Popen") as run:
            bad = Path(folder) / "broken.png"
            bad.write_bytes(b"not an image")
            with self.assertRaises(ValueError):
                cover.analyze(bad)
            run.assert_not_called()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--offline"]:
        fixture(sys.argv[2])
    else:
        unittest.main(verbosity=2)
