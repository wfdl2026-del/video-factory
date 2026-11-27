"""文案库: product facts with their sources, scripts written from them, and a sentence-by-sentence evidence check.

The old workbench kept this per project (业务资料与文案池). A store sells the same products in many videos, so here the
facts live once per product and every video can use them:

- 资料: what the product is, what customers worry about, and 卖点 with the fact that supports each one and where it
  comes from (a link, a file and page, a record number).
- 稿件: scripts with their status (候选, 退回待改, 审核通过). The model can draft candidates from the facts; every
  claim must cite a fact (E01…), and a script is approved only after a check found no unsupported sentence.
- 做视频: an approved script becomes a video whose lines stay word for word; the evidence travels with each line into
  审片 and the 定稿 record. When the facts change later, the approval no longer counts and the script is checked again.
"""

from copy import deepcopy
import json
import threading
import time
import uuid

from .. import copy_pool as pool, pipeline as p
from . import studio

LOCK = threading.Lock()
STATES = {"candidate": "候选", "returned": "退回待改", "approved": "审核通过"}


def path():
    return p.STATE / "copybook.json"


def load():
    """The library, with the per-project 业务资料 and 文案池 of the old workbench brought in once."""
    with LOCK:
        if path().is_file():
            return json.loads(path().read_text(encoding="utf-8"))
        data = {"products": []}
        for record in studio.library().entries.values():
            if not record.get("business") and not record.get("copy_pool"):
                continue
            business = pool.business_data(record)
            data["products"].append({"id": uuid.uuid4().hex[:10], "name": (record.get("title") or "产品")[:30],
                                     "product": business["product"], "concerns": business["concerns"],
                                     "evidence": business["evidence"], "next_source": business["next_source"],
                                     "scripts": deepcopy(record.get("copy_pool", [])), "created": time.time(),
                                     "from_project": True})
        p.atomic_json(path(), data)
        return data


def save(data):
    with LOCK:
        p.atomic_json(path(), data)


def change(work):
    """work(data) on the latest file, then saved; returns what work returned."""
    data = load()
    out = work(data)
    save(data)
    return out


def find(data, identifier):
    for product in data["products"]:
        if product["id"] == identifier:
            return product
    raise ValueError("没有这份产品资料。")


def business(product):
    return {key: deepcopy(product[key]) for key in ("product", "concerns", "evidence", "next_source")}


def clean(value, limit, label):
    value = str(value or "").strip()
    if len(value) > limit:
        raise ValueError(f"{label}最多 {limit} 字。")
    return value


# ---------- reading ----------
def summary(product):
    scripts = product.get("scripts", [])
    return {"id": product["id"], "name": product["name"], "facts": len(product["evidence"]),
            "scripts": len(scripts), "approved": sum(item["status"] == "approved" and current(product, item) for item in scripts)}


def current(product, script):
    return pool.review_current(script.get("review"), business(product), script["lines"])


def view(identifier):
    product = find(load(), identifier)
    out = deepcopy(product)
    for script in out["scripts"]:
        script["current"] = current(product, script)
        script["state"] = STATES[script["status"]] + ("" if script["current"] or script["status"] != "approved" else " · 资料已变，需重新核对")
        script["text"] = pool.format_lines(script["lines"])
    out["scripts"] = list(reversed(out["scripts"]))
    return out


def listing():
    return [summary(product) for product in load()["products"]]


def approved():
    """Every script that can go into a video now, for the picker in a video's first step."""
    out = []
    for product in load()["products"]:
        for script in reversed(product.get("scripts", [])):
            if script["status"] == "approved" and current(product, script):
                out.append({"product": product["id"], "product_name": product["name"], "script": script["id"],
                            "title": script["title"], "lines": [line["text"] for line in script["lines"]],
                            "saved_at": script.get("saved_at", "")})
    return out


# ---------- editing ----------
def create(name):
    name = " ".join(str(name or "").split())[:30] or "新产品"
    product = {"id": uuid.uuid4().hex[:10], "name": name, "product": "", "concerns": "", "evidence": [], "next_source": 1,
               "scripts": [], "created": time.time()}
    change(lambda data: data["products"].append(product))
    return product["id"]


def edit(identifier, values):
    def work(data):
        product = find(data, identifier)
        if "name" in values:
            product["name"] = " ".join(str(values["name"]).split())[:30] or product["name"]
        for key, limit, label in (("product", 600, "产品信息"), ("concerns", 600, "客户顾虑")):
            if key in values:
                product[key] = clean(values[key], limit, label)
    change(work)


