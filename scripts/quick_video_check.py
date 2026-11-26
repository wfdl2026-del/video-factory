"""Run the home-screen one-click video without the Windows UI, for acceptance runs on any machine.

    python scripts/quick_video_check.py "一句主题" clip1.mp4 clip2.mp4 ...

Uses the same quick_video.make() as the 生成视频 button. Set VIDEO_WORKBENCH_HOME to keep the run's data
apart from a real workspace, VIDEO_WORKBENCH_AI=claude to use Claude Code instead of Codex, and
--voice edge|windows|minimax to pick the narration voice. Prints the plan with source time ranges and
writes a contact sheet of the finished video next to it.

    --shot-list            write the 拍摄清单 for the topic first, as 「还没拍？先出拍摄清单」 does, and check
                           the footage against it while generating
    --line 2=新的旁白       after generating, change sentence 2 and regenerate as 「逐句修改」 does
    --shot 3=C07  --drop 4  switch sentence 3 to segment C07, remove sentence 4 (same regeneration)
    --export DIR           write the 发布包 (MP4, two covers, per-platform copy) into DIR
    --from RUN_FOLDER      skip generating and start from an earlier run's 一键成片.json (for edit checks)
"""

import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from workbench import pipeline as p, publish, quick_video, shot_labels, shot_list  # noqa: E402


