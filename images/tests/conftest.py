"""Load the image scripts as modules. They are installed without a .py suffix, so import by path."""

import hashlib
import importlib.machinery
import importlib.util
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

COMMON = Path(__file__).resolve().parents[1] / "common"


def load_script(name: str, module_name: str):
    loader = importlib.machinery.SourceFileLoader(module_name, str(COMMON / name))
    spec = importlib.util.spec_from_loader(module_name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    loader.exec_module(module)
    return module


class Collector(BaseHTTPRequestHandler):
    """Stands in for the platform API: records every request."""

    received: ClassVar[list] = []
    reply: ClassVar[dict] = {}

    def _reply(self):
        body = json.dumps(self.reply.get(self.path, {"ok": True})).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        headers = {k.lower(): v for k, v in self.headers.items()}
        self.received.append((self.path, headers, self.rfile.read(length)))
        self._reply()

    def do_GET(self):
        self.received.append((self.path, {k.lower(): v for k, v in self.headers.items()}, b""))
        self._reply()

    def log_message(self, *args):
        pass


@pytest.fixture
def api_server():
    Collector.received = []
    Collector.reply = {}
    server = HTTPServer(("127.0.0.1", 0), Collector)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", Collector
    server.shutdown()


@pytest.fixture(scope="session")
def serving():
    os.environ.update(
        {
            "MB_MODEL_NAME": "churn",
            "MB_MODEL_VERSION": "3",
            "MB_API_KEY_SHA256": hashlib.sha256(b"secret-key").hexdigest(),
        }
    )
    return load_script("mb_serving.py", "mb_serving")
