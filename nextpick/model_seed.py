"""Excerpt from https://github.com/anomalyco/models.dev, filtered to text chat models.

MIT License

Copyright (c) 2025 models.dev

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

SNAPSHOT = {
    "alibaba-cn": {
        "qwen4-35b-a3b": "2026-12-04",
        "qwen4-max": "2026-11-16",
        "qwen3.8-omni-flash": "2026-09-17",
        "qwen3.8-max-0902": "2026-09-02",
        "qwen3.8-flash": "2026-08-26",
        "qwen3.8-27b": "2026-08-14",
        "qwen3.8-2.4t-a95b": "2026-08-12",
        "qwen3.8-max": "2026-08-03",
        "qwen3.7-flash": "2026-07-15",
        "qwen3.7-plus": "2026-06-02",
        "qwen3.7-max": "2026-05-21",
        "qwen3.6-flash": "2026-04-27",
        "qwen3.6-27b": "2026-04-22",
        "qwen3.6-35b-a3b": "2026-04-17",
    },
    "deepseek": {"deepseek-flash": "2026-12-14", "deepseek-v4-pro": "2026-08-13"},
    "google": {
        "gemini-helium": "2026-12-18",
        "gemini-4-neon": "2026-11-18",
        "gemini-4-hydrogen": "2026-11-12",
        "gemini-4-carbon": "2026-11-10",
        "gemini-flash-latest": "2026-09-02",
        "gemini-3.8-flash": "2026-09-02",
        "gemini-robotics-er-2-preview": "2026-07-30",
        "gemini-flash-lite-latest": "2026-07-21",
        "gemini-3.6-flash": "2026-07-21",
        "gemini-3.5-flash-lite": "2026-07-21",
        "gemini-3.1-flash-lite": "2026-05-07",
        "gemma-4-31b-it": "2026-04-02",
        "gemma-4-26b-a4b-it": "2026-04-02",
        "gemini-3.1-pro-preview-customtools": "2026-02-19",
    },
    "groq": {
        "qwen/qwen3.8-27b": "2026-08-14",
        "openai/gpt-oss-20b": "2025-08-05",
        "openai/gpt-oss-120b": "2025-08-05",
        "meta-llama/llama-prompt-guard-2-22m": "2025-04-29",
        "meta-llama/llama-prompt-guard-2-86m": "2025-04-29",
        "allam-2-7b": "2025-01-23",
    },
    "minimax-cn": {
        "MiniMax-M4-Highspeed": "2026-12-14",
        "MiniMax-M4": "2026-12-03",
        "MiniMax-M3.1-Flash": "2026-10-19",
        "MiniMax-M3": "2026-06-01",
    },
    "mistral": {
        "mistral-5-nano": "2026-12-17",
        "mistral-5-flash": "2026-12-17",
        "zai-glm-5-4": "2026-11-23",
        "deepseek-v4-1-flash-1017": "2026-10-17",
        "mistral-large-latest": "2026-10-05",
        "mistral-large-4": "2026-10-05",
        "zai-glm-5-3-flash": "2026-08-26",
        "zai-glm-5-3": "2026-08-14",
        "mistral-small-latest": "2026-03-16",
        "mistral-small-2603": "2026-03-16",
        "ministral-14b-latest": "2025-12-02",
        "ministral-3b-latest": "2025-12-02",
        "ministral-3b-2512": "2025-12-02",
        "ministral-8b-latest": "2025-12-02",
    },
    "moonshotai-cn": {
        "kimi-k3.2-flash": "2026-12-22",
        "kimi-k3.1-pro": "2026-10-23",
        "kimi-k3.1-pro-highspeed": "2026-10-23",
        "kimi-k3": "2026-07-16",
    },
    "openai": {
        "gpt-6.3-astra": "2026-12-11",
        "gpt-6.2-astra": "2026-11-17",
        "gpt-6.2-sol": "2026-11-17",
        "gpt-6.1-terra": "2026-10-26",
        "gpt-6.1-sol": "2026-09-29",
        "gpt-6-luna": "2026-09-22",
        "gpt-6-sol": "2026-09-22",
        "gpt-6-astra": "2026-09-04",
        "gpt-5.6-terra": "2026-07-09",
        "gpt-5.6-luna": "2026-07-09",
        "gpt-5.6": "2026-07-09",
        "gpt-5.6-sol": "2026-07-09",
        "chat-latest": "2026-05-05",
        "gpt-5.5": "2026-04-23",
    },
    "siliconflow-cn": {
        "deepseek-ai/DeepSeek-V4.1-Flash": "2026-09-10",
        "zai-org/GLM-5.3-Flash": "2026-08-26",
        "zai-org/GLM-5.3": "2026-08-14",
        "Qwen/Qwen3.8-27B": "2026-08-14",
        "meituan-longcat/LongCat-2.0": "2026-06-30",
        "zai-org/GLM-5.2": "2026-06-16",
        "moonshotai/Kimi-K2.7-Code": "2026-06-12",
        "deepseek-ai/DeepSeek-V4-Pro": "2026-04-24",
        "deepseek-ai/DeepSeek-V4-Flash": "2026-04-24",
        "Qwen/Qwen3.6-27B": "2026-04-22",
        "Pro/moonshotai/Kimi-K2.6": "2026-04-20",
        "Qwen/Qwen3.6-35B-A3B": "2026-04-17",
        "Qwen/Qwen3.5-4B": "2026-03-02",
        "Qwen/Qwen3.5-9B": "2026-02-23",
    },
    "volcengine": {
        "doubao-seed-2-2-turbo-261215": "2026-12-16",
        "doubao-seed-2-1-lite-260915": "2026-09-15",
        "doubao-seed-evolving": "2026-06-23",
        "doubao-seed-character-260628": "2026-06-23",
        "doubao-seed-2-1-turbo-260628": "2026-06-23",
        "doubao-seed-2-1-pro-260915": "2026-06-23",
        "doubao-seed-2-1-pro-260628": "2026-06-23",
        "doubao-seed-2-0-mini-260428": "2026-02-14",
        "doubao-seed-2-0-lite-260428": "2026-02-14",
    },
    "xai": {
        "grok-4.7": "2026-09-21",
        "grok-4.6": "2026-08-12",
        "grok-4.5": "2026-07-08",
        "grok-4.3": "2026-04-17",
        "grok-4.20-0309-non-reasoning": "2026-03-09",
        "grok-4.20-0309-reasoning": "2026-03-09",
    },
    "zhipuai": {
        "glm-5.4": "2026-11-23",
        "glm-5.3-flashx": "2026-09-18",
        "glm-5.3-flash": "2026-08-26",
        "glm-5.3": "2026-08-14",
        "glm-5.2": "2026-06-16",
        "glm-5.1": "2026-04-07",
        "glm-5v-turbo": "2026-04-02",
        "glm-5-turbo": "2026-03-15",
        "glm-5": "2026-02-12",
        "glm-4.7-flashx": "2026-01-19",
        "glm-4.7-flash": "2026-01-19",
        "glm-4.7": "2025-12-22",
        "glm-4.6v": "2025-12-08",
        "glm-4.6v-flashx": "2025-12-08",
    },
}
