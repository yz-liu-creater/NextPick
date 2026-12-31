import unittest

from nextpick.web import source_label


class SourceLabels(unittest.TestCase):
    def test_raw_counts(self):
        for status, n in [
            ("已读取 20 条 · 进入初筛 19 条", 20),
            ("已读取 11 条 · GitHub API", 11),
            ("已读取 0 条", 0),
            ("暂无新条目", 0),
        ]:
            self.assertEqual(source_label(dict(status=status, count=0)), f"读取 {n} 条")
        row = dict(name="AIcrowd", status="4 长期练习 · 4 预告", count=0)
        self.assertEqual(source_label(row), "读取 8 条")

    def test_errors(self):
        for status in ["读取超时", "需授权", "读取失败 · 缓存 12-31 08:00"]:
            self.assertEqual(source_label(dict(status=status, failed=True)), status)
