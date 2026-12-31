import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest import TestCase
from unittest.mock import patch
from nextpick import models


class ModelTests(TestCase):
    def test_local_http(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                seen.append(
                    (
                        self.path,
                        self.headers["Authorization"],
                        json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                    )
                )
                self.send_response(200)
                self.end_headers()
                self.wfile.write(
                    json.dumps({"choices": [{"message": {"content": '{"ok":true}'}}]}).encode()
                )

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.handle_request, daemon=True)
            thread.start()
            with patch.dict("os.environ", NEXTPICK_API_KEY="fixture"):
                cfg = dict(
                    mode="api",
                    model="demo",
                    base=f"http://127.0.0.1:{server.server_port}/v1",
                    env=True,
                )
                self.assertTrue(models.ask(cfg, "ping", {})["ok"])
            thread.join(2)
        self.assertEqual(seen[0][:2], ("/v1/chat/completions", "Bearer fixture"))
        self.assertEqual(seen[0][2]["model"], "demo")

    def test_reject(self):
        for url in ["http://example.org", "https://x:y@host/v1", "https://test/v1?token=abc"]:
            with self.assertRaises(ValueError):
                models.endpoint(url)

    def test_validate(self):
        card = dict(
            title="Test",
            url="https://example.org",
            family="repo",
            date="2026-12-28",
            score=1,
            niche=False,
        )
        facts = dict(
            why="符合数据格式转换方向。",
            intro="这个工具能将结构化表格转换为列式数据。",
        )
        response = {
            "picks": [
                {"id": 42},
                dict(
                    id=0,
                    **facts,
                    plan="对比",
                    blog="自选题",
                    work="演示",
                    url="https://invalid.org",
                ),
            ]
        }
        with patch.object(models, "ask", return_value=response):
            self.assertEqual(models.select([card], {}, {}), [dict(card, **facts)])

    def test_feedback(self):
        state = {}
        with patch.object(
            models,
            "ask",
            return_value={
                "weights": {"agent": -2, "finance": 2, "unknown": 99},
                "skip": [1],
                "prefer": "轻量金融工具",
            },
        ):
            models.feedback("金融方向", state, [dict(title="T", url="U")], {})
        self.assertEqual(
            state, dict(weights={"agent": -2, "finance": 2}, hidden=["U"], notes=["轻量金融工具"])
        )

    def test_profile(self):
        with patch.object(models, "ask", return_value={"interests": ["finance"], "peers": ["abc"]}):
            self.assertEqual(models.profile("finance", {}), {"interests": ["finance"], "avoid": []})
