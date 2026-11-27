"""What the console can configure: capabilities, provider kinds and presets, feature modules and platform presets.

Everything here is a default or a description. The values people change live in settings.py; nothing in the
pipeline should hard-code a number that also appears here once step 2 wires the pipeline to these settings.
"""

from .. import publish, wording

# Each capability is a job the pipeline hands to a model service. A route picks a primary and a backup service.
CAPABILITIES = (
    {"id": "see", "name": "看素材画面", "use": "看素材、选镜头、写旁白、清单核对（这些调用要发图片）"},
    {"id": "video", "name": "看整段视频", "use": "对标拆解时把整条视频发给模型看：Gemini，或通义千问 VL、智谱 GLM-4V、豆包、OpenRouter 上能看视频的模型等（没有时逐个镜头看画面）"},
    {"id": "write", "name": "写清单和文案", "use": "拍摄清单、各平台文案和封面标题（只发文字）"},
    {"id": "voice", "name": "配音", "use": "成片旁白"},
    {"id": "asr", "name": "语音转文字", "use": "对标视频的旁白原文：Gemini，或硅基流动 SenseVoice、OpenAI Whisper 等转写模型（没有时读画面字幕）"},
    {"id": "cover", "name": "封面标题", "use": "目前随文案一起由「写清单和文案」生成"},
)
CAPABILITY_IDS = tuple(item["id"] for item in CAPABILITIES)
# A route for "cover" may use any service that can write.
ROUTE_NEEDS = {"cover": "write"}

# How the console talks to a service. "caps" is what the kind can do at most; a service's own caps narrow it.
KINDS = {
    "codex_cli": {"name": "Codex", "label": "本机命令行", "caps": ("see", "write", "cover"), "key": False},
    "claude_cli": {"name": "Claude Code", "label": "本机命令行", "caps": ("see", "write", "cover"), "key": False},
    "openai": {"name": "OpenAI 兼容接口", "label": "API", "caps": ("see", "video", "write", "asr", "cover"), "key": True},
    "gemini": {"name": "Google Gemini", "label": "API", "caps": ("see", "video", "write", "asr", "cover"), "key": True},
    "anthropic": {"name": "Claude API", "label": "API", "caps": ("see", "write", "cover"), "key": True},
    "minimax": {"name": "MiniMax 配音", "label": "API", "caps": ("voice",), "key": True},
    "edge": {"name": "Edge 在线语音", "label": "免费", "caps": ("voice",), "key": False},
    "windows": {"name": "Windows 语音", "label": "本机", "caps": ("voice",), "key": False},
}

