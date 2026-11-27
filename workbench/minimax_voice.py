import contextvars
import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener


LABEL = "MiniMax · 沉稳高管"
VOICE_ID = "Chinese (Mandarin)_Reliable_Executive"
MODEL = "speech-2.8-hd"
ENDPOINT = "https://api.minimax.cn/v1/t2a_v2"
CREDENTIAL = "VideoFactory/MiniMax Speech"


def save_key(value):
    import pywintypes
    import win32cred

    key = value.strip()
    if not key or any(not 33 <= ord(char) <= 126 for char in key):
        raise ValueError("请输入 MiniMax 开放平台的完整 API Key。")
    if len(key) > 1280:
        raise ValueError("输入内容超过 Windows 凭据的长度上限，请只粘贴 API Key。")
    try:
        win32cred.CredWrite({
            "Type": win32cred.CRED_TYPE_GENERIC,
            "TargetName": CREDENTIAL,
            "CredentialBlob": key,
            "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
            "UserName": "MiniMax",
        }, 0)
    except pywintypes.error as error:
        raise ValueError(f"Windows 凭据管理器无法保存 MiniMax Key（错误 {error.winerror}）。") from None


# The web console sets the key it keeps for the running job (per job, so jobs running together do not mix keys);
# outside a job it is empty and the key comes from the Credential Manager or MINIMAX_API_KEY.
KEY_OVERRIDE = contextvars.ContextVar("video_workbench_minimax_key", default=None)


def load_key():
    if KEY_OVERRIDE.get():
        return KEY_OVERRIDE.get()
    try:
        import pywintypes
        import win32cred
    except ImportError:     # not Windows, or pywin32 not installed yet
        return os.getenv("MINIMAX_API_KEY", "").strip()

    try:
        blob = win32cred.CredRead(CREDENTIAL, win32cred.CRED_TYPE_GENERIC, 0)["CredentialBlob"]
    except pywintypes.error as error:
        if error.winerror != 1168:
            raise ValueError(f"Windows 凭据管理器无法读取 MiniMax Key（错误 {error.winerror}）。") from None
        blob = b""
    try:
        stored = blob.decode("utf-16-le").strip()
    except UnicodeError:
        raise ValueError("已保存的 MiniMax Key 无法读取，请在工作台重新配置。") from None
    return stored or os.getenv("MINIMAX_API_KEY", "").strip()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def synthesize(text, key, speed=1.0):
    payload = {
        "model": MODEL,
        "text": text,
        "stream": False,
        "language_boost": "Chinese",
        "output_format": "hex",
        "voice_setting": {"voice_id": VOICE_ID, "speed": round(min(2.0, max(0.5, speed)), 2), "vol": 1, "pitch": 0},
        "audio_setting": {"format": "wav", "sample_rate": 32000, "channel": 1},
    }
    request = Request(ENDPOINT, json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers={
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    })
    try:
        with build_opener(NoRedirect()).open(request, timeout=45) as response:
            result = json.load(response)
    except HTTPError as error:
        raise ValueError(f"MiniMax 服务返回 HTTP {error.code}。请检查语音 API Key 和账户状态。") from None
    except (TimeoutError, URLError):
        raise ValueError("未能连接 MiniMax 语音服务。请检查网络后重试。") from None
    except (UnicodeError, ValueError):
        raise ValueError("MiniMax 没有返回有效的合成结果。") from None
    if not isinstance(result, dict):
        raise ValueError("MiniMax 没有返回有效的合成结果。")
    base = result.get("base_resp")
    status = base.get("status_code") if isinstance(base, dict) else None
    if not isinstance(status, int):
        raise ValueError("MiniMax 没有返回有效的合成状态。")
    if status != 0:
        hint = {
            1002: "请求过于频繁，请稍后再试。",
            1004: "鉴权失败，请检查开放平台 API Key。",
            1008: "账户余额不足，请查看开放平台的语音用量。",
            2049: "API Key 无效，请在工作台重新配置。",
        }.get(status, "请检查 MiniMax 开放平台的账户和语音服务。")
        raise ValueError(f"MiniMax 合成失败（{status}）。{hint}")
    try:
        audio = bytes.fromhex((result.get("data") or {})["audio"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("MiniMax 返回的音频无法读取。") from None
    if not audio.startswith(b"RIFF") or audio[8:12] != b"WAVE":
        raise ValueError("MiniMax 未返回可用的 WAV 旁白。")
    return audio
