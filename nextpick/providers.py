"""API services and their public catalog identifiers."""

from urllib.parse import urlsplit

# Name, API root, provider console, models.dev provider ID where applicable.
SERVICES = [
    ("OpenAI", "https://api.openai.com/v1", "https://platform.openai.com/api-keys", "openai"),
    (
        "Google Gemini",
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "https://aistudio.google.com/apikey",
        "google",
    ),
    (
        "DeepSeek",
        "https://api.deepseek.com/v1",
        "https://platform.deepseek.com/api_keys",
        "deepseek",
    ),
    (
        "通义千问 · 阿里云百炼（北京）",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "https://bailian.console.aliyun.com/?tab=model#/api-key",
        "alibaba-cn",
    ),
    (
        "Kimi · 月之暗面",
        "https://api.moonshot.cn/v1",
        "https://platform.moonshot.cn/console/api-keys",
        "moonshotai-cn",
    ),
    (
        "智谱 GLM",
        "https://open.bigmodel.cn/api/paas/v4",
        "https://bigmodel.cn/usercenter/proj-mgmt/apikeys",
        "zhipuai",
    ),
    (
        "豆包 · 火山方舟（北京）",
        "https://ark.cn-beijing.volces.com/api/v3",
        "https://ark.volcengine.com/region:cn-beijing/apikey",
        "volcengine",
    ),
    (
        "腾讯混元",
        "https://api.hunyuan.cloud.tencent.com/v1",
        "https://console.cloud.tencent.com/hunyuan/api-key",
        "",
    ),
    ("百度千帆", "https://qianfan.baidubce.com/v2", "https://console.bce.baidu.com/qianfan/", ""),
    (
        "MiniMax（国内）",
        "https://api.minimaxi.com/v1",
        "https://platform.minimaxi.com/user-center/basic-information/interface-key",
        "minimax-cn",
    ),
    ("Grok · xAI", "https://api.x.ai/v1", "https://console.x.ai/", "xai"),
    ("Mistral", "https://api.mistral.ai/v1", "https://console.mistral.ai/api-keys", "mistral"),
    ("Groq", "https://api.groq.com/openai/v1", "https://console.groq.com/keys", "groq"),
    (
        "硅基流动",
        "https://api.siliconflow.cn/v1",
        "https://cloud.siliconflow.cn/account/ak",
        "siliconflow-cn",
    ),
]


def allowed(name, base=""):
    host = (urlsplit(base).hostname or "").lower().rstrip(".")
    return not (
        host in ("anthropic.com", "openrouter.ai")
        or host.endswith(".openrouter.ai")
        or host.endswith(".anthropic.com")
        or any(word in name.casefold() for word in ("claude", "anthropic"))
    )
