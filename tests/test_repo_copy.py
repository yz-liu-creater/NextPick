from unittest import TestCase
from nextpick import repo_copy, ideas, inbox, mail


class RepoPresentation(TestCase):
    def setUp(self):
        self.url = "https://github.com/demo/tool"
        self.raw = "Start small. https://discord.com/invite/example Python ai-agents code2video token-efficiency"
        self.item = dict(
            kind="repo",
            title="demo/tool",
            url=self.url,
            date="2026-01-01",
            source="GitHub 搜索",
            intro=self.raw,
            text=self.raw,
            evidence="The tool helps developers create detailed scenes from simple text prompts.",
            task="#104　Fix incompatible flags",
            issue=dict(
                number=104,
                date="2026-01-01",
                url=self.url + "/issues/104",
                title="Fix incompatible flags",
                text="A test",
            ),
        )

    def test_old_card_and_mail(self):
        c = inbox.card(self.item, 0)
        self.assertEqual(c["intro"], self.item["evidence"])
        self.assertIn("主要语言：Python", c["facts"])
        self.assertEqual(c["task"], "Issue #104 · Fix incompatible flags")
        self.assertEqual(self.item["text"], self.raw)
        for value in mail.render([self.item]):
            self.assertNotIn("discord.com", value)
            self.assertNotIn("token-efficiency", value)
            self.assertIn("/issues/104", value)

    def test_saved_legacy_with_or_without_current(self):
        x = dict(
            links=[["GitHub", self.url]],
            facts=["未指派 · 更新于 2026-12-27"],
            intro=self.raw,
            task=self.item["task"],
        )
        for items in ([], [self.item]):
            c = repo_copy.saved([x], items)[0]
            self.assertEqual(c["facts"][0], "更新于 2026-12-27")
            self.assertEqual(c["intro"], self.item["evidence"] if items else "Start small.")
            self.assertEqual(repo_copy.saved([c], items)[0], c)
        self.assertEqual(x["intro"], self.raw)

    def test_new_metadata(self):
        x = dict(
            self.item,
            description="A Python tool for making scenes with scripts and stop motion.",
            language="Python",
            topics=["ai", "video"],
        )
        self.assertEqual(ideas.source_intro(x), x["description"])
        x["intro"] = "根据脚本生成动画。"
        self.assertEqual(inbox.card(x, 0)["intro"], x["intro"])
        x.update(description="", intro="", evidence="")
        self.assertEqual(inbox.card(x, 0)["intro"], "")

    def test_preserve_prose_and_non_repository(self):
        sentence = "Build Python libraries for data processing"
        self.assertEqual(repo_copy.legacy(sentence), (sentence, ""))
        c = dict(
            links=[["比赛主页", "https://www.kaggle.com/competitions/example"]], intro=self.raw
        )
        self.assertEqual(repo_copy.display(c), c)
