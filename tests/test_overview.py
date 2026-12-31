from datetime import date
from unittest import TestCase

from nextpick import ideas, models


class OverviewTests(TestCase):
    def test_project_context_excludes_setup_adverts_and_duplicates(self):
        intro = "This tool parses financial reports."
        workflow = "The CLI converts PDF files to CSV."
        limit = "The full example requires one node with two CUDA GPUs."
        item = dict(
            kind="repo",
            evidence="\n".join(
                [
                    intro,
                    "Join us on Discord https://example.org",
                    "pip install tool",
                    workflow,
                    "See related projects at https://example.org/index",
                    limit,
                    "The system provides basic reporting.",
                    "The software requires a missing incompl",
                ]
            ),
            why="The system provides basic reporting.",
        )
        self.assertEqual(
            ideas.overview(item, intro),
            ["支持把 PDF 文件转换为 CSV 格式。", "完整示例需要单节点配备 2 块 CUDA GPU。"],
        )
        self.assertEqual(ideas.overview({}, intro), [])

    def test_contest_retains_data_and_evaluation_not_existing_facts(self):
        item = dict(
            kind="contest",
            task="识别表格中的文字。",
            evidence="训练集包含 900 张手写表格。每队最多 3 人。报名截止日为 1 月 3 日。",
            evaluation="Submissions are evaluated using macro F1.",
            submission="提交文件应包含两列。",
            requirements="提交文件应包含两列。",
        )
        self.assertEqual(
            ideas.overview(item, item["task"]),
            ["训练集包含 900 张手写表格。", "评分指标为 macro F1。"],
        )

    def test_zh_summaries_are_grounded_and_optional(self):
        line = "The training set includes 600 images."
        item = dict(kind="contest", intro="训练视觉分类模型。", evidence=line)
        note = dict(quote=line, text="训练数据由 600 张图片组成。")
        for wrong in [
            dict(note, quote="This is not a source sentence."),
            dict(note, text="训练数据由 800 张图片组成。"),
            dict(note, text="你可以先写一篇博客介绍比赛。"),
        ]:
            result = models._editorial(dict(context_notes=[wrong, note]), item, date.today())
            self.assertEqual(result["context_notes"], [note])
            self.assertEqual(ideas.overview(result, item["intro"]), [note["text"]])

    def test_issue_context_uses_readme_and_not_a_repeated_title(self):
        detail = "The parser uses a stream buffer to process large input files."
        task = "The tool supports compressed files."
        item = dict(
            kind="issue",
            evidence=detail,
            issue=dict(title=task, text="The parser currently rejects invalid UTF-8."),
            task=task,
        )
        self.assertEqual(ideas.overview(item, task), [detail, item["issue"]["text"]])
