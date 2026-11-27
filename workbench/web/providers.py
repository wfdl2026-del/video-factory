"""Recognise a pasted key, read a service's model list, and check that a configured service answers.

Paste handling: the text may be a bare key, an address and a key, environment lines or a whole curl command. The
service is named by an address or name in the text, or by a key format only one service issues. Plain "sk-" keys are
used by several services; the person picks which one, and only that service's address is ever sent the key (trying
each service in turn would hand the key to companies it was not issued by).
"""

import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from . import catalog, environment

TIMEOUT = 15
KEY = re.compile(
    r"AIza[0-9A-Za-z_-]{35}|sk-ant-[\w-]{20,}|sk-or-[\w-]{20,}|sk-(?:proj|svcacct|admin)-[\w-]{20,}|sk-[A-Za-z0-9][\w-]{19,}"
    r"|eyJ[\w-]+\.[\w-]+\.[\w-]+|[0-9a-f]{32}\.[A-Za-z0-9]{16}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
URL = re.compile(r"https?://[^\s\"'<>`]+")
MODEL = re.compile(r"[\"']?model[\"']?\s*[:=]\s*[\"']?([\w./:-]+)", re.I)
VISION = re.compile(r"vl|vision|4o|gpt-4\.1|gpt-5|o[34]|gemini|claude|glm-4(\.\d+)?v|seed|pixtral|llava|qvq|omni|kimi-k2|internvl", re.I)
NOT_CHAT = re.compile(r"embed|rerank|bge|dall|image|flux|stable|sdxl|tts|speech|audio|whisper|moderation|realtime|transcribe", re.I)
ASR = re.compile(r"whisper|transcribe|asr|paraformer|sensevoice", re.I)
# Models known to take a whole video in an OpenAI-compatible request (video_url), by name.
VIDEO = re.compile(r"gemini|qwen[\w.-]*(vl|omni)|qvq|glm-4(\.\d+)?v|doubao-seed|seed-1|minicpm-v|internvl|kimi-vl|video", re.I)


def parse(text):
    """Key, address and model named in a pasted text (any of them may be empty)."""
    text = (text or "").strip()
    keys = KEY.findall(text)
    key = max(keys, key=len) if keys else ""
    if not key:
        # A key in a format we do not know: the longest key-like token once addresses and words are taken out.
        rest = URL.sub(" ", text)
        tokens = [token.strip("\"'`,;") for token in re.split(r"[\s=:]+", rest)]
        tokens = [token for token in tokens if len(token) >= 16 and re.fullmatch(r"[\w.\-]+", token)
                  and re.search(r"\d", token) and not re.fullmatch(r"[A-Z_]+", token)]
        key = max(tokens, key=len) if tokens else ""
    url = ""
    for match in URL.findall(text):
        url = re.sub(r"/(chat/completions|completions|models|messages|responses)/?$", "", match.rstrip("/.,;)"))
        break
    model = (MODEL.search(text) or [None, ""])[1]
    return key, url, model


def detect(text):
    """Which presets fit the paste, best first, and why. Never contacts any service.

    The reply names the key only by its hint; the page keeps the pasted text and sends it back with the next request."""
    key, url, model = parse(text)
    rest = text.replace(key, "") if key else text
    named = [item for item in catalog.PRESETS if item["hint"] and (re.search(item["hint"], url, re.I) or re.search(item["hint"], rest, re.I))]
    if named:
        return {"key": key, "base": url or named[0]["base"], "model": model, "presets": [named[0]["id"]],
                "by": "接口地址" if url else "粘贴内容里的名称", "choose": False}
    if key:
        exact = [item["id"] for item in catalog.PRESETS if item.get("key") and re.fullmatch(item["key"], key)]
        if exact:
            return {"key": key, "base": url, "model": model, "presets": exact, "by": "Key 格式", "choose": False}
        if not url:
            for form, likely, others in catalog.LIKELY_KEYS:
                if re.fullmatch(form, key):
                    names = "、".join(catalog.PRESET_BY_ID[item]["name"] for item in others)
                    return {"key": key, "base": "", "model": model, "presets": [likely], "others": list(others),
                            "by": f"Key 格式（{names}的 Key 也是这种格式，读不到模型时再换）" if others else "Key 格式",
                            "choose": False}
    if url:     # an address nobody's preset knows: the person told us where the service is
        return {"key": key, "base": url, "model": model, "presets": ["custom"], "by": "接口地址", "choose": False}
    if key.startswith("sk-"):
        return {"key": key, "base": url, "model": model, "presets": list(catalog.SHARED_KEY_PRESETS),
                "by": "这种 sk- 开头的 Key 好几家都在用，请选是哪家", "choose": True}
    return {"key": key, "base": "", "model": model, "presets": [], "by": "", "choose": False}


def redact(text, key):
    """Error text from a service with the key (and any long run of it) cut out."""
    text = str(text)
    if key:
        text = text.replace(key, "（已隐藏的 Key）")
        if len(key) > 12:
            text = re.sub(re.escape(key[:8]) + r"[\w.*-]*", "（已隐藏的 Key）", text)
    return text


def request(url, headers=None, data=None, timeout=TIMEOUT, secret=""):
    body = json.dumps(data).encode() if data is not None else None
    request_ = Request(url, data=body, headers={"User-Agent": "VideoWorkbench", **(headers or {}),
                                                **({"Content-Type": "application/json"} if body else {})})
    try:
        with urlopen(request_, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8") or "{}")
    except HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:300]
        if error.code in (401, 403):
            raise ValueError("服务拒绝了这个 Key（没有权限或已失效）。") from None
        if error.code == 404:
            raise ValueError("这个接口地址找不到模型列表，请检查地址是否以 /v1 之类结尾。") from None
        raise ValueError(redact(f"服务返回错误 {error.code}：{detail}", secret)) from None
    except URLError as error:
        raise ValueError(redact(f"连不上这个地址：{error.reason}", secret)) from None
    except (TimeoutError, OSError) as error:
        raise ValueError(redact(f"连接超时或失败：{error}", secret)) from None
    except ValueError:
        raise ValueError("服务返回的内容不是 JSON，接口地址可能不对。") from None


def list_models(kind, base, key):
    """Model ids the service offers to this key. Raises ValueError with a sentence for the console."""
    return [model for model, _ in read_models(kind, base, key)]


def read_models(kind, base, key):
    """[(model id, what the service says about it)] — OpenRouter, for one, lists each model's input types."""
    if kind == "openai":
        if not re.fullmatch(r"https?://[^\s]+", base or ""):
            raise ValueError("请先填写以 http:// 或 https:// 开头的接口地址。")
        headers = {"Authorization": f"Bearer {key}"}
        found = {item["id"]: item for item in request(base.rstrip("/") + "/models", headers, secret=key).get("data", [])
                 if isinstance(item, dict) and item.get("id")}
        if "siliconflow" in base:
            # 硅基流动 lists speech models (SenseVoice for 语音转文字) only when asked for that type.
            try:
                extra = request(base.rstrip("/") + "/models?type=audio&sub_type=speech-to-text", headers, secret=key)
                found.update({item["id"]: item for item in extra.get("data", []) if isinstance(item, dict) and item.get("id")})
            except ValueError:
                pass
        return sorted(found.items())
    if kind == "gemini":
        reply = request(f"{(base or catalog.PRESET_BY_ID['gemini']['base']).rstrip('/')}/v1beta/models?pageSize=200",
                        {"x-goog-api-key": key}, secret=key)
        return sorted((item["name"].removeprefix("models/"), {}) for item in reply.get("models", [])
                      if "generateContent" in item.get("supportedGenerationMethods", []))
    if kind == "anthropic":
        reply = request((base or catalog.PRESET_BY_ID["anthropic"]["base"]).rstrip("/") + "/v1/models?limit=100",
                        {"x-api-key": key, "anthropic-version": "2023-06-01"}, secret=key)
        return [(item["id"], {}) for item in reply.get("data", [])]
    if kind == "minimax":
        return [("speech-2.8-hd", {})]
    raise ValueError("这类服务没有模型列表。")


def guess_caps(kind, model, info=None):
    """What a model can probably do: from the input types the service lists (OpenRouter), else from its name.
    The console shows this as a guess the user can change."""
    allowed = catalog.KINDS[kind]["caps"]
    if kind == "minimax":
        return ["voice"]
    shape = (info or {}).get("architecture") or {}
    inputs, outputs = shape.get("input_modalities"), shape.get("output_modalities")
    if isinstance(inputs, list) and isinstance(outputs, list):
        if "text" not in outputs:
            return []
        caps = ["write", "cover"] + (["see"] if "image" in inputs else []) + (["video"] if "video" in inputs else [])
        return [cap for cap in caps if cap in allowed]
    if ASR.search(model):
        return [cap for cap in ("asr",) if cap in allowed]
    if NOT_CHAT.search(model):
        return []
    caps = ["write", "cover"]
    if kind in ("gemini", "anthropic") or VISION.search(model):
        caps.append("see")
    if kind == "gemini":
        caps += ["video", "asr"]
    elif VIDEO.search(model):
        caps.append("video")
    return [cap for cap in caps if cap in allowed]


def test(provider, key):
    """One sentence on whether the service is usable now."""
    kind = provider["kind"]
    if kind in environment.FOR_PROVIDER.values() or kind in environment.FOR_PROVIDER:
        component = environment.FOR_PROVIDER[kind]
        environment.require(component)
        detail = environment.check(environment.BY_ID[component])[1]
        if kind == "edge":
            return "Edge 在线语音组件已安装，生成时需要联网。"
        return f"找到了 {detail}。还没登录的话，到「运行环境」点「登录」。"
    if kind == "windows":
        if os.name != "nt":
            raise ValueError("Windows 语音只能在 Windows 上用。")
        return "可以使用。"
    if not key:
        raise ValueError("还没有填 API Key。")
    if kind == "minimax":
        from .. import minimax_voice
        try:
            minimax_voice.synthesize("测试", key)
        except ValueError as error:
            raise ValueError(redact(error, key)) from None
        return "试配了两个字，MiniMax 配音可以用。"
    models = list_models(kind, provider.get("base", ""), key)
    chosen = provider.get("model")
    if chosen and models and chosen not in models:
        raise ValueError(f"能连上，但这个 Key 下没有模型 {chosen}。")
    return f"能连上，这个 Key 可以用 {len(models)} 个模型。"