def contact_sheet(video, seconds, target):
    """Two frames per second of the finished video, each stamped with its time."""
    from PIL import Image, ImageDraw, ImageFont

    with TemporaryDirectory() as scratch:
        p.run("ffmpeg", "-v", "error", "-y", "-i", video, "-vf", "fps=2,scale=180:-2", "-q:v", 3,
              Path(scratch) / "%03d.jpg", timeout=120)
        frames = sorted(Path(scratch).glob("*.jpg"))
        with Image.open(frames[0]) as first:
            width, height = first.size
        columns = 10
        sheet = Image.new("RGB", (columns * width, -(-len(frames) // columns) * height), "black")
        draw = ImageDraw.Draw(sheet)
        font = ImageFont.load_default(size=18)
        for index, frame in enumerate(frames):
            x, y = index % columns * width, index // columns * height
            with Image.open(frame) as picture:
                sheet.paste(picture, (x, y))
            draw.text((x + 4, y + 4), f"{index / 2:.1f}s", fill="yellow", font=font, stroke_width=2, stroke_fill="black")
        sheet.save(target, quality=88)


def show(result, prepared):
    folder = Path(result["video"]).parent
    record = json.loads((folder / "一键成片.json").read_text(encoding="utf-8"))
    print(f"\n{result['title']} · {result['duration']:.2f} 秒 · {result['voice']}")
    print(f"成片：{result['video']}")
    for number, (beat, cut) in enumerate(zip(record["beats"], prepared["cuts"]), 1):
        where = (f"[{beat['phase']}·{beat['action']}] {beat['source']} {beat['cut_start_ms'] / 1000:.1f}–"
                 f"{beat['cut_end_ms'] / 1000:.1f}s (最清楚 {beat['key_ms'] / 1000:.1f}s)" if "phase" in beat
                 else f"{beat['shot']} {cut.asset.get('name', '')}")
        print(f"{number}. {where} → 成片 {cut.start / p.FPS:.2f}–{cut.end / p.FPS:.2f}s"
              f"{f'，末帧定格 {cut.freeze / p.FPS:.2f}s' if cut.freeze else ''}")
        print(f"   旁白：{beat['line']}\n   依据：{beat['evidence']}")
    print(f"补拍提示：{result['missing'] or '无'}")
    for item in result.get("checklist") or []:
        print(f"清单 {item['number']}【{item['role']}】{item['what']} → {shot_list.status(item)} {item['shot']} {item['note']}")
    if result.get("checklist"):
        print(shot_list.summary(result["checklist"]))
    copy = result.get("publish")
    if copy:
        print(f"封面标题：{copy['cover_title']}")
        for name, item in copy["platforms"].items():
            print(f"【{name}】" + publish.platform_text(name, item).replace("\n\n", " ｜ "))
    else:
        print(result.get("publish_error"))
    print("疑似违规：" + ("；".join(result["wording"]) or "无"))
    sheet = folder / "看片联络表.jpg"
    contact_sheet(result["video"], result["duration"], sheet)
    print(f"联络表：{sheet}")


def show_selection(selection):
    """Every segment per clip and what became of it, then each try and why it was sent back."""
    if not selection:
        return
    print("\n—— 选片记录 ——")
    for source in selection["sources"]:
        print(f"[{source['name']}]" + ("" if source["shots"] else " 没有切出能用的片段"))
        for row in source["shots"]:
            print(f"  {row['id'] or '--'} {row['start_ms'] / 1000:.1f}–{row['end_ms'] / 1000:.1f}s {row['phase']}·{row['action']}"
                  f"（{row['subject']}，{row['picture'] or '-'}）→ {row['status']}：{row['why']}")
    for number, attempt in enumerate(selection["attempts"], 1):
        print(f"第 {number} 版 {' → '.join(attempt['shots']) or '空'}  step={attempt['steps']}  "
              f"最终结果={attempt['finals']}  物品={attempt.get('items')}  主题步骤={attempt.get('topic_steps')}  "
              f"无关={attempt['unrelated']}")
        print(f"   {attempt['problem'] or '通过'}")


def pair(value):
    number, _, text = value.partition("=")
    if not number.isdecimal() or not text:
        raise argparse.ArgumentTypeError("写成 序号=内容，例如 2=新的旁白")
    return int(number), text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("topic")
    parser.add_argument("clips", nargs="+")
    parser.add_argument("--voice", default=p.fallback_voice(), choices=tuple(p.VOICE_OPTIONS))
    parser.add_argument("--shot-list", action="store_true")
    parser.add_argument("--line", type=pair, action="append", default=[])
    parser.add_argument("--shot", type=pair, action="append", default=[])
    parser.add_argument("--drop", type=int, action="append", default=[])
    parser.add_argument("--export")
    parser.add_argument("--from", dest="earlier")
    args = parser.parse_args()
    project = {"title": "短视频项目", "assets": [p.clip_info(path) for path in args.clips], "rows": [],
               "draft_root": "", "voice_provider": args.voice}
    progress = lambda note: print("·", note, flush=True)  # noqa: E731
    if args.shot_list:
        project["shot_list"] = shot_list.make(shot_labels.executable(), args.topic)
        print(shot_list.text(project["shot_list"]) + "\n")
    if args.earlier:
        record = json.loads((Path(args.earlier) / "一键成片.json").read_text(encoding="utf-8"))
        result = {key: value for key, value in record.items() if key != "beats"}
        print(f"沿用 {args.earlier}")
    else:
        try:
            result, prepared = quick_video.make(project, args.topic, progress)
        except quick_video.PlanError as error:
            print(f"\n没有出片：{error}")
            show_selection(error.selection)
            sys.exit(3)
        show(result, prepared)
        show_selection(result.get("selection"))
    if args.line or args.shot or args.drop:
        edits = [{"shot": item["shot"], "line": item["line"]} for item in result["plan"]]
        for number, text in args.line:
            edits[number - 1]["line"] = text
        for number, shot in args.shot:
            edits[number - 1]["shot"] = shot.upper()
        edits = [edit for number, edit in enumerate(edits, 1) if number not in args.drop]
        candidates, _ = quick_video.load_candidates(result)
        for note in quick_video.edit_notes(edits, candidates):
            print("提示：" + note)
        print("\n—— 逐句修改后重新生成 ——")
        project["quick_result"] = result
        result, prepared = quick_video.remake(project, result, edits, progress)
        show(result, prepared)
        manifest = json.loads((Path(result["video"]).parent / "制作清单.json").read_text(encoding="utf-8"))
        print("复用：", manifest["production"]["reuse"])
    if args.export:
        print(f"发布包：{publish.export(result, args.export)}")


if __name__ == "__main__":
    main()
