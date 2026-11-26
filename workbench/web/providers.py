"""Recognise a pasted key, read a service's model list, and check that a configured service answers.

Paste handling: the text may be a bare key, an address and a key, environment lines or a whole curl command. The
service is named by, in order: an address or name in the text, a key format only one service issues, or, for plain
"sk-" keys, by asking each likely service for its model list with that key and keeping the one that accepts it.
"""

from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
import re
import shutil
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from . import catalog

TIMEOUT = 15
KEY = re.compile(
    r"AIza[0-9A-Za-z_-]{35}|sk-ant-[\w-]{20,}|sk-or-[\w-]{20,}|sk-(?:proj|svcacct|admin)-[\w-]{20,}|sk-[A-Za-z0-9]{20,}"
    r"|eyJ[\w-]+\.[\w-]+\.[\w-]+|[0-9a-f]{32}\.[A-Za-z0-9]{16}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
URL = re.compile(r"https?://[^\s\"'<>`]+")
MODEL = re.compile(r"[\"']?model[\"']?\s*[:=]\s*[\"']?([\w./:-]+)", re.I)
VISION = re.compile(r"vl|vision|4o|gpt-4\.1|gpt-5|o[34]|gemini|claude|glm-4(\.\d+)?v|seed|pixtral|llava|qvq|omni|kimi-k2|internvl", re.I)
NOT_CHAT = re.compile(r"embed|rerank|bge|dall|image|flux|stable|sdxl|tts|speech|audio|whisper|moderation|realtime|transcribe", re.I)
ASR = re.compile(r"whisper|transcribe|asr|paraformer|sensevoice", re.I)


def parse(text):
    """Key, address and model named in a pasted text (any of them may be empty)."""
    text = (text or "").strip()
    keys = KEY.findall(text)
    key = max(keys, key=len) if keys else ""
    if not key and re.fullmatch(r"[\x21-\x7e]{16,}", text) and not URL.search(text):
        key = text
    url = ""
    for match in URL.findall(text):
        url = re.sub(r"/(chat/completions|completions|models|messages|responses)/?$", "", match.rstrip("/.,;)"))
        break
    model = (MODEL.search(text) or [None, ""])[1]
    return key, url, model


def detect(text):
    """Which presets fit the paste, best first, and why. Network probing is left to probe()."""
    key, url, model = parse(text)
    rest = text.replace(key, "") if key else text
    named = [item for item in catalog.PRESETS if item["hint"] and (re.search(item["hint"], url, re.I) or re.search(item["hint"], rest, re.I))]
    if named:
        return {"key": key, "base": url or named[0]["base"], "model": model, "presets": [named[0]["id"]],
                "by": "接口地址" if url else "粘贴内容里的名称", "probe": False}
    if key:
        exact = [item["id"] for item in catalog.PRESETS if item.get("key") and re.fullmatch(item["key"], key)]
        if exact:
            return {"key": key, "base": url, "model": model, "presets": exact, "by": "Key 格式", "probe": False}
        if key.startswith("sk-"):
            return {"key": key, "base": url, "model": model, "presets": list(catalog.SHARED_KEY_PRESETS), "by": "试连", "probe": True}
    if url:
        return {"key": key, "base": url, "model": model, "presets": ["custom"], "by": "接口地址", "probe": False}
    return {"key": key, "base": "", "model": model, "presets": [], "by": "", "probe": False}


def probe(key, preset_ids):
    """Presets among preset_ids whose model list accepts this key."""
    def accepts(preset_id):
        preset = catalog.PRESET_BY_ID[preset_id]
        try:
            list_models(preset["kind"], preset["base"], key)
            return True
        except ValueError:
            return False

    with ThreadPoolExecutor(max_workers=len(preset_ids) or 1) as pool:
        results = list(pool.map(accepts, preset_ids))
    return [preset_id for preset_id, ok in zip(preset_ids, results) if ok]


def request(url, headers=None, data=None, timeout=TIMEOUT):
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
        raise ValueError(f"服务返回错误 {error.code}：{detail}") from None
    except URLError as error:
        raise ValueError(f"连不上这个地址：{error.reason}") from None
    except (TimeoutError, OSError) as error:
        raise ValueError(f"连接超时或失败：{error}") from None
    except ValueError:
        raise ValueError("服务返回的内容不是 JSON，接口地址可能不对。") from None


def list_models(kind, base, key):
    """Model ids the service offers to this key. Raises ValueError with a sentence for the console."""
    if kind == "openai":
        reply = request(base.rstrip("/") + "/models", {"Authorization": f"Bearer {key}"})
        return sorted(item["id"] for item in reply.get("data", []) if isinstance(item, dict) and item.get("id"))
    if kind == "gemini":
        reply = request(f"{(base or catalog.PRESET_BY_ID['gemini']['base']).rstrip('/')}/v1beta/models?pageSize=200&key={quote(key)}")
        return sorted(item["name"].removeprefix("models/") for item in reply.get("models", [])
                      if "generateContent" in item.get("supportedGenerationMethods", []))
    if kind == "anthropic":
        reply = request((base or catalog.PRESET_BY_ID["anthropic"]["base"]).rstrip("/") + "/v1/models?limit=100",
                        {"x-api-key": key, "anthropic-version": "2023-06-01"})
        return [item["id"] for item in reply.get("data", [])]
    if kind == "minimax":
        return ["speech-2.8-hd"]
    raise ValueError("这类服务没有模型列表。")


def guess_caps(kind, model):
    """What a model can probably do, from its name. The console shows this as a guess the user can change."""
    allowed = catalog.KINDS[kind]["caps"]
    if kind == "minimax":
        return ["voice"]
    if ASR.search(model):
        return [cap for cap in ("asr",) if cap in allowed]
    if NOT_CHAT.search(model):
        return []
    caps = ["write", "cover"]
    if kind in ("gemini", "anthropic") or VISION.search(model):
        caps.append("see")
    if kind == "gemini" or re.search(r"gemini", model, re.I):
        caps += ["video", "asr"]
    return [cap for cap in caps if cap in allowed]


def test(provider, key):
    """One sentence on whether the service is usable now."""
    kind = provider["kind"]
    if kind in ("codex_cli", "claude_cli"):
        names = ("codex.exe", "codex.cmd", "codex") if kind == "codex_cli" else ("claude.exe", "claude")
        found = next((shutil.which(name) for name in names if shutil.which(name)), None)
        if not found:
            raise ValueError(f"这台电脑上找不到 {catalog.KINDS[kind]['name']} 命令行，请先安装并登录。")
        return f"找到了 {found}。登录状态在第一次生成时检查。"
    if kind == "edge":
        if importlib.util.find_spec("edge_tts") is None:
            raise ValueError("缺少 edge-tts 组件，请重新运行安装。")
        return "Edge 在线语音组件已安装，生成时需要联网。"
    if kind == "windows":
        if os.name != "nt":
            raise ValueError("Windows 语音只能在 Windows 上用。")
        return "可以使用。"
    if not key:
        raise ValueError("还没有填 API Key。")
    if kind == "minimax":
        from .. import minimax_voice
        minimax_voice.synthesize("测试", key)
        return "试配了两个字，MiniMax 配音可以用。"
    models = list_models(kind, provider.get("base", ""), key)
    chosen = provider.get("model")
    if chosen and models and chosen not in models:
        raise ValueError(f"能连上，但这个 Key 下没有模型 {chosen}。")
    return f"能连上，这个 Key 可以用 {len(models)} 个模型。"