# Presets fill in the address and recognise a pasted key. "key" is a regular expression for keys only this
# service issues; plain "sk-" keys are shared by several services and are told apart by trying them.
PRESETS = (
    {"id": "deepseek", "name": "DeepSeek", "kind": "openai", "base": "https://api.deepseek.com/v1",
     "hint": r"deepseek", "color": "#4d6bfe", "abbr": "DS"},
    {"id": "qwen", "name": "通义千问", "kind": "openai", "base": "https://dashscope.aliyuncs.com/compatible-mode/v1",
     "hint": r"dashscope|aliyuncs|qwen|通义", "color": "#615ced", "abbr": "QW"},
    {"id": "kimi", "name": "Kimi", "kind": "openai", "base": "https://api.moonshot.cn/v1",
     "hint": r"moonshot|kimi", "color": "#111827", "abbr": "K"},
    {"id": "zhipu", "name": "智谱 GLM", "kind": "openai", "base": "https://open.bigmodel.cn/api/paas/v4",
     "hint": r"bigmodel|zhipu|智谱", "key": r"[0-9a-f]{32}\.[A-Za-z0-9]{16}", "color": "#2b5cff", "abbr": "GL"},
    {"id": "doubao", "name": "豆包（火山方舟）", "kind": "openai", "base": "https://ark.cn-beijing.volces.com/api/v3",
     "hint": r"volces|doubao|豆包|火山方舟", "key": r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
     "color": "#7c3aed", "abbr": "DB"},
    {"id": "siliconflow", "name": "硅基流动", "kind": "openai", "base": "https://api.siliconflow.cn/v1",
     "hint": r"siliconflow|硅基", "key": r"sk-[a-z]{48}", "color": "#8b5cf6", "abbr": "SF"},
    {"id": "openai", "name": "OpenAI", "kind": "openai", "base": "https://api.openai.com/v1",
     "hint": r"api\.openai\.com", "key": r"sk-(proj|svcacct|admin)-[\w-]{20,}", "color": "#0f766e", "abbr": "OA"},
    {"id": "openrouter", "name": "OpenRouter", "kind": "openai", "base": "https://openrouter.ai/api/v1",
     "hint": r"openrouter", "key": r"sk-or-[\w-]{20,}", "color": "#334155", "abbr": "OR"},
    {"id": "gemini", "name": "Google Gemini", "kind": "gemini", "base": "https://generativelanguage.googleapis.com",
     "hint": r"googleapis|gemini", "key": r"AIza[0-9A-Za-z_-]{35}", "color": "#2563eb", "abbr": "G"},
    {"id": "anthropic", "name": "Claude API", "kind": "anthropic", "base": "https://api.anthropic.com",
     "hint": r"anthropic", "key": r"sk-ant-[\w-]{20,}", "color": "#c2410c", "abbr": "CL"},
    {"id": "minimax", "name": "MiniMax 配音", "kind": "minimax", "base": "https://api.minimax.cn",
     "hint": r"minimax", "key": r"eyJ[\w-]+\.[\w-]+\.[\w-]+", "color": "#db2777", "abbr": "MM"},
    {"id": "custom", "name": "其他兼容接口", "kind": "openai", "base": "", "hint": "", "color": "#475569", "abbr": "API"},
)
PRESET_BY_ID = {item["id"]: item for item in PRESETS}
# Plain "sk-" keys: which presets to try, in order, when nothing else in the paste names the service.
SHARED_KEY_PRESETS = ("deepseek", "qwen", "kimi", "siliconflow", "openai")
# Key formats that point at one service but are also issued by another: (format, likely service, also possible).
# The likely one is chosen and asked for its model list; only when it refuses the key does the page offer the others,
# and only the one the person then picks is sent the key.
LIKELY_KEYS = (
    (r"sk-[0-9a-f]{32}", "deepseek", ("qwen",)),                               # DeepSeek; 通义千问 uses the same form
    (r"sk-[A-Za-z0-9]{20}T3BlbkFJ[A-Za-z0-9]{20}", "openai", ()),              # OpenAI's older keys
    (r"sk-[A-Za-z0-9]{48}", "kimi", ("openai",)),                               # Moonshot (Kimi)
)

BUILTIN_PROVIDERS = (
    {"id": "codex", "name": "Codex", "kind": "codex_cli", "enabled": True, "caps": ["see", "write", "cover"],
     "note": "用这台电脑上登录的 Codex CLI，不需要密钥"},
    {"id": "claude", "name": "Claude Code", "kind": "claude_cli", "enabled": False, "caps": ["see", "write", "cover"],
     "note": "用这台电脑上登录的 Claude Code，不需要密钥"},
    {"id": "minimax", "name": "MiniMax 配音", "kind": "minimax", "enabled": True, "caps": ["voice"],
     "base": "https://api.minimax.cn", "models": ["speech-2.8-hd"], "model": "speech-2.8-hd",
     "voice": "Chinese (Mandarin)_Reliable_Executive", "note": "沉稳高管音色，需要 API Key"},
    {"id": "edge", "name": "Edge 在线语音", "kind": "edge", "enabled": True, "caps": ["voice"],
     "voice": "zh-CN-YunyangNeural", "note": "免费，需要联网"},
    {"id": "windows", "name": "Windows 语音", "kind": "windows", "enabled": True, "caps": ["voice"],
     "note": "不联网也能用，只在 Windows 上可用"},
)
DEFAULT_ROUTES = {"see": ["codex", "claude"], "video": ["", ""], "write": ["codex", "claude"],
                  "voice": ["minimax", "edge"], "asr": ["", ""], "cover": ["codex", "claude"]}

