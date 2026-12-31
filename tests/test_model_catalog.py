from unittest import TestCase
from nextpick import model_catalog as catalog


class ModelTests(TestCase):
    def test_chat_only(self):
        def row(day):
            return {
                "release_date": day,
                "type": "chat",
                "modalities": {"output": ["text"]},
                "api": {"chat-completions": {}},
            }

        data = {
            "openai": {
                "models": {
                    "old": row("2024-01-02"),
                    "recent": row("2025-01-01"),
                    "claude": row("2025-03-04"),
                    "future": row("2999-01-01"),
                    "other": dict(row("2025-01-02"), type="image"),
                }
            }
        }
        self.assertEqual(list(catalog.extract(data)["openai"]), ["recent", "old"])

    def test_created_sort(self):
        ids = ["a", "z"]
        self.assertEqual(
            catalog.rank(
                [{"id": "z", "created": 1750000000}, {"id": "a", "created": 1700000000}],
                "https://example.org/v1",
                ids,
            ),
            ["z", "a"],
        )
