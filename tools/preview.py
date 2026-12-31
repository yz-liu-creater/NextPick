"""Render the README example using the shipping UI and fonts, entirely offline."""

import argparse
from datetime import date
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "nextpick"
PUBLIC = "https://github.com/NVIDIA/NOCA"


def fixture():
    # Freeze the public facts, but run the shipping local editor and card renderer.
    sys.path.insert(0, str(ROOT))
    try:
        from nextpick.ideas import design
        from nextpick.inbox import card
        from nextpick import signals
    finally:
        sys.path.pop(0)
    day = date(2026, 12, 29)
    issue = dict(
        number=227,
        repo="NVIDIA/NOCA",
        date=str(day),
        url=PUBLIC + "/issues/227",
        title="Feature request: clipboard PASTE action is rejected by the desktop backends on e95d9cd",
        text="",
        task_type="feature",
    )
    item = dict(
        kind="repo",
        title="NVIDIA/NOCA",
        date=str(day),
        url=PUBLIC,
        source="GitHub 周榜",
        text="Computer-use agent with desktop, browser, and terminal workflows.",
        issue=issue,
        reference=PUBLIC + "#readme",
    )
    example = card(design(item, day), 0)
    prefs = {}
    signals.initialize(prefs, {"engineering": 1, "nlp": 1, "research": -1, "repo": 1, "sft": 1})
    feedback = {}
    signals.select(feedback, {"audio": 1}, prefs)
    return dict(
        tastes=signals.chart(prefs, feedback),
        uid="example",
        cards=[
            example,
            dict(example, title="开源任务｜Issue"),
            dict(example, title="在线竞赛｜Demo"),
        ],
        brief="NextPick / 2026-12-29",
        preferences={"关注": "语音（优先）、开源项目"},
        library=[],
        adjustment="音频　普通 → 优先",
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="更新 README 中的推荐页和偏好图示例")
    args = parser.parse_args()
    errors = []
    checks = []
    kaggle_results = iter(
        [
            dict(ok=False, status="连接超时", needs_login=False, samples=[]),
            dict(ok=False, status="需授权", needs_login=True, samples=[]),
            dict(
                ok=True,
                status="读取 8 条",
                needs_login=False,
                samples=[dict(name="Example", url="https://www.kaggle.com/competitions/example")],
            ),
        ]
    )

    def route(request):
        u = urlsplit(request.request.url)
        name = Path(u.path).name
        if u.hostname == "127.0.0.1" and u.path == "/state":
            return request.fulfill(
                json=dict(
                    fixture(),
                    sites=[["GitHub", "https://github.com"], ["Kaggle", "https://www.kaggle.com"]],
                    mode="local",
                )
            )
        if u.hostname == "127.0.0.1" and u.path == "/connections":
            payload = request.request.post_data_json
            checks.append(payload["action"])
            if payload.get("name") == "Kaggle" or payload["action"] == "kaggle-login":
                return request.fulfill(json=next(kaggle_results))
            if payload["action"] == "source":
                return request.fulfill(json=dict(ok=True, status="读取 2 条", samples=[]))
            if payload["action"] == "github-save":
                return request.fulfill(json=dict(ok=True, message="已连接 GitHub。"))
            return request.fulfill(json=dict(ok=True, settings=dict(mode="local"), logged=False))
        if u.hostname == "127.0.0.1" and u.path == "/":
            return request.fulfill(path=APP / "page.html", content_type="text/html; charset=utf-8")
        if (
            u.hostname == "127.0.0.1"
            and u.path == "/fonts/" + name
            and name.endswith((".woff2", ".css"))
        ):
            return request.fulfill(path=APP / "fonts" / name)
        errors.append(u.path)
        request.abort()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True, channel="msedge" if sys.platform == "win32" else None
        )
        try:
            page = browser.new_page(
                viewport={"width": 1072, "height": 780}, device_scale_factor=1.5
            )
            page.route("**/*", route)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("window.NEXTPICK_DEMO=" + json.dumps(fixture()))
            page.goto("http://127.0.0.1/")
            page.locator("article h1").wait_for(timeout=6000)
            page.evaluate("document.fonts.ready")
            assert page.locator("article h1").inner_text() == "NVIDIA/NOCA"
            assert (
                page.get_by_text("Issue #227", exact=True).get_attribute("href")
                == PUBLIC + "/issues/227"
            )
            assert "227" in page.locator(".assignment").inner_text()
            assert page.locator(".work, .idea").count() == 0
            assert page.locator(".pages a[aria-current]").inner_text() == "1"
            page.get_by_role("button", name="收藏", exact=True).click()
            page.locator(".links button[aria-pressed=true]").wait_for(timeout=3000)
            page.locator("header .brand").focus()
            page.keyboard.press("ArrowRight")
            page.wait_for_function(
                "document.querySelector('h1').textContent==='Issue'", timeout=3000
            )
            page.locator("#saved").click()
            page.get_by_text("NVIDIA/NOCA", exact=True).wait_for(timeout=3000)
            page.locator("#home").click()
            page.locator("article").wait_for(timeout=3000)
            for width in (390, 768, 1080):
                page.set_viewport_size({"width": width, "height": 780})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
            # Exercise the actual settings route against an in-memory backend. No real accounts.
            page = browser.new_page(viewport={"width": 960, "height": 760}, device_scale_factor=1.5)
            page.set_default_timeout(5000)
            page.route("**/*", route)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto("http://127.0.0.1/")
            page.get_by_role("button", name="重新推荐").wait_for()
            if args.write:
                page.evaluate("document.fonts.ready")
                page.screenshot(path=ROOT / "docs/preview.png", full_page=True)
            page.goto("http://127.0.0.1/#/settings/sources")
            page.locator("details summary").first.wait_for()
            assert page.locator("details[open]").count() == 0 and checks == []
            page.locator("details summary").first.click()
            page.get_by_text("读取 2 条", exact=True).wait_for()
            assert checks == ["source"]
            page.get_by_text("连接 GitHub 令牌（可选）", exact=True).click()
            page.locator("input[type=password]").fill("fake-local-example")
            page.get_by_text("验证并保存", exact=True).click()
            page.get_by_text("已连接 GitHub。", exact=True).wait_for()
            assert checks == ["source", "github-save"]
            assert not page.locator("input[type=password]").count()
            section = page.locator("details").filter(
                has=page.locator("summary").filter(has_text="Kaggle")
            )
            section.locator("summary").click()
            section.get_by_text("连接超时", exact=True).wait_for()
            login = section.get_by_role("button", name="登录 Kaggle")
            assert not login.is_visible()
            section.get_by_role("button", name="重新检查").click()
            login.click()
            section.get_by_text("读取 8 条", exact=True).wait_for()
            assert section.get_by_text("Example", exact=True).is_visible()
            assert not login.is_visible()
            assert checks[-3:] == ["source", "source", "kaggle-login"]
            page.goto("http://127.0.0.1/#/settings/preferences")
            page.get_by_text("最近调整", exact=True).wait_for()
            page.locator(".taste-deltas span").filter(has_text="0 → +2").wait_for()
            if args.write:
                page.evaluate("document.fonts.ready")
                page.set_viewport_size({"width": 960, "height": 1200})
                bounds = page.locator("main .taste").bounding_box()
                assert bounds["y"] + bounds["height"] + 16 <= 1200
                page.screenshot(
                    path=ROOT / "docs/preferences.png",
                    clip=dict(x=0, y=bounds["y"] - 8, width=960, height=bounds["height"] + 24),
                )
            assert not errors, errors
            print(
                "Preview, paging, favorites, responsive layout, preferences and sources verified."
            )
        finally:
            browser.close()


if __name__ == "__main__":
    main()