# Field types the module drawer can render: bool, int, number, text, textarea, select, path, link.
# "planned" marks a setting the pipeline does not read yet; the console shows it disabled with a note.
MODULE_GROUPS = ("拍摄前", "生成", "发布", "交付", "专业")
MODULES = (
    {"id": "shot_list", "group": "拍摄前", "name": "拍摄清单", "icon": "list-checks", "needs": ["write"], "default": True,
     "desc": "按主题列出要拍的画面，每条写拍什么、景别、至少几秒、怎么拍。",
     "fields": [
         {"key": "min_items", "label": "最少条数", "type": "int", "min": 3, "max": 10, "default": 5},
         {"key": "max_items", "label": "最多条数", "type": "int", "min": 3, "max": 12, "default": 7},
         {"key": "min_seconds", "label": "每条最少秒数", "type": "int", "min": 1, "max": 20, "default": 3, "unit": "秒"},
         {"key": "max_seconds", "label": "每条最多秒数", "type": "int", "min": 2, "max": 30, "default": 8, "unit": "秒"},
         {"key": "require_result", "label": "必须有结果画面", "type": "bool", "default": True},
         {"key": "tips", "label": "拍摄要求（每行一条，复制清单时附在后面）", "type": "textarea",
          "default": "\n".join(("手机竖着拍，镜头擦干净，光线够亮。", "每条拍完多停 2 秒再结束，手尽量稳，不用说话。",
                                "同一个动作只拍一条最清楚的，不同步骤分开拍。"))},
     ]},
    {"id": "benchmark", "group": "拍摄前", "name": "对标拆解", "icon": "scan-search", "needs": ["see"], "default": True,
     "desc": "上传对标视频，拆出结构、文案、镜头和节奏，逆推写法，存成模板或直接生成拍摄清单。配了「看整段视频」时连声音一起看。",
     "fields": [
         {"key": "similarity_alert", "label": "旁白和对标原话相似度提醒线", "type": "int", "min": 10, "max": 90, "default": 40, "unit": "%",
          "note": "生成的旁白超过这条线会退回重写，成片页显示实际相似度。"},
         {"key": "link_parse", "label": "粘贴平台链接自动下载", "type": "bool", "default": True,
          "note": "需要「运行环境」里的链接下载组件。平台常改版或要求登录，下载不了时改为上传文件或录屏。"},
         {"key": "cookies_browser", "label": "下载时用哪个浏览器的登录状态", "type": "select", "default": "",
          "options": [["", "不用（只下载公开视频）"], ["edge", "Edge"], ["chrome", "Chrome"], ["firefox", "Firefox"]],
          "note": "抖音等平台常要求登录后才能下载。选一个这台电脑上已登录该平台的浏览器；只在本机读取，不会上传。"},
         {"key": "keep_days", "label": "对标原片保留", "type": "int", "min": 1, "max": 365, "default": 30, "unit": "天",
          "note": "到期只删工作台复制的原片，拆解结果和截图保留。"},
     ]},
    {"id": "understand", "group": "生成", "name": "素材理解与选片", "icon": "scan-eye", "needs": ["see"], "default": True, "locked": True,
     "desc": "逐秒看素材，找动作和结果，开场用核心动作，跳过无关素材。一键成片必需，不能关闭。",
     "fields": [
         {"key": "max_samples", "label": "每段素材最多抽帧", "type": "int", "min": 6, "max": 48, "default": 24, "unit": "帧"},
         {"key": "max_shot_seconds", "label": "单个镜头最长", "type": "number", "min": 2, "max": 15, "default": 6, "unit": "秒"},
         {"key": "opening_lead_ms", "label": "开场提前量", "type": "int", "min": 0, "max": 2000, "default": 300, "unit": "毫秒"},
         {"key": "target_seconds", "label": "成片目标最短", "type": "int", "min": 8, "max": 60, "default": 20, "unit": "秒"},
         {"key": "max_seconds", "label": "成片最长", "type": "int", "min": 10, "max": 120, "default": 30, "unit": "秒"},
     ]},
    {"id": "coverage", "group": "生成", "name": "清单核对", "icon": "clipboard-check", "needs": ["see"], "default": True,
     "desc": "按拍到、不够清楚、没拍到三档核对拍摄清单，列出补拍。",
     "fields": [{"key": "unclear_in_reshoot", "label": "不够清楚的条目也进补拍清单", "type": "bool", "default": True,
                 "note": "关掉后，拍到但不够清楚的条目只在清单核对里显示，不算要补拍。"}]},
    {"id": "voice", "group": "生成", "name": "配音", "icon": "audio-lines", "needs": ["voice"], "default": True, "locked": True,
     "desc": "按句合成旁白，没改的句子沿用。用哪家服务在「模型与服务」里选。",
     "fields": [{"key": "speed", "label": "语速", "type": "number", "min": 0.5, "max": 2, "default": 1.0, "unit": "倍",
                 "note": "1 是正常语速，1.2 快一些，0.8 慢一些。Edge、MiniMax 和 Windows 语音都按这个读；改了以后旁白会重新合成。"}]},
    {"id": "subtitle", "group": "生成", "name": "字幕", "icon": "captions", "needs": [], "default": True,
     "desc": "把字幕烧进视频，位置按发布平台的安全区放。",
     "fields": [
         {"key": "font", "label": "字体", "type": "text", "default": "Microsoft YaHei"},
         {"key": "size", "label": "字号（1080×1920 画布）", "type": "int", "min": 36, "max": 120, "default": publish.CAPTION_SIZE},
         {"key": "outline", "label": "描边粗细", "type": "int", "min": 0, "max": 10, "default": 4, "unit": "像素"},
     ]},
    {"id": "bgm", "group": "生成", "name": "背景音乐", "icon": "music", "needs": [], "default": False,
     "desc": "从门店自己的曲库文件夹给成片配乐（mp3、m4a、wav 等），每条视频默认按主题选一首，也可以在「看成片」里换或不加。音乐压在旁白下面，开头淡入、结尾淡出，剪映草稿里是单独一条音乐轨。",
     "fields": [{"key": "folder", "label": "曲库文件夹", "type": "path", "default": "",
                 "note": "只放有版权或可商用的音乐。"},
                {"key": "duck", "label": "音乐音量（压在旁白下）", "type": "int", "min": 0, "max": 100, "default": 20, "unit": "%",
                 "note": "20% 左右听得到又不抢旁白。"}]},
    {"id": "cover", "group": "发布", "name": "封面", "icon": "image", "needs": ["cover"], "default": True,
     "desc": "挑封面画面，写封面标题，按平台出 9:16 和 3:4。",
     "fields": [{"key": "min_chars", "label": "标题最少字数", "type": "int", "min": 2, "max": 20, "default": 4},
                {"key": "max_chars", "label": "标题最多字数", "type": "int", "min": 4, "max": 30, "default": 12}]},
    {"id": "copy", "group": "发布", "name": "多平台文案", "icon": "message-square-text", "needs": ["write"], "default": True,
     "desc": "按平台写标题、正文和话题，用门店自己的口吻，没拍到的不写。",
     "fields": [{"key": "use_brand", "label": "带入「品牌与门店」资料", "type": "bool", "default": True,
                 "note": "写文案时带上默认门店的名称、地址、卖点和口吻。"}]},
    {"id": "wording", "group": "发布", "name": "违规词检查", "icon": "shield-alert", "needs": [], "default": True,
     "desc": "旁白、封面和文案对照违规词库提醒。规则在「违规词库」里改。",
     "fields": [{"key": "mode", "label": "发现疑似违规时", "type": "select", "default": "warn",
                 "options": [["warn", "导出前提醒，不拦截"], ["block", "不改不让导出"]],
                 "note": "选「不改不让导出」时，导出发布包、上传飞书和 Google Drive 都会被拦下，直到改掉这些说法重新生成。"}]},
    {"id": "export", "group": "交付", "name": "本地导出", "icon": "folder-down", "needs": [], "default": True, "locked": True,
     "desc": "导出 MP4、两张封面和发布文案到文件夹。",
     "fields": [{"key": "folder", "label": "默认导出位置", "type": "path", "default": ""},
                {"key": "pattern", "label": "文件夹命名", "type": "text", "default": "{标题}-发布包",
                 "note": "可以用 {标题} {日期} {时长}，例如 {日期}-{标题}。"}]},
    {"id": "feishu", "group": "交付", "name": "飞书交付", "icon": "send", "needs": [], "default": True,
     "desc": "用本机已登录的飞书命令行工具，把成片上传到飞书云空间文件夹。",
     "fields": [
         {"key": "folder", "label": "目标文件夹链接", "type": "link", "default": "", "placeholder": "https://xxx.feishu.cn/drive/folder/…"},
         {"key": "bitable_url", "label": "回写多维表格（链接，不填就不写）", "type": "link", "default": "",
          "placeholder": "https://xxx.feishu.cn/base/…?table=tbl…",
          "note": "每交付一条加一行。只写表里已有的列：标题、飞书链接、时长、交付时间、门店、旁白、版本、补拍建议、状态。机器人要有这张表的编辑权限。"},
         {"key": "notify_chat", "label": "交付后通知群（群名或群 ID，不填就不发）", "type": "text", "default": "",
          "note": "先把工作台的飞书机器人拉进群。发一条带成片链接的消息，同一个文件只发一次。"},
     ]},
    {"id": "gdrive", "group": "交付", "name": "Google Drive", "icon": "cloud-upload", "needs": [], "default": False,
     "desc": "用 rclone 把成片上传到 Google Drive 文件夹。先在「运行环境」装 rclone 并登录一次 Google 账号。不改文件夹的共享设置。",
     "fields": [{"key": "folder", "label": "目标文件夹链接", "type": "link", "default": "",
                 "placeholder": "https://drive.google.com/drive/folders/…"}]},
    {"id": "jianying", "group": "专业", "name": "剪映草稿", "icon": "scissors", "needs": [], "default": True,
     "desc": "把成片生成可编辑的剪映三轨草稿（画面、字幕、旁白），在剪映里精修；精修导出的版本可以直接交付。在视频的「发出去」里用。",
     "fields": [{"key": "draft_root", "label": "剪映草稿目录", "type": "path", "default": ""}]},
    {"id": "batch", "group": "专业", "name": "批量交付", "icon": "layers", "needs": [], "default": True,
     "desc": "在「视频项目」里勾选多条，一次导出发布包、上传飞书或 Google Drive，一条失败不影响其他。", "fields": []},
    {"id": "factcheck", "group": "专业", "name": "文案池与依据核对", "icon": "book-check", "needs": ["write"], "default": True,
     "desc": "在「文案库」里按产品资料逐句核对文案依据，审核通过的稿件直接做成视频，依据跟着每句进审片和定稿。", "fields": []},
)
MODULE_BY_ID = {item["id"]: item for item in MODULES}