def delete(identifier):
    def work(data):
        find(data, identifier)
        data["products"] = [item for item in data["products"] if item["id"] != identifier]
    change(work)


def save_fact(identifier, fact_id, fields):
    entry = {key: clean(fields.get(key), limit, label) for key, limit, label in
             (("point", 40, "卖点"), ("fact", 300, "事实"), ("source", 500, "出处"), ("locator", 120, "出处位置"))}
    if not entry["point"]:
        raise ValueError("请填写卖点名称。")

    def work(data):
        product = find(data, identifier)
        if not fact_id:
            new = f"E{product['next_source']:02}"
            product["next_source"] += 1
            product["evidence"].append({"id": new, **entry})
            return new
        for item in product["evidence"]:
            if item["id"] == fact_id:
                item.update(entry)
                return fact_id
        raise ValueError("没有这条依据。")
    return change(work)


def delete_fact(identifier, fact_id):
    def work(data):
        product = find(data, identifier)
        product["evidence"] = [item for item in product["evidence"] if item["id"] != fact_id]
    change(work)


# ---------- model work (jobs) ----------
def generate(settings, identifier, job):
    product = find(load(), identifier)
    facts = business(product)
    with studio.running(settings, job) as router:
        job.progress("正在根据资料写候选稿…", 20)
        candidates = pool.generate(router, facts)
        services = router.summary()
    records = [pool.version(item["title"], item["lines"], "candidate", facts) for item in candidates]
    change(lambda data: find(data, identifier)["scripts"].extend(records))
    return {"count": len(records), "services": services}


def review(settings, identifier, text, job):
    product = find(load(), identifier)
    lines = pool.parse_lines(text)
    facts = business(product)
    with studio.running(settings, job) as router:
        job.progress("正在逐句核对依据…", 20)
        report = pool.review(router, facts, lines)
    change(lambda data: find(data, identifier).__setitem__("last_review", {"lines": lines, "report": report}))
    bad = sum(item["verdict"] == "unsupported" for item in report["results"])
    return {"report": report, "unsupported": bad}


def save_script(identifier, title, text, status, parent=None):
    if status not in STATES:
        raise ValueError("稿件状态不对。")
    lines = pool.parse_lines(text)

    def work(data):
        product = find(data, identifier)
        last = product.get("last_review") or {}
        report = last.get("report") if last.get("lines") == lines else None
        record = pool.version(title, lines, status, business(product), report, parent or None)
        product["scripts"].append(record)
        return record["id"]
    return change(work)


def delete_script(identifier, script_id):
    def work(data):
        product = find(data, identifier)
        product["scripts"] = [item for item in product["scripts"] if item["id"] != script_id]
    change(work)


# ---------- into a video ----------
def script_for_video(product, script):
    """The lines of an approved script, each with the verdict and the facts it was checked against."""
    if script["status"] != "approved" or not current(product, script):
        raise ValueError("只能用依据仍然有效的审核通过稿。资料改过时，先重新核对并保存审核稿。")
    lines = []
    for line, result in zip(script["lines"], script["review"]["results"], strict=True):
        lines.append({"text": line["text"], "review": {"id": script["id"], "title": script["title"], "verdict": result["verdict"],
                                                        "reason": result["reason"],
                                                        "evidence": [script["evidence"][ref] for ref in line["refs"] if ref in script["evidence"]]}})
    return {"title": script["title"], "lines": lines, "source": {"product": product["id"], "script": script["id"]}}


def use(identifier, script_id, project_id=""):
    """A new video (or the given one) that reads this approved script."""
    product = find(load(), identifier)
    script = next((item for item in product["scripts"] if item["id"] == script_id), None)
    if not script:
        raise ValueError("没有这份稿件。")
    chosen = script_for_video(product, script)
    if not project_id:
        project_id = studio.create(chosen["title"])

    def update(record):
        record.update(mode="script", script=chosen)
        if not record.get("quick_topic"):
            record["quick_topic"] = f"{product['name']}：{chosen['title']}"[:240]
    studio.change(project_id, update)
    return project_id


def records_for(record):
    """The script versions a video's lines came from, for its 定稿 record."""
    wanted = {line["review"]["id"] for line in (record.get("script") or {}).get("lines", []) if line.get("review")}
    if not wanted:
        return []
    return [deepcopy(script) for product in load()["products"] for script in product["scripts"] if script["id"] in wanted]
