"""Settings the one-click pipeline reads while it runs.

The defaults are the values the pipeline used before the console existed, so the Tk workbench behaves as before.
The web console builds an Options from its saved settings and applies it for the length of one generation job.
Only one job applies options at a time (the lock), which is also how generation is scheduled.
"""

from contextlib import contextmanager
from dataclasses import dataclass, field, replace
import threading

DEFAULT_PLATFORM_STYLE = {
    "抖音": "标题一句话直给看点，15 到 30 字；3 到 5 个话题。",
    "快手": "口语、接地气，像跟老顾客聊天，15 到 30 字；3 到 5 个话题。",
    "视频号": "简洁平实，适合转发给熟人，15 到 30 字；2 到 4 个话题。",
    "小红书": "标题不超过 20 字；正文 3 到 6 行，真实体验口吻，可以分点；5 到 8 个话题。",
    "B站": "标题说清视频内容，不超过 40 字；正文是 1 到 2 句简介；5 到 8 个标签。",
}


@dataclass(frozen=True)
class Platform:
    name: str
    style: str
    title_max: int = 60
    tags_max: int = 8
    body: bool = False
    cover: str = "9:16"


DEFAULT_PLATFORMS = tuple(Platform(name, style, body=name in ("小红书", "B站"), cover="3:4" if name in ("小红书", "视频号") else "9:16")
                          for name, style in DEFAULT_PLATFORM_STYLE.items())


@dataclass(frozen=True)
class Options:
    # 拍摄清单
    list_min: int = 5
    list_max: int = 7
    item_min_seconds: int = 3
    item_max_seconds: int = 8
    require_result: bool = True
    tips: tuple = ("手机竖着拍，镜头擦干净，光线够亮。", "每条拍完多停 2 秒再结束，手尽量稳，不用说话。",
                   "同一个动作只拍一条最清楚的，不同步骤分开拍。")
    # 素材理解与选片
    max_samples: int = 24
    max_shot_ms: int = 6000
    opening_lead_ms: int = 300
    target_seconds: int = 20
    max_seconds: int = 30
    # 清单核对
    coverage: bool = True
    # 字幕（1080×1920 画布）
    caption_font: str = "Microsoft YaHei"
    caption_size: int = 72
    caption_outline: int = 4
    safe_side: int = 120
    safe_top: int = 320
    caption_bottom: int = 420
    # 封面与文案
    cover_min: int = 4
    cover_max: int = 12
    platforms: tuple = DEFAULT_PLATFORMS
    shop: dict = field(default_factory=dict)
    # 违规词：None 用内置规则，否则为 (pattern, reason) 列表
    wording_rules: tuple = None
    edge_voice: str = "zh-CN-YunyangNeural"
    # 对标拆解：旁白和对标原话的相似度（%）到这条线就退回重写
    similarity_alert: int = 40

    def narration_chars(self):
        """Total narration length the plan asks for, from the target duration (20–30 s gave 85–110)."""
        return round(self.target_seconds * 4.25), round(self.max_seconds * 3.67)

    def platform_names(self):
        return tuple(item.name for item in self.platforms)


DEFAULT = Options()
_current = DEFAULT
_lock = threading.Lock()


def get():
    return _current


@contextmanager
def applied(options):
    """Use these options for the pipeline calls inside the block (one block at a time)."""
    global _current
    with _lock:
        _current = options
        try:
            yield options
        finally:
            _current = DEFAULT


__all__ = ["Options", "Platform", "DEFAULT", "get", "applied", "replace"]
