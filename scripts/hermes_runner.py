"""仅在 Compose 内网提供单请求、限时的 Hermes 只读问答。"""
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from sanitizer import safe_text

from hermes_live import READ_TOOLS, ask

SLOT = threading.BoundedSemaphore(1)
TIMEOUT = 100


def isolated(question):
    with tempfile.TemporaryDirectory(prefix="ask-") as home:
        config = {"mcp_servers": {"city_ops": {
            "url": os.environ["MCP_SERVER_URL"], "tools": {
                "include": list(READ_TOOLS), "prompts": False, "resources": True,
            },
        }}}
        Path(home, "config.yaml").write_text(json.dumps(config), encoding="utf8")
        outcome = subprocess.run(
            [sys.executable, __file__, "--worker"], input=question, encoding="utf8",
            env={**os.environ, "HERMES_HOME": home}, capture_output=True, check=True,
            timeout=TIMEOUT,
        )
        return json.loads(outcome.stdout.strip().splitlines()[-1])


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            return self.reply(200, {"ready": bool(os.getenv("OPENAI_API_KEY")),
                                    "model": os.getenv("LLM_MODEL", "gpt-4.1-mini")})
        self.reply(404, {})

    def do_POST(self):
        if self.path != "/ask" or self.headers.get_content_type() != "application/json":
            return self.reply(400, {})
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 8192:
                raise ValueError
            question = safe_text(json.loads(self.rfile.read(size))["question"], 800)
        except (TypeError, ValueError, KeyError):
            return self.reply(400, {"error": "Invalid question"})
        if not os.getenv("OPENAI_API_KEY"):
            return self.reply(503, {"error": "Model unavailable"})
        if not SLOT.acquire(blocking=False):
            return self.reply(429, {"error": "Hermes is busy"})
        try:
            self.reply(200, isolated(question))
        except subprocess.TimeoutExpired:
            self.reply(504, {"error": "Hermes timed out"})
        except (subprocess.CalledProcessError, ValueError, IndexError):
            self.reply(502, {"error": "Hermes could not answer"})
        finally:
            SLOT.release()


if __name__ == "__main__":
    if "--worker" in sys.argv:
        with contextlib.redirect_stdout(sys.stderr):
            answer = ask(safe_text(sys.stdin.read(8192), 800))
        print(json.dumps(answer))
    else:
        ThreadingHTTPServer(("0.0.0.0", 8001), Handler).serve_forever()