SAFE = {"top": publish.SAFE_TOP, "side": publish.SAFE_SIDE, "bottom": publish.CAPTION_BOTTOM}
# Limits follow what the copywriter prompt already asks for (publish.PLATFORM_STYLE).
DEFAULT_PLATFORMS = (
    {"name": "抖音", "enabled": True, "cover": "9:16", "title_max": 30, "tags_max": 5, "body": False, **SAFE},
    {"name": "快手", "enabled": True, "cover": "9:16", "title_max": 30, "tags_max": 5, "body": False, **SAFE},
    {"name": "视频号", "enabled": True, "cover": "3:4", "title_max": 30, "tags_max": 4, "body": False, **SAFE},
    {"name": "小红书", "enabled": True, "cover": "3:4", "title_max": 20, "tags_max": 8, "body": True, **SAFE},
    {"name": "B站", "enabled": True, "cover": "9:16", "title_max": 40, "tags_max": 8, "body": True, **SAFE},
)
for platform in DEFAULT_PLATFORMS:
    platform["tone"] = publish.PLATFORM_STYLE.get(platform["name"], "")

BUILTIN_RULES = tuple({"id": f"builtin-{index}", "pattern": pattern, "reason": reason, "enabled": True, "builtin": True}
                      for index, (pattern, reason) in enumerate(wording.RULES))

INDUSTRIES = ("美发 / 理发", "美甲 / 美睫", "餐饮", "茶饮 / 咖啡", "服装 / 裁缝", "家电 / 维修", "汽车服务", "教育培训", "其他")
VOICES = (("owner", "门店老板第一人称"), ("staff", "店员第一人称"), ("third", "第三人称介绍"))
