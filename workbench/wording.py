"""Flag wording that ad rules and the platforms commonly reject, before an employee publishes.

The list covers the absolute and guarantee claims the 广告法 names and the medical or safety promises
platforms restrict. It is a reminder for a person to rewrite, not a legal review: a flagged phrase may
be fine in context ("最后一步"), and a clean result does not make every claim true.
"""

import re


RULES = (
    (r"最(?!后|近|终|初|里|下|上|前|末)[一-鿿]?", "“最”字级的比较说法"),
    (r"第一(?![步次个段件天遍下口眼句条步骤])", "“第一”类排名说法"),
    (r"(?:唯一|独家|首家|首选|首个|首款|全网首|全国首|全球首)", "唯一或首创类说法"),
    (r"(?:国家级|世界级|全球级|宇宙级|顶级|极致|极品|王牌|至尊|巅峰|殿堂级)", "等级拔高的说法"),
    (r"(?:销量冠军|销冠|冠军|领导品牌|领先品牌|遥遥领先|无人能及|史无前例|前无古人)", "排名或领先类说法"),
    (r"(?:绝对|百分之百|100\s*%|百分百|万能|永久|终身|零风险|无风险|保证|包治|(?<![打封])包好(?![了的后再就一两几这那个束件盒袋份花饺粽包]))", "绝对化或保证类说法"),
    (r"(?:根治|治愈|药到病除|特效|疗效|无副作用|无毒|零添加|纯天然)", "医疗或安全承诺"),
    (r"(?:全网最低|最低价|史上最低|价格最低|亏本|跳楼价|清仓价|骨折价)", "价格承诺类说法"),
    (r"(?:点击领取|限时秒杀|仅剩\d+|最后\d+[个件台份]|错过再等)", "诱导和紧迫类说法"),
)
PATTERNS = [(re.compile(pattern), reason) for pattern, reason in RULES]


def patterns():
    """Built-in rules, or the rules the console's 违规词库 settings chose for the running job."""
    from . import options
    rules = options.get().wording_rules
    if rules is None:
        return PATTERNS
    return [(re.compile(pattern), reason) for pattern, reason in rules]


def check(text):
    """Flagged phrases in one piece of text, each as (phrase, reason), in reading order."""
    found = []
    for pattern, reason in patterns():
        for match in pattern.finditer(text or ""):
            found.append((match.start(), match.group(0), reason))
    seen = set()
    result = []
    for start, phrase, reason in sorted(found):
        if any(start < end and begin < start + len(phrase) for begin, end in seen):
            continue
        seen.add((start, start + len(phrase)))
        result.append((phrase, reason))
    return result


def check_all(items):
    """items: (where, text) pairs. Returns readable warnings such as “第 2 句旁白：“最好”（“最”字级的比较说法）”."""
    warnings = []
    for where, text in items:
        for phrase, reason in check(text):
            warnings.append(f"{where}：“{phrase}”（{reason}）")
    return warnings
