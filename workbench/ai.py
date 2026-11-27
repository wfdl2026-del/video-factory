"""Route the pipeline's model calls to the services chosen in the console, with fallback and a record.

A call that sends a picture needs "see" (看素材画面); a text-only call needs "write" (写清单和文案). Each capability has
a primary and a backup service. When the primary fails, times out or answers with something that does not fit the
asked JSON, the backup gets the same call, and the record says which service answered and why it switched.

Adapters: Codex and Claude Code command lines (the existing calls), OpenAI-compatible chat APIs (DeepSeek, 通义, Kimi,
智谱, 豆包, 硅基流动, OpenAI, OpenRouter, custom), the Gemini API and the Claude API. Voices are routed the same way in
quick_video.prepare_voiced.
"""

import base64
import json
from pathlib import Path
import re
import threading
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from . import shot_labels

TIMEOUT = 240
VOICE_NAMES = {"minimax": "minimax", "edge": "edge", "windows": "windows"}
CAPABILITY_NAMES = {"see": "看素材画面", "write": "写清单和文案", "voice": "配音", "video": "看整段视频",
                    "asr": "语音转文字"}
# Whole files sent inline in one request; bigger files would need the provider's upload API.
MAX_MEDIA_BYTES = 18 * 1024 * 1024


class Unfit(ValueError):
    """The service answered, but not with JSON that fits the schema."""


# ---------- JSON checking ----------
def conform(schema, value, path="结果"):
    """value checked against the subset of JSON Schema the pipeline uses; returns it with numbers coerced."""
    kind = schema.get("type")
    if "enum" in schema and value not in schema["enum"]:
        raise Unfit(f"{path} 的值 {str(value)[:40]!r} 不在可选范围内")
    if kind == "object":
        if not isinstance(value, dict):
            raise Unfit(f"{path} 应该是对象")
        properties = schema.get("properties", {})
        missing = [key for key in schema.get("required", []) if key not in value]
        if missing:
            raise Unfit(f"{path} 缺少 {'、'.join(missing)}")
        return {key: conform(properties[key], item, f"{path}.{key}") if key in properties else item
                for key, item in value.items() if key in properties or not schema.get("additionalProperties") is False}
    if kind == "array":
        if not isinstance(value, list):
            raise Unfit(f"{path} 应该是数组")
        return [conform(schema.get("items", {}), item, f"{path}[{index}]") for index, item in enumerate(value)]
    if kind == "string":
        if not isinstance(value, str):
            raise Unfit(f"{path} 应该是文字")
        return value
    if kind == "integer":
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise Unfit(f"{path} 应该是整数")
        try:
            return int(value)
        except ValueError:
            raise Unfit(f"{path} 应该是整数") from None
    if kind == "number":
        try:
            return float(value)
        except (TypeError, ValueError):
            raise Unfit(f"{path} 应该是数字") from None
    if kind == "boolean":
        if isinstance(value, str) and value.lower() in ("true", "false"):
            return value.lower() == "true"
        if not isinstance(value, bool):
            raise Unfit(f"{path} 应该是 true 或 false")
    return value


def parse_json(text):
    """The JSON object in a model reply (bare, in a ``` block, or after some words)."""
    text = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except ValueError:
                pass
    raise Unfit("回复里没有可读的 JSON")


def json_instruction(schema):
    return ("\n\n只输出一个 JSON 对象，不要任何解释或 Markdown。它必须符合这个 JSON Schema（字段名、必填项、可选值都要一致）：\n"
            + json.dumps(schema, ensure_ascii=False))


# ---------- adapters ----------
def post(url, payload, headers, key, timeout=TIMEOUT):
    from .web.providers import redact
    request = Request(url, data=json.dumps(payload).encode("utf-8"),
                      headers={"Content-Type": "application/json", "User-Agent": "VideoWorkbench", **headers})
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:300]
        if error.code in (401, 403):
            raise ValueError("服务拒绝了 Key（没有权限、已失效或余额不足）。") from None
        raise ValueError(redact(f"服务返回错误 {error.code}：{detail}", key)) from None
    except (URLError, TimeoutError, OSError) as error:
        raise ValueError(redact(f"连不上服务：{getattr(error, 'reason', error)}", key)) from None
    except ValueError:
        raise ValueError("服务返回的不是 JSON。") from None


def image_part(image):
    data = Path(image).read_bytes()
    kind = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
    return kind, base64.b64encode(data).decode("ascii")


