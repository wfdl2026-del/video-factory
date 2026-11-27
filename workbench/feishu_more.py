"""After a video reaches Feishu: a row in a 多维表格 and a message in a group chat (飞书交付 module).

Both go through the same 飞书 CLI bot as the upload, and both are extras: when one fails, the upload still counts
and the page says what did not go through. Each is done once per delivered file, so a reused receipt does not add a
second row or a second message.

The 多维表格 row only fills columns the table already has, matched by common names (标题, 飞书链接, 时长, 交付时间,
门店, 旁白, 版本, 补拍建议, 状态), with a value that suits the column's type. A table without any of them gets a
clear message naming the columns to add, instead of an API error.
"""

import json
import re
import time
from urllib.parse import parse_qs, urlsplit

from . import delivery

# Column names a store is likely to use, per value the workbench can fill.
COLUMNS = {
    "title": ("标题", "视频标题", "名称", "视频名称"),
    "link": ("飞书链接", "链接", "成片链接", "视频链接", "文件链接"),
    "duration": ("时长", "时长（秒）", "时长(秒)", "秒数"),
    "time": ("交付时间", "上传时间", "日期", "交付日期"),
    "shop": ("门店", "店铺"),
    "lines": ("旁白", "文案", "旁白文案"),
    "version": ("版本", "交付版本"),
    "missing": ("补拍建议", "补拍"),
    "status": ("状态", "交付状态"),
}
TEXT, NUMBER, SELECT, DATETIME, URL = 1, 2, 3, 5, 15


def bitable_target(link):
    """(app_token, table_id) from a 多维表格 link: https://xxx.feishu.cn/base/<app>?table=<tbl>…"""
    url = urlsplit(str(link or "").strip())
    host = url.hostname or ""
    match = re.search(r"/base/([A-Za-z0-9]{10,})", url.path)
    table = (parse_qs(url.query).get("table") or [""])[0]
    if url.scheme != "https" or not host.endswith(("feishu.cn", "larksuite.com")) or not match:
        if "/wiki/" in url.path:
            raise ValueError("这是知识库里的多维表格链接。请打开多维表格，点右上角「分享」复制 /base/ 开头的链接。")
        raise ValueError("请填多维表格的链接（https://xxx.feishu.cn/base/…?table=…）。")
    if not re.fullmatch(r"tbl[A-Za-z0-9]{6,}", table):
        raise ValueError("链接里没有数据表编号。请在要写入的那张表里复制链接，链接里要带 ?table=tbl…。")
    return match[1], table


def row_values(info):
    """The values the workbench can write: info has title, url, name, duration, shop, lines, version, missing."""
    return {"title": info["title"], "link": (info.get("url", ""), info.get("name", "")), "duration": info.get("duration"),
            "time": int(time.time() * 1000), "shop": info.get("shop", ""), "lines": "\n".join(info.get("lines", [])),
            "version": info.get("version", ""), "missing": info.get("missing", ""), "status": "已交付"}


def cell(kind, key, value):
    """A value in the shape the column type takes, or None to leave the column alone."""
    if key == "link":
        url, name = value
        if not url:
            return None
        return {"link": url, "text": name or url} if kind == URL else url if kind == TEXT else None
    if key == "duration":
        if value is None:
            return None
        return round(float(value), 1) if kind == NUMBER else f"{float(value):.1f} 秒" if kind == TEXT else None
    if key == "time":
        return value if kind == DATETIME else time.strftime("%Y-%m-%d %H:%M", time.localtime(value / 1000)) if kind == TEXT else None
    if kind in (TEXT, SELECT) and value:
        return str(value)[:2000]
    return None


def fill(fields, values):
    """{column name: value} for the table's own columns. fields: [{"field_name", "type"}]."""
    by_name = {item["field_name"].strip(): item["type"] for item in fields}
    out = {}
    for key, names in COLUMNS.items():
        name = next((name for name in names if name in by_name), None)
        if name is None:
            continue
        value = cell(by_name[name], key, values[key])
        if value is not None:
            out[name] = value
    return out


def add_row(binary, cwd, link, info):
    app, table = bitable_target(link)
    base = f"/open-apis/bitable/v1/apps/{app}/tables/{table}"
    data = delivery.lark_run(binary, cwd, "api", "GET", base + "/fields", "--params", json.dumps({"page_size": 100}))
    fields = data.get("items") or []
    row = fill(fields, row_values(info))
    if not row:
        raise ValueError("多维表格里没有能写的列。请加几列：标题、飞书链接、时长、交付时间（列名照写即可）。")
    created = delivery.lark_run(binary, cwd, "api", "POST", base + "/records", "--data",
                                json.dumps({"fields": row}, ensure_ascii=False))
    record = (created.get("record") or {}).get("record_id", "")
    return {"app": app, "table": table, "record_id": record, "columns": sorted(row)}


def chat_id(binary, cwd, target):
    """A group's chat ID from what the person typed: the ID itself (oc_…), or the group's exact name among the groups
    the bot is in."""
    target = str(target or "").strip()
    if re.fullmatch(r"oc_[A-Za-z0-9]{10,}", target):
        return target
    data = delivery.lark_run(binary, cwd, "api", "GET", "/open-apis/im/v1/chats", "--params", json.dumps({"page_size": 100}))
    matches = [item["chat_id"] for item in data.get("items") or [] if item.get("name", "").strip() == target]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise ValueError(f"机器人所在的群里没有叫「{target}」的群。先把工作台的飞书机器人拉进群，或直接填群 ID（oc_ 开头）。")
    raise ValueError(f"有 {len(matches)} 个群都叫「{target}」，请改填群 ID（oc_ 开头）。")


def message(info):
    lines = [f"新视频已交付：{info['title']}（{float(info.get('duration') or 0):.1f} 秒，{info.get('version', '')}）"]
    if info.get("url"):
        lines.append(info["url"])
    if info.get("missing"):
        lines.append("补拍建议：" + info["missing"][:200])
    return "\n".join(lines)


def notify(binary, cwd, target, info, key):
    chat = chat_id(binary, cwd, target)
    delivery.lark_run(binary, cwd, "im", "+messages-send", "--chat-id", chat, "--text", message(info),
                      "--idempotency-key", f"vf-{key}"[:50])
    return chat


def after_upload(cwd, receipt, info, *, bitable="", chat=""):
    """Do the extras the module asks for that this file has not had yet. Returns (receipt, notes for the page)."""
    if not bitable and not chat:
        return receipt, []
    binary = delivery.lark_binary()
    notes, receipt = [], dict(receipt)
    info = {**info, "url": receipt.get("url", ""), "name": receipt.get("name", "")}
    if bitable:
        try:
            target = bitable_target(bitable)
            done = receipt.get("bitable") or {}
            if (done.get("app"), done.get("table")) != target:
                receipt["bitable"] = add_row(binary, cwd, bitable, info)
                notes.append("已写进多维表格：" + "、".join(receipt["bitable"]["columns"]))
            else:
                notes.append("多维表格里已经有这一条")
        except ValueError as error:
            notes.append("多维表格没写进去：" + str(error).splitlines()[0])
    if chat:
        try:
            sent = receipt.get("notified") or []
            key = f"{receipt.get('sha256', '')[:12]}-{re.sub(r'[^A-Za-z0-9]', '', chat)[-12:]}"
            if key not in sent:
                notify(binary, cwd, chat, info, key)
                receipt["notified"] = [*sent, key]
                notes.append("已通知群")
            else:
                notes.append("这个群已经通知过")
        except ValueError as error:
            notes.append("群通知没发出去：" + str(error).splitlines()[0])
    return receipt, notes
