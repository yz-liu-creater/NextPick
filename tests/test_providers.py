"""Provider routing, local callback and account isolation. No external requests."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import requests
from nextpick import providers as p, connections as c, models


class Providers(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        token = models.scope.set(self.root / "trial")
        self.addCleanup(models.scope.reset, token)

    def test_presets(self):
        self.assertEqual(len({x[1] for x in p.SERVICES}), 14)
        import httpx2
        from nextpick import model_gateway, model_catalog

        for name, base, console, source in p.SERVICES:
            self.assertTrue(console.startswith("https://"))
            model = next(iter(model_catalog.cache.get(source, {})), "trial")
            calls = []

            def reply(request):
                calls.append(request)
                return httpx2.Response(
                    200,
                    json={"choices": [{"message": {"content": '<think>note</think>{"ok":true}'}}]},
                )

            from functools import partial

            with patch.object(
                model_gateway,
                "complete",
                partial(model_gateway.complete, transport=httpx2.MockTransport(reply)),
            ):
                result = c.action(
                    dict(action="test", mode="api", base=base, model=model, key="fixture")
                )
            self.assertTrue(result["ok"], name)
            self.assertEqual(len(calls), 1)
            request = calls[0]
            self.assertEqual(str(request.url), base + "/chat/completions")
            self.assertEqual(request.headers["authorization"], "Bearer fixture")
            self.assertEqual(json.loads(request.content)["model"], model)
        self.assertFalse(models.config_path().exists())

    def test_no_redirect_or_retry(self):
        import httpx2
        from nextpick import model_gateway

        calls = []

        def redirect(request):
            calls.append(request)
            return httpx2.Response(307, headers={"location": "https://example.org/leak"})

        with self.assertRaises(requests.HTTPError):
            model_gateway.complete(
                "https://example.org/v1",
                "fixture",
                "trial",
                "system",
                "prompt",
                transport=httpx2.MockTransport(redirect),
            )
        self.assertEqual(len(calls), 1)

    def test_rejected(self):
        with patch("requests.get") as get, patch("nextpick.model_gateway.complete") as send:
            get.return_value.status_code = 200
            get.return_value.json.return_value = {
                "data": [
                    {"id": x} for x in ["anthropic/claude", "claude-3", "embed-embedding", "chat"]
                ]
            }
            body = dict(mode="api", base="https://example.org/v1", key="fixture")
            self.assertEqual(c.action(dict(body, action="api-models"))["models"], ["chat"])
            for base, name in [
                ("https://example.org/v1", "Claude-3"),
                ("https://api.anthropic.com/v1", "other"),
            ]:
                self.assertFalse(c.action(dict(body, base=base, action="save", model=name))["ok"])
            send.assert_not_called()

    def test_google(self):
        with patch("requests.get") as get:
            get.return_value.status_code = 200
            get.return_value.json.return_value = {
                "models": [
                    {
                        "name": "models/gemini-demo",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {"name": "models/gemini-embed", "supportedGenerationMethods": ["embedContent"]},
                ]
            }
            out = c.action(dict(action="api-models", base=p.SERVICES[1][1], key="fixture"))
            self.assertEqual(out["models"], ["gemini-demo"])
            self.assertEqual(get.call_args.kwargs["headers"], {"x-goog-api-key": "fixture"})
            self.assertNotIn("fixture", str(get.call_args.args))
            get.return_value.status_code = 429
            self.assertIn(
                "额度",
                c.action(dict(action="api-models", base="https://example.org/v1", key="fixture"))[
                    "message"
                ],
            )
