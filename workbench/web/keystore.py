"""API keys for model services, kept out of the settings file.

On Windows each key is a generic credential in the Windows Credential Manager, like the MiniMax key the Tk workbench
already saves (same name, so that key carries over). Elsewhere (development and tests only) keys go to a file only the
current user can read.
"""

import json
import os
from pathlib import Path

from .. import minimax_voice

PREFIX = "VideoFactory/"
LEGACY = {"minimax": minimax_voice.CREDENTIAL}
MAX_LENGTH = 1280


def target(provider_id):
    return LEGACY.get(provider_id, PREFIX + provider_id)


def check(value):
    key = (value or "").strip()
    if not key:
        raise ValueError("API Key 不能为空。")
    if any(not 33 <= ord(char) <= 126 for char in key):
        raise ValueError("API Key 里有空格、中文或不可见字符，请只粘贴 Key 本身。")
    if len(key) > MAX_LENGTH:
        raise ValueError("API Key 太长，请只粘贴 Key 本身。")
    return key


def hint(key):
    """What the console shows instead of the key."""
    if not key:
        return ""
    return key[:4] + "…" + key[-4:] if len(key) > 12 else "…" + key[-2:]


class FileStore:
    def __init__(self, path):
        self.path = Path(path)

    def _read(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _write(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data), encoding="utf-8")
        os.chmod(temporary, 0o600)
        temporary.replace(self.path)

    def get(self, provider_id):
        return self._read().get(target(provider_id), "")

    def set(self, provider_id, key):
        data = self._read()
        data[target(provider_id)] = check(key)
        self._write(data)

    def delete(self, provider_id):
        data = self._read()
        if data.pop(target(provider_id), None) is not None:
            self._write(data)


class WindowsStore:
    def get(self, provider_id):
        import pywintypes
        import win32cred

        try:
            blob = win32cred.CredRead(target(provider_id), win32cred.CRED_TYPE_GENERIC, 0)["CredentialBlob"]
        except pywintypes.error as error:
            if error.winerror == 1168:
                return ""
            raise ValueError(f"Windows 凭据管理器无法读取密钥（错误 {error.winerror}）。") from None
        try:
            return blob.decode("utf-16-le").strip()
        except UnicodeError:
            raise ValueError("已保存的密钥无法读取，请重新填写。") from None

    def set(self, provider_id, key):
        import pywintypes
        import win32cred

        try:
            win32cred.CredWrite({"Type": win32cred.CRED_TYPE_GENERIC, "TargetName": target(provider_id),
                                 "CredentialBlob": check(key), "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
                                 "UserName": provider_id}, 0)
        except pywintypes.error as error:
            raise ValueError(f"Windows 凭据管理器无法保存密钥（错误 {error.winerror}）。") from None

    def delete(self, provider_id):
        import pywintypes
        import win32cred

        try:
            win32cred.CredDelete(target(provider_id), win32cred.CRED_TYPE_GENERIC, 0)
        except pywintypes.error as error:
            if error.winerror != 1168:
                raise ValueError(f"Windows 凭据管理器无法删除密钥（错误 {error.winerror}）。") from None


def default_store(state_folder):
    return WindowsStore() if os.name == "nt" else FileStore(Path(state_folder) / "console-keys.json")
