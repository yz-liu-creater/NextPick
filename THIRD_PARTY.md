# 第三方组件

NextPick 自己编写的代码采用 [MIT 许可证](LICENSE)。随程序分发的字体、运行时、库和工具各自保留原作者的许可。

| 组件 | 在项目里的用途 | 随附说明 |
| --- | --- | --- |
| Newsreader | 英文标题 | [字体许可](nextpick/fonts/newsreader-LICENSE.txt) |
| DM Sans | 英文正文与数字 | [字体许可](nextpick/fonts/dm-sans-LICENSE.txt) |
| Noto Serif SC | 中文 | [字体许可](nextpick/fonts/noto-serif-sc-LICENSE.txt) |
| CPython 3.12.10 | Windows 包的 Python 运行时 | `runtime/LICENSE.txt` |
| Microsoft Edge WebView2 SDK 1.0.2903.40 | Windows 窗口和网页控件 | `WebView2-LICENSE.txt`、`WebView2-NOTICE.txt` |
| Python 依赖 | 网络请求、网页解析、平台连接、凭据管理等 | Windows 包内各自的 `runtime/Lib/*.dist-info` 等目录，部分组件另附许可文件 |

源码版依赖见 `pyproject.toml`，Windows x64 构建使用 `windows-requirements.txt` 中指定的版本和文件校验值。WebView2 Runtime 和 Edge 浏览器 使用电脑上已有的安装。

程序会链接到外部开源项目和比赛。使用那些项目、数据或参赛成果时，请以原仓库许可证与赛事规则为准。

## 模型调用与目录

- [models.dev](https://github.com/anomalyco/models.dev) 提供模型名称与发布日期。内置节选和 MIT 许可全文在 nextpick/model_seed.py。更新公开目录只向 models.dev 请求公开数据，不发送模型密钥、账号或偏好。

- API 请求通过 [OpenAI Python SDK](https://github.com/openai/openai-python) 发送。桌面版随附 SDK、依赖及各包的许可文件，版本和哈希见 windows-requirements.txt。
