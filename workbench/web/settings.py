"""The console's settings: services and routes, modules, platforms, shops, wording rules and system options.

Stored as one JSON file next to the workbench's other state. Reading always merges with the catalog defaults, so a
module or platform added in a later version appears with its default without touching the saved file. Keys are never
stored here (see keystore.py).
"""

import copy
import json
import os
from pathlib import Path
import re
import threading
import time
import uuid

from . import catalog
from .keystore import hint

VERSION = 1
SECTIONS = ("providers", "routes", "modules", "platforms", "shops", "wording", "system")
DEFAULT_SYSTEM = {"concurrency": 1, "port": 8765, "open_window": True, "keep_runs_days": 0}


def defaults():
    return {
        "version": VERSION,
        "providers": copy.deepcopy(list(catalog.BUILTIN_PROVIDERS)),
        "routes": copy.deepcopy(catalog.DEFAULT_ROUTES),
        "modules": {item["id"]: {"enabled": item["default"], "values": {}} for item in catalog.MODULES},
        "platforms": copy.deepcopy(list(catalog.DEFAULT_PLATFORMS)),
        "shops": [],
        "wording": {"disabled": [], "custom": []},
        "system": dict(DEFAULT_SYSTEM),
    }


def new_id(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def clean_text(value, limit, name):
    text = " ".join(str(value or "").split()) if limit <= 200 else str(value or "").strip()
    if len(text) > limit:
        raise ValueError(f"{name}不能超过 {limit} 个字。")
    return text


def field_value(field, value):
    """A module field's value in its own type, inside its bounds."""
    kind, label = field["type"], field["label"]
    if kind == "bool":
        return bool(value)
    if kind in ("int", "number"):
        try:
            number = int(value) if kind == "int" else float(value)
        except (TypeError, ValueError):
            raise ValueError(f"「{label}」要填数字。") from None
        if not field["min"] <= number <= field["max"]:
            raise ValueError(f"「{label}」要在 {field['min']} 到 {field['max']} 之间。")
        return number
    if kind == "select":
        if value not in [option[0] for option in field["options"]]:
            raise ValueError(f"「{label}」的选项不存在。")
        return value
    limit = 2000 if kind == "textarea" else 500
    return clean_text(value, limit, f"「{label}」")


def for_capability(provider, need):
    """The service as one capability uses it: a service added with several models (a chat model and a
    transcription model under one Key) answers each capability with a model that can do it."""
    models = provider.get("model_caps") or {}
    chosen = provider.get("model", "")
    if not models or need in models.get(chosen, [need]):
        return provider
    fitting = next((model for model, caps in models.items() if need in caps), "")
    return {**provider, "model": fitting} if fitting else provider


class Settings:
    def __init__(self, path, keys):
        self.path = Path(path)
        self.keys = keys
        self.lock = threading.Lock()

    # ---------- storage ----------
    def raw(self):
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return defaults()
        except (OSError, ValueError) as error:
            raise ValueError(f"设置文件无法读取：{error}。可以删掉 {self.path.name} 恢复默认设置。") from None
        merged = defaults()
        for section in SECTIONS:
            if section in saved:
                merged[section] = saved[section]
        # Catalog entries added later appear with their defaults.
        for item in catalog.MODULES:
            merged["modules"].setdefault(item["id"], {"enabled": item["default"], "values": {}})
        known = {provider["id"] for provider in merged["providers"]}
        merged["providers"] += [copy.deepcopy(item) for item in catalog.BUILTIN_PROVIDERS if item["id"] not in known]
        for capability in catalog.CAPABILITY_IDS:
            merged["routes"].setdefault(capability, ["", ""])
        merged["system"] = {**DEFAULT_SYSTEM, **merged["system"]}
        return merged

    def write(self, data):
        data["version"] = VERSION
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, self.path)

    def update(self, change):
        with self.lock:
            data = self.raw()
            result = change(data)
            self.write(data)
            return result

    # ---------- what the console reads ----------
    def public(self):
        """Everything the console shows: settings with the catalog and each service's key replaced by a hint."""
        data = self.raw()
        for provider in data["providers"]:
            key = ""
            if catalog.KINDS[provider["kind"]]["key"]:
                try:
                    key = self.keys.get(provider["id"])
                except ValueError:
                    key = ""
            provider["has_key"] = bool(key)
            provider["key_hint"] = hint(key)
        data["modules"] = {item["id"]: {**data["modules"][item["id"]],
                                        "values": self.module_values(data, item["id"])} for item in catalog.MODULES}
        data["catalog"] = {
            "capabilities": catalog.CAPABILITIES, "route_needs": catalog.ROUTE_NEEDS, "kinds": catalog.KINDS,
            "presets": [{key: value for key, value in item.items() if key not in ("key", "hint")} for item in catalog.PRESETS],
            "modules": catalog.MODULES, "groups": catalog.MODULE_GROUPS, "builtin_rules": catalog.BUILTIN_RULES,
            "industries": catalog.INDUSTRIES, "voices": catalog.VOICES,
        }
        return data

    @staticmethod
    def module_values(data, module_id):
        fields = catalog.MODULE_BY_ID[module_id]["fields"]
        saved = data["modules"].get(module_id, {}).get("values", {})
        return {field["key"]: saved.get(field["key"], field["default"]) for field in fields}

    def module(self, module_id):
        """Enabled flag and values of one module, for the pipeline."""
        data = self.raw()
        return data["modules"][module_id]["enabled"], self.module_values(data, module_id)

    def route(self, capability):
        """Enabled services for a capability, primary first."""
        data = self.raw()
        providers = {item["id"]: item for item in data["providers"] if item.get("enabled")}
        need = catalog.ROUTE_NEEDS.get(capability, capability)
        return [for_capability(providers[item], need) for item in data["routes"].get(capability, []) if item in providers]

    # ---------- changes ----------
    def set_routes(self, routes):
        def change(data):
            providers = {item["id"]: item for item in data["providers"]}
            for capability, pair in routes.items():
                if capability not in catalog.CAPABILITY_IDS or not isinstance(pair, list) or len(pair) != 2:
                    raise ValueError("能力分配的格式不对。")
                need = catalog.ROUTE_NEEDS.get(capability, capability)
                for provider_id in pair:
                    if provider_id and (provider_id not in providers or need not in providers[provider_id]["caps"]):
                        raise ValueError(f"「{capability_name(capability)}」不能用这个服务。")
                if pair[0] and pair[0] == pair[1]:
                    raise ValueError(f"「{capability_name(capability)}」的首选和备用不能是同一个服务。")
                data["routes"][capability] = pair
        self.update(change)

    def add_provider(self, entry, key=""):
        kind = entry.get("kind")
        if kind not in ("openai", "gemini", "anthropic", "minimax"):
            raise ValueError("只能添加接口类的服务。")
        name = clean_text(entry.get("name"), 30, "名称") or catalog.KINDS[kind]["name"]
        base = clean_text(entry.get("base"), 300, "接口地址").rstrip("/")
        if kind == "openai" and not re.fullmatch(r"https?://[^\s]+", base):
            raise ValueError("请填写以 http:// 或 https:// 开头的接口地址。")
        models = [clean_text(model, 120, "模型名") for model in entry.get("models") or [] if str(model).strip()]
        if kind != "minimax" and not models:
            raise ValueError("至少选一个模型。")
        caps = [cap for cap in entry.get("caps") or [] if cap in catalog.KINDS[kind]["caps"]]
        if not caps:
            raise ValueError("至少要有一项能力。")
        provider = {"id": new_id(entry.get("preset") or kind), "name": name, "kind": kind, "preset": entry.get("preset", ""),
                    "base": base, "models": models, "model": models[0] if models else "",
                    "model_caps": {model: [cap for cap in caps_ if cap in caps]
                                   for model, caps_ in (entry.get("model_caps") or {}).items() if model in models},
                    "caps": caps, "enabled": True, "note": "", "added": time.strftime("%Y-%m-%d %H:%M")}
        if catalog.KINDS[kind]["key"]:
            self.keys.set(provider["id"], key)
        self.update(lambda data: data["providers"].append(provider))
        return provider["id"]

    def edit_provider(self, provider_id, change, key=None):
        def apply(data):
            provider = find(data["providers"], provider_id, "服务")
            if "enabled" in change:
                provider["enabled"] = bool(change["enabled"])
                if not provider["enabled"]:
                    for pair in data["routes"].values():
                        pair[:] = ["" if item == provider_id else item for item in pair]
            if "name" in change:
                provider["name"] = clean_text(change["name"], 30, "名称") or provider["name"]
            if "models" in change:
                models = [clean_text(model, 120, "模型名") for model in change["models"] if str(model).strip()]
                if not models:
                    raise ValueError("至少选一个模型。")
                provider["models"] = models
                if provider.get("model") not in models:
                    provider["model"] = models[0]
                provider["model_caps"] = {model: caps_ for model, caps_ in (provider.get("model_caps") or {}).items()
                                          if model in models}
            if "model_caps" in change:
                allowed = catalog.KINDS[provider["kind"]]["caps"]
                provider["model_caps"] = {model: [cap for cap in caps_ if cap in allowed]
                                          for model, caps_ in (change["model_caps"] or {}).items()
                                          if model in provider.get("models", []) and isinstance(caps_, list)}
            if "model" in change:
                if provider.get("models") and change["model"] not in provider["models"]:
                    raise ValueError("这个模型不在已选模型里。")
                provider["model"] = change["model"]
            if "base" in change and provider["kind"] == "openai":
                base = clean_text(change["base"], 300, "接口地址").rstrip("/")
                if not re.fullmatch(r"https?://[^\s]+", base):
                    raise ValueError("请填写以 http:// 或 https:// 开头的接口地址。")
                provider["base"] = base
            if "caps" in change:
                caps = [cap for cap in change["caps"] if cap in catalog.KINDS[provider["kind"]]["caps"]]
                if not caps:
                    raise ValueError("至少要有一项能力。")
                provider["caps"] = caps
                for capability, pair in data["routes"].items():
                    need = catalog.ROUTE_NEEDS.get(capability, capability)
                    pair[:] = ["" if item == provider_id and need not in caps else item for item in pair]
            for field in ("voice", "monthly_limit"):
                if field in change:
                    provider[field] = clean_text(change[field], 100, field)
        self.update(apply)
        if key:
            self.keys.set(provider_id, key)

    def delete_provider(self, provider_id):
        def change(data):
            provider = find(data["providers"], provider_id, "服务")
            if any(item["id"] == provider_id for item in catalog.BUILTIN_PROVIDERS):
                raise ValueError("内置服务不能删除，可以停用。")
            data["providers"].remove(provider)
            for pair in data["routes"].values():
                pair[:] = ["" if item == provider_id else item for item in pair]
        self.update(change)
        self.keys.delete(provider_id)

    def set_module(self, module_id, enabled=None, values=None):
        item = catalog.MODULE_BY_ID.get(module_id)
        if not item:
            raise ValueError("没有这个模块。")

        def change(data):
            saved = data["modules"].setdefault(module_id, {"enabled": item["default"], "values": {}})
            if enabled is not None:
                if item.get("locked") and not enabled:
                    raise ValueError(f"「{item['name']}」是一键成片必需的模块，不能关闭。")
                saved["enabled"] = bool(enabled)
            if values is not None:
                fields = {field["key"]: field for field in item["fields"]}
                checked = {}
                for key, value in values.items():
                    if key not in fields:
                        raise ValueError(f"模块里没有「{key}」这一项。")
                    checked[key] = field_value(fields[key], value)
                merged = {**self.module_values(data, module_id), **checked}
                for low, high, name in (("min_items", "max_items", "条数"), ("min_seconds", "max_seconds", "秒数"),
                                        ("min_chars", "max_chars", "字数"), ("target_seconds", "max_seconds", "成片时长")):
                    if low in merged and high in merged and merged[low] > merged[high]:
                        raise ValueError(f"{name}的最少值不能大于最多值。")
                saved["values"] = {**saved.get("values", {}), **checked}
        self.update(change)

    def set_platforms(self, platforms):
        checked, names = [], set()
        for item in platforms:
            name = clean_text(item.get("name"), 20, "平台名称")
            if not name or name in names:
                raise ValueError("平台名称不能为空，也不能重复。")
            names.add(name)
            row = {"name": name, "enabled": bool(item.get("enabled")), "cover": item.get("cover") if item.get("cover") in ("9:16", "3:4") else "9:16",
                   "body": bool(item.get("body")), "tone": clean_text(item.get("tone"), 200, "文案口吻")}
            for key, low, high in (("title_max", 5, 200), ("tags_max", 0, 30), ("top", 0, 900), ("side", 0, 400), ("bottom", 0, 900)):
                row[key] = field_value({"type": "int", "label": f"{name}的{key}", "min": low, "max": high}, item.get(key))
            checked.append(row)
        if not checked:
            raise ValueError("至少保留一个平台。")
        self.update(lambda data: data.__setitem__("platforms", checked))

    def set_shops(self, shops):
        checked = []
        for item in shops:
            name = clean_text(item.get("name"), 40, "门店名称")
            if not name:
                raise ValueError("门店名称不能为空。")
            points = [clean_text(line, 80, "卖点") for line in str(item.get("points", "")).splitlines() if line.strip()]
            checked.append({"id": item.get("id") or new_id("shop"), "name": name,
                            "industry": item.get("industry") if item.get("industry") in catalog.INDUSTRIES else "其他",
                            "address": clean_text(item.get("address"), 120, "地址"), "visit": clean_text(item.get("visit"), 80, "到店方式"),
                            "points": points[:20], "voice": item.get("voice") if item.get("voice") in dict(catalog.VOICES) else "owner",
                            "avoid": clean_text(item.get("avoid"), 200, "不要出现的词"), "default": bool(item.get("default"))})
        if checked and not any(item["default"] for item in checked):
            checked[0]["default"] = True
        if sum(item["default"] for item in checked) > 1:
            raise ValueError("只能有一个默认门店。")
        self.update(lambda data: data.__setitem__("shops", checked))

    def set_wording(self, disabled, custom):
        """Custom rules keep what the person typed ("source") and whether it is a regular expression; the
        pattern is rebuilt from those on every save, so saving again never changes a rule's meaning."""
        builtin = {item["id"] for item in catalog.BUILTIN_RULES}
        rules = []
        for item in custom:
            regex = bool(item.get("regex"))
            source = str(item.get("source") or item.get("words") or item.get("pattern") or "").strip()
            if "source" not in item and "words" not in item:
                regex = True    # rules saved before "source" existed only kept their finished pattern
            reason = clean_text(item.get("reason"), 40, "说明") or "自定义"
            if not source:
                raise ValueError("规则不能为空。")
            pattern = source if regex else "|".join(
                re.escape(word.strip()) for word in re.split(r"[、，,|\s]+", source) if word.strip())
            try:
                re.compile(pattern)
            except re.error as error:
                raise ValueError(f"规则「{source}」写法不对：{error}") from None
            rules.append({"id": item.get("id") or new_id("rule"), "source": source, "regex": regex, "pattern": pattern,
                          "reason": reason, "enabled": bool(item.get("enabled", True))})
        self.update(lambda data: data.__setitem__("wording", {"disabled": [item for item in disabled if item in builtin], "custom": rules}))

    def wording_rules(self):
        data = self.raw()
        disabled = set(data["wording"]["disabled"])
        return [(item["pattern"], item["reason"]) for item in catalog.BUILTIN_RULES if item["id"] not in disabled] + \
               [(item["pattern"], item["reason"]) for item in data["wording"]["custom"] if item.get("enabled", True)]

    def set_system(self, values):
        def change(data):
            system = data["system"]
            if "concurrency" in values:
                system["concurrency"] = field_value({"type": "int", "label": "同时生成", "min": 1, "max": 4}, values["concurrency"])
            if "port" in values:
                system["port"] = field_value({"type": "int", "label": "端口", "min": 1024, "max": 65535}, values["port"])
            if "open_window" in values:
                system["open_window"] = bool(values["open_window"])
            if "keep_runs_days" in values:
                system["keep_runs_days"] = field_value({"type": "int", "label": "成片保留天数", "min": 0, "max": 3650}, values["keep_runs_days"])
        self.update(change)

    def export(self):
        """Settings without keys, to copy to another shop's computer."""
        data = self.raw()
        for provider in data["providers"]:
            provider.pop("has_key", None)
        return data

    def import_(self, data):
        if not isinstance(data, dict) or data.get("version") != VERSION:
            raise ValueError("这不是本版本工作台导出的设置文件。")
        current = self.raw()
        for section in SECTIONS:
            if section in data:
                current[section] = data[section]
        self.write(current)


def find(items, item_id, name):
    for item in items:
        if item.get("id") == item_id:
            return item
    raise ValueError(f"没有找到这个{name}。")


def capability_name(capability):
    return next(item["name"] for item in catalog.CAPABILITIES if item["id"] == capability)