def ask_openai(provider, key, prompt, image):
    content = [{"type": "text", "text": prompt}]
    if image:
        kind, data = image_part(image)
        content.append({"type": "image_url", "image_url": {"url": f"data:{kind};base64,{data}"}})
    payload = {"model": provider["model"], "messages": [{"role": "user", "content": content if image else prompt}],
               "response_format": {"type": "json_object"}, "temperature": 0.4}
    reply = post(provider["base"].rstrip("/") + "/chat/completions", payload, {"Authorization": f"Bearer {key}"}, key)
    try:
        return reply["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise Unfit("回复格式不是 OpenAI 兼容接口的格式") from None


def ask_gemini(provider, key, prompt, image):
    parts = [{"text": prompt}]
    if image:
        kind, data = image_part(image)
        parts.append({"inline_data": {"mime_type": kind, "data": data}})
    base = (provider.get("base") or "https://generativelanguage.googleapis.com").rstrip("/")
    payload = {"contents": [{"role": "user", "parts": parts}],
               "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4}}
    reply = post(f"{base}/v1beta/models/{provider['model']}:generateContent", payload, {"x-goog-api-key": key}, key)
    try:
        return "".join(part.get("text", "") for part in reply["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError, TypeError):
        raise Unfit("Gemini 没有返回内容（可能被安全设置拦截）") from None


def ask_anthropic(provider, key, prompt, image):
    content = []
    if image:
        kind, data = image_part(image)
        content.append({"type": "image", "source": {"type": "base64", "media_type": kind, "data": data}})
    content.append({"type": "text", "text": prompt})
    base = (provider.get("base") or "https://api.anthropic.com").rstrip("/")
    reply = post(f"{base}/v1/messages", {"model": provider["model"], "max_tokens": 8000,
                                          "messages": [{"role": "user", "content": content}]},
                 {"x-api-key": key, "anthropic-version": "2023-06-01"}, key)
    try:
        return "".join(block.get("text", "") for block in reply["content"] if block.get("type") == "text")
    except (KeyError, TypeError):
        raise Unfit("Claude API 没有返回文字") from None


def ask_gemini_media(provider, key, prompt, media, mime):
    """One video or audio file inline with the prompt (Gemini reads picture and sound together)."""
    data = Path(media).read_bytes()
    if len(data) > MAX_MEDIA_BYTES:
        raise ValueError(f"文件 {len(data) // 1024 // 1024} MB，超过一次能直接发送的 18 MB")
    parts = [{"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode("ascii")}}, {"text": prompt}]
    base = (provider.get("base") or "https://generativelanguage.googleapis.com").rstrip("/")
    payload = {"contents": [{"role": "user", "parts": parts}],
               "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3}}
    reply = post(f"{base}/v1beta/models/{provider['model']}:generateContent", payload, {"x-goog-api-key": key}, key,
                 timeout=600)
    try:
        return "".join(part.get("text", "") for part in reply["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError, TypeError):
        raise Unfit("Gemini 没有返回内容（可能被安全设置拦截）") from None


def ask_openai_media(provider, key, prompt, media, mime):
    """A whole video with the prompt through an OpenAI-compatible chat endpoint, as a video_url data URL: the form
    通义千问 VL, 智谱 GLM-4V, 豆包 and OpenRouter's video models take. A service that does not take video says so
    with an error, and the route moves on (对标拆解 then reads the shots one by one)."""
    data = Path(media).read_bytes()
    if len(data) > MAX_MEDIA_BYTES:
        raise ValueError(f"文件 {len(data) // 1024 // 1024} MB，超过一次能直接发送的 18 MB")
    content = [{"type": "video_url", "video_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"}},
               {"type": "text", "text": prompt}]
    payload = {"model": provider["model"], "messages": [{"role": "user", "content": content}],
               "response_format": {"type": "json_object"}, "temperature": 0.3}
    reply = post(provider["base"].rstrip("/") + "/chat/completions", payload, {"Authorization": f"Bearer {key}"}, key,
                 timeout=600)
    try:
        return reply["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise Unfit("回复格式不是 OpenAI 兼容接口的格式") from None


def multipart(fields, files):
    """A multipart/form-data body: fields {name: text}, files {name: (filename, bytes, mime)}."""
    boundary = "----VideoWorkbench" + uuid.uuid4().hex
    out = bytearray()
    for name, value in fields.items():
        out += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n").encode("utf-8")
    for name, (filename, data, mime) in files.items():
        out += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{filename}\"\r\n"
                f"Content-Type: {mime}\r\n\r\n").encode("utf-8") + data + b"\r\n"
    out += f"--{boundary}--\r\n".encode("ascii")
    return bytes(out), f"multipart/form-data; boundary={boundary}"


def transcribe_openai(provider, key, prompt, media, mime):
    """Speech to text through an OpenAI-compatible /audio/transcriptions endpoint (OpenAI Whisper, 硅基流动
    SenseVoice, Groq and others). The prompt is not sent: these endpoints only transcribe."""
    from .web.providers import redact
    data = Path(media).read_bytes()
    if len(data) > 24 * 1024 * 1024:
        raise ValueError(f"音频 {len(data) // 1024 // 1024} MB，超过转写接口一次能收的 25 MB")
    body, kind = multipart({"model": provider["model"], "response_format": "json"},
                           {"file": (Path(media).name, data, mime)})
    request = Request(provider["base"].rstrip("/") + "/audio/transcriptions", data=body,
                      headers={"Content-Type": kind, "Authorization": f"Bearer {key}", "User-Agent": "VideoWorkbench"})
    try:
        with urlopen(request, timeout=600) as response:
            reply = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:300]
        if error.code in (401, 403):
            raise ValueError("服务拒绝了 Key（没有权限、已失效或余额不足）。") from None
        if error.code == 404:
            raise ValueError("这个接口没有语音转写（/audio/transcriptions），换一个支持转写的服务或模型") from None
        raise ValueError(redact(f"服务返回错误 {error.code}：{detail}", key)) from None
    except (URLError, TimeoutError, OSError) as error:
        raise ValueError(redact(f"连不上服务：{getattr(error, 'reason', error)}", key)) from None
    except ValueError:
        raise ValueError("服务返回的不是 JSON。") from None
    if not isinstance(reply, dict) or not isinstance(reply.get("text"), str):
        raise Unfit("转写接口没有返回 text")
    return json.dumps({"text": reply["text"]}, ensure_ascii=False)


API_ADAPTERS = {"openai": ask_openai, "gemini": ask_gemini, "anthropic": ask_anthropic}
# Whole files per capability: Gemini reads a video with its sound and transcribes audio; OpenAI-compatible services
# take a video in chat (models that can) and transcribe audio through /audio/transcriptions.
MEDIA_ADAPTERS = {"video": {"gemini": ask_gemini_media, "openai": ask_openai_media},
                  "asr": {"gemini": ask_gemini_media, "openai": transcribe_openai}}


# ---------- router ----------
class Router:
    """Installed as shot_labels.ROUTER for one job. providers: capability -> [(provider dict, key)] in route order."""

    def __init__(self, routes, log=None, skipped=None):
        self.routes = routes
        self.skipped = skipped or {}   # capability -> why assigned services were left out ("Claude Code 已停用")
        self.log = log or (lambda line: None)
        self.record = []
        self.lock = threading.Lock()

    # The pipeline's ask(binary, folder, schema, prompt, image) lands here.
    def ask(self, folder, schema, prompt, image=None):
        capability = "see" if image else "write"
        chain = self.routes.get(capability) or []
        if not chain:
            why = "；".join(self.skipped.get(capability, []))
            raise ValueError(f"「{CAPABILITY_NAMES[capability]}」没有可用的服务" + (f"（{why}）" if why else "")
                             + "，请到「模型与服务」里启用或另选一个。")
        errors = []
        for index, (provider, key) in enumerate(chain):
            started = time.time()
            try:
                answer = self.call(provider, key, folder, schema, prompt, image)
            except ValueError as error:
                reason = str(error).splitlines()[0][:200]
                errors.append(f"{provider['name']}：{reason}")
                self.note(capability, provider, False, reason, started, index)
                continue
            self.note(capability, provider, True, "", started, index, errors)
            return answer
        raise ValueError(f"「{CAPABILITY_NAMES[capability]}」的服务都没成功：" + "；".join(errors))

    def ask_media(self, capability, folder, schema, prompt, media, mime):
        """A whole video ("video") or audio file ("asr") with the prompt, through that capability's route."""
        chain = self.routes.get(capability) or []
        if not chain:
            why = "；".join(self.skipped.get(capability, []))
            raise ValueError(f"「{CAPABILITY_NAMES[capability]}」没有可用的服务" + (f"（{why}）" if why else ""))
        errors = []
        for index, (provider, key) in enumerate(chain):
            started = time.time()
            try:
                adapter = MEDIA_ADAPTERS.get(capability, {}).get(provider["kind"])
                if not adapter:
                    raise ValueError("这类服务不能直接看整段视频" if capability == "video" else "这类服务不能转写语音")
                if not key:
                    raise ValueError("没有填 API Key")
                full = prompt + json_instruction(schema)
                try:
                    answer = json.dumps(conform(schema, parse_json(adapter(provider, key, full, media, mime))),
                                        ensure_ascii=False)
                except Unfit as error:
                    self.log(f"· {provider['name']} 的回复不合格式（{error}），让它重写一次…")
                    text = adapter(provider, key, full + f"\n\n上一次的回复不合格：{error}。请重新输出完整、合格的 JSON。",
                                   media, mime)
                    try:
                        answer = json.dumps(conform(schema, parse_json(text)), ensure_ascii=False)
                    except Unfit as again:
                        raise ValueError(f"回复不符合要求的格式：{again}") from None
            except ValueError as error:
                reason = str(error).splitlines()[0][:200]
                errors.append(f"{provider['name']}：{reason}")
                self.note(capability, provider, False, reason, started, index)
                continue
            self.note(capability, provider, True, "", started, index, errors)
            return answer
        raise ValueError(f"「{CAPABILITY_NAMES[capability]}」的服务都没成功：" + "；".join(errors))

    def call(self, provider, key, folder, schema, prompt, image):
        kind = provider["kind"]
        if kind in ("codex_cli", "claude_cli"):
            binary = shot_labels.find_codex() if kind == "codex_cli" else shot_labels.find_claude()
            if not binary:
                raise ValueError("这台电脑上找不到这个命令行工具")
            text = shot_labels.ask(binary, folder, schema, prompt, image, model=provider.get("model") or None)
            return json.dumps(conform(schema, parse_json(text)), ensure_ascii=False)
        adapter = API_ADAPTERS.get(kind)
        if not adapter:
            raise ValueError("这类服务不能用来看图或写文案")
        if not key:
            raise ValueError("没有填 API Key")
        full = prompt + json_instruction(schema)
        try:
            return json.dumps(conform(schema, parse_json(adapter(provider, key, full, image))), ensure_ascii=False)
        except Unfit as error:
            # One more try with the problem named; models usually fix a missing field when told.
            self.log(f"· {provider['name']} 的回复不合格式（{error}），让它重写一次…")
            text = adapter(provider, key, full + f"\n\n上一次的回复不合格：{error}。请重新输出完整、合格的 JSON。", image)
            try:
                return json.dumps(conform(schema, parse_json(text)), ensure_ascii=False)
            except Unfit as again:
                raise ValueError(f"回复不符合要求的格式：{again}") from None

    def note(self, capability, provider, ok, reason, started, index, earlier=()):
        entry = {"capability": capability, "name": CAPABILITY_NAMES[capability], "provider": provider["name"],
                 "provider_id": provider["id"], "ok": ok, "reason": reason, "backup": index > 0,
                 "seconds": round(time.time() - started, 1)}
        with self.lock:
            self.record.append(entry)
        if ok and index:
            self.log(f"· {CAPABILITY_NAMES[capability]}：首选不可用（{earlier[-1] if earlier else ''}），由备用 {provider['name']} 完成")
        elif not ok:
            self.log(f"· {CAPABILITY_NAMES[capability]}：{provider['name']} 失败：{reason}")

    def voices(self):
        out = []
        for index, (provider, _key) in enumerate(self.routes.get("voice") or []):
            name = VOICE_NAMES.get(provider["kind"])
            if not name:
                continue

            def report(ok, reason, provider=provider, index=index, started=time.time()):
                self.note("voice", provider, ok, reason[:200], started, index,
                          [entry["provider"] + "：" + entry["reason"] for entry in self.record if entry["capability"] == "voice" and not entry["ok"]])
            out.append((name, report))
        return out

    def summary(self):
        """Per capability: who answered how many calls, and every switch with its reason."""
        rows = {}
        for entry in self.record:
            row = rows.setdefault(entry["capability"], {"name": entry["name"], "used": {}, "failures": []})
            if entry["ok"]:
                row["used"][entry["provider"]] = row["used"].get(entry["provider"], 0) + 1
            else:
                row["failures"].append(f"{entry['provider']}：{entry['reason']}")
        return [{"capability": capability, **row} for capability, row in rows.items()]


def installed(router):
    """Context manager: the pipeline's model calls go through router inside the block."""
    class _Installed:
        def __enter__(self):
            self.token = shot_labels._ROUTER.set(router)
            return router

        def __exit__(self, *exc):
            shot_labels._ROUTER.reset(self.token)
    return _Installed()
