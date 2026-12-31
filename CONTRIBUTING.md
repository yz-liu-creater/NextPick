# 开发与构建

[回到首页](README.md)　·　[使用说明](docs/guide.md)　·　[数据与安全](SECURITY.md)

我最想收到的反馈是「这一条为什么会被选中」。如果比赛已经不能报名、Issue 有人接了，或者同一个项目反复出现，带上公开链接和看到它的日期就很有帮助。

## 本地运行

源码要求 Python 3.10 或更高版本。Windows 桌面包使用 64 位 Python 3.12 构建。

```powershell
py -3.12 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -e ".[dev,login]"
.\.venv\Scripts\nextpick-chat.exe --open
```

界面通过本机服务打开，默认端口 8741。端口被占用时可以指定 `--port 8750`。调试时用 `--profile` 指向单独目录的测试配置，避免更改日常使用的推荐历史。主账号可以使用本机已有的 Kaggle 授权。

只想看推荐结果，也可以走命令行。

```powershell
.\.venv\Scripts\nextpick.exe --check-sources
.\.venv\Scripts\nextpick.exe --profile example.json --preview
```

- `--check-sources` 只检查公开来源，读不到某个站点时先看这一项。
- `--init` 交互创建自己的偏好文件。`--preview` 只预览，仍会缓存公开列表和详情。去掉它会把当期 Markdown 和历史写入配置文件旁的 `daily/`。命令行报告和桌面推荐的历史分别记录。
- `--refresh` 请求更新列表。`--model` 允许调用命令行配置的模型，可能消耗额度。命令行默认走本地规则。
- `--csv` 可以补充自己查过的比赛。列名用 `title,url,deadline,entry,solo,eligibility,task,rules,evidence,tags`。`deadline` 是提交截止，`entry` 是报名截止，都用 `YYYY-MM-DD`。`solo` 只在规则明确支持个人时填 `true`。`eligibility` 写明限制，`task` 写任务，`rules` 填官方 HTTPS 链接，`evidence` 放相应的规则依据。程序信任手动录入的信息，日期、资格和出处请先自行核实。

## 接入一个来源

1. 先看 [catalog.py](nextpick/catalog.py) 中的 `PROVIDERS`。一条候选至少需要 `kind`、`title`、`url`、`date` 和能讲清用途的 `text`。公开接口只返回真实的公开项目。页面改版、限流、登录失效和「今天确实没有内容」要分开处理。
2. 公共 GET 请求经过 [transport.py](nextpick/transport.py)。缓存由 [snapshots.py](nextpick/snapshots.py) 按账号隔离，别把登录信息、用户画像或原始响应塞进候选。遇到登录或验证页面，交回数据源设置处理。
3. 比赛到 [rules.py](nextpick/rules.py) 和 [evidence.py](nextpick/evidence.py) 提取规则和日期。GitHub 任务到 [issues.py](nextpick/issues.py) 核对。只显示目录的来源可以保留在设置里，信息不够时跳过推荐。
4. [core.py](nextpick/core.py) 负责匹配、去重和排序。[recommend.py](nextpick/recommend.py) 决定哪几条进入简报。[ideas.py](nextpick/ideas.py) 从原文提取项目细节，估算任务规模。新增一个领域时，最好同时写一个容易认错的反例。
5. 在 [tests](tests/) 里用经过简化的虚构数据补上回归测试。给出一条本来应该推荐的、一条应该跳过的，再测一次网络失败。不要提交登录态、私人邮件或真实账号目录。

## 检查改动

```powershell
& $python -m unittest discover -s tests
.\.venv\Scripts\ruff.exe check nextpick tests tools windows desktop.py build_windows.py
& $python tools/preview.py
```

单元测试使用本机临时目录和模拟数据。预览测试使用 Playwright 和本地字体，Windows 上调用 Edge，其他平台先用 `python -m playwright install chromium` 安装 Chromium。加 `--write` 会更新 README 的截图。预览里的 Issue 只是一个固定样例。

## 构建

```powershell
& $python -m build
& $python build_windows.py
```

第一个命令生成 Python 源码包和 wheel。第二个命令需要 Windows x64、Python 3.12 x64、.NET Framework 的 64 位 C# 编译器和网络。脚本校验嵌入式 Python、WebView2 SDK 和 Python 依赖，在临时目录编译启动器并检查导入，最后输出 `dist/NextPick-Windows-x64.zip` 和同名 `.sha256` 文件。程序运行时还需要系统安装的 WebView2 Runtime。

已准备好对应版本的 `embed.zip`、`webview.zip` 和 `wheels/` 时，可用 `python build_windows.py --offline <缓存目录>` 离线构建。发布前在干净的目录解压并检查一次，确认首次打开进入注册页，包里没有自己的配置。
