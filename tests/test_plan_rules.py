"""Shot-selection rules: one shot per picture, real order after the opening, ending on the result, and a
short honest cut (or a concrete reshoot list) instead of padding. No model or ffmpeg is called."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("VIDEO_WORKBENCH_HOME", tempfile.mkdtemp(prefix="vw-plan-test-"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from workbench import moments, quick_video as q, shot_labels, wording  # noqa: E402


def segment(source, start, end, phase, action, subject="鸡蛋和碗", following=None):
    return {"phase": phase, "action": action, "subject": subject, "description": f"{subject}，{action}",
            "start_ms": start, "end_ms": end, "key_ms": start + 500,
            "source": {"path": f"/footage/{source}", "name": source, "revision": "1"},
            "range_start_ms": 0, "range_end_ms": 60000, "next_start_ms": following if following is not None else end}


def egg_footage():
    """Take A: pick up, crack, whisk (one continuous take); take B: the finished bowl; take C: whisk again
    from another angle; take D: the counter, nothing to do with the topic."""
    return {
        "C01": segment("A.mp4", 0, 3000, "准备", "拿起鸡蛋", following=3000),
        "C02": segment("A.mp4", 3000, 7000, "动作", "敲蛋", following=7000),
        "C03": segment("A.mp4", 7000, 13000, "动作", "搅打", "打蛋器和蛋液", following=13000),
        "C04": segment("B.mp4", 0, 5000, "结果", "展示蛋液", "一碗蛋液"),
        "C05": segment("C.mp4", 0, 6000, "动作", "搅打", "打蛋器和蛋液"),
        "C06": segment("D.mp4", 0, 6000, "细节", "柜台", "柜台"),
    }


def beat(shot, step, shows, line="打蛋器在碗里转得飞快", product=True, same=True):
    return {"shot": shot, "step": step, "shows": shows, "line": line, "evidence": "画面可见",
            "product_in_frame": product, "same_job": same}


class Pictures(unittest.TestCase):
    def test_look_alikes_and_a_split_action_share_one_picture(self):
        footage = {
            "C01": segment("A.mp4", 0, 3000, "动作", "压泥", "双手与陶泥", following=3000),
            "C02": segment("A.mp4", 3000, 6000, "动作", "压泥", "双手与陶泥", following=6000),
            "C03": segment("A.mp4", 6000, 9000, "动作", "拉高", "双手与陶泥"),
            "C04": segment("B.mp4", 0, 4000, "结果", "成品", "陶罐"),
            "C05": segment("C.mp4", 0, 4000, "结果", "成品", "陶罐"),
        }
        groups = q.pictures(footage, {"C01": [], "C02": [], "C03": [], "C04": ["C05"], "C05": ["C04"]})
        self.assertEqual(groups["C01"], groups["C02"])
        self.assertNotEqual(groups["C02"], groups["C03"])  # a different action in the same take stays usable
        self.assertEqual(groups["C04"], groups["C05"])
        self.assertEqual(list(q.continuing(footage)), [("C01", "C02"), ("C02", "C03")])

    def test_fixed_camera_steps_with_different_phases_stay_apart(self):
        # Flipping an omelette on a tripod shot: the lift and the flipped result look alike (0.7) but are
        # different steps; two action segments at that likeness are one continuing action.
        self.assertFalse(q.same_picture(0.7, True, ("动作", "结果")))
        self.assertTrue(q.same_picture(0.7, True, ("动作", "动作")))
        self.assertTrue(q.same_picture(0.9, True, ("准备", "结果")))
        self.assertFalse(q.same_picture(0.7, False, ("动作", "动作")))

    def test_segmenter_merges_the_same_action_split_by_framing(self):
        raw = [{"from": 0.5, "to": 2.5, "phase": "动作", "action": "低头看纸", "subject": "店员", "description": "远景", "key": 1.5},
               {"from": 3.5, "to": 5.5, "phase": "动作", "action": "低头看纸", "subject": "店员", "description": "推近", "key": 4.5},
               {"from": 6.5, "to": 8.5, "phase": "动作", "action": "包花", "subject": "店员", "description": "包", "key": 7.5}]
        found = moments.normalize(raw, [500, 1500, 2500, 3500, 4500, 5500, 6500, 7500, 8500], 1000, 0, 9000)
        self.assertEqual([(item["action"], item["start_ms"], item["end_ms"]) for item in found],
                         [("低头看纸", 0, 6000), ("包花", 6000, 9000)])
        self.assertEqual(found[0]["key_ms"], 1500)


class Order(unittest.TestCase):
    def setUp(self):
        self.footage = egg_footage()
        self.groups = q.pictures(self.footage, {key: [] for key in self.footage})

    def check(self, beats, finals=()):
        return q.check_beats(beats, self.footage, groups=self.groups, finals=list(finals))

    def test_action_opening_then_real_order_then_result(self):
        self.assertEqual(self.check([beat("C02", 2, "敲蛋", "鸡蛋在碗边一磕就开"), beat("C03", 3, "搅打"),
                                     beat("C04", 4, "蛋液")], finals=["C04"]), [])

    def test_going_back_after_an_action_opening_is_refused(self):
        # What the Windows run produced: whisking first, then picking up and cracking the egg.
        with self.assertRaisesRegex(ValueError, "按实际先后排"):
            self.check([beat("C05", 3, "搅打"), beat("C01", 1, "拿蛋"), beat("C02", 2, "敲蛋")])
        # Even when the model numbers the steps wrongly, one take's own time order still decides.
        with self.assertRaisesRegex(ValueError, "原片里的先后"):
            self.check([beat("C03", 1, "搅打"), beat("C02", 2, "敲蛋")])

    def test_result_preview_then_process_must_end_on_another_result(self):
        footage = {**self.footage, "C07": segment("E.mp4", 0, 5000, "结果", "成品近景", "一碗蛋液")}
        groups = q.pictures(footage, {key: [] for key in footage})
        plan = [beat("C04", 9, "成品"), beat("C02", 2, "敲蛋"), beat("C03", 3, "搅打"), beat("C07", 4, "成品近景")]
        self.assertEqual(q.check_beats(plan, footage, groups=groups, finals=["C04", "C07"]), [])
        with self.assertRaisesRegex(ValueError, "只有 C04「展示蛋液」，请留到最后收尾"):
            self.check([beat("C04", 9, "成品"), beat("C02", 2, "敲蛋"), beat("C03", 3, "搅打")], finals=["C04"])

    def test_preview_cannot_go_back_in_its_own_take(self):
        footage = {**self.footage, "C07": segment("A.mp4", 14000, 18000, "结果", "蛋液成品", "一碗蛋液")}
        groups = q.pictures(footage, {key: [] for key in footage})
        with self.assertRaisesRegex(ValueError, "出自同一段原片"):
            q.check_beats([beat("C07", 9, "成品"), beat("C02", 2, "敲蛋"), beat("C04", 4, "蛋液")], footage,
                          groups=groups, finals=["C07", "C04"])

    def test_footage_with_a_result_must_end_on_it(self):
        with self.assertRaisesRegex(ValueError, "最后一段请用它收尾"):
            self.check([beat("C02", 2, "敲蛋"), beat("C03", 3, "搅打")], finals=["C04"])

    def test_one_picture_once_and_no_process_opening(self):
        with self.assertRaisesRegex(ValueError, "同一个画面或同一个动作的延续"):
            footage = {**self.footage}
            groups = q.pictures(footage, {**{key: [] for key in footage}, "C03": ["C05"], "C05": ["C03"]})
            q.check_beats([beat("C02", 2, "敲蛋"), beat("C03", 3, "搅打"), beat("C05", 4, "再打一会")], footage, groups=groups)
        with self.assertRaisesRegex(ValueError, "首先"):
            self.check([beat("C02", 2, "敲蛋", "首先把鸡蛋磕开"), beat("C03", 3, "搅打")])

    def test_back_to_back_segments_of_one_subject_are_flagged_softly(self):
        footage = {"C01": segment("A.mp4", 0, 4000, "动作", "压稳泥团", "双手与陶泥", following=4000),
                   "C02": segment("A.mp4", 4000, 9000, "动作", "按压泥团", "双手与陶泥")}
        soft = q.check_beats([beat("C01", 1, "压稳"), beat("C02", 2, "压扁")], footage,
                             groups=q.pictures(footage, {"C01": [], "C02": []}))
        self.assertEqual(len(soft), 1)
        self.assertIn("同一段原片里连着的画面", soft[0])


class Choose(unittest.TestCase):
    """choose() against scripted model replies."""

    def run_choose(self, footage, replies, alike=None):
        prompts = []

        def ask(binary, folder, schema, prompt, picture):
            prompts.append(prompt)
            return json.dumps(replies[len(prompts) - 1], ensure_ascii=False)

        notes = []
        with mock.patch.object(moments, "find", return_value=(footage, "fake")), \
                mock.patch.object(moments, "candidate_sheet", return_value=None), \
                mock.patch.object(q, "look_alikes", return_value=alike or {key: [] for key in footage}), \
                mock.patch.object(q, "repeated_pictures", return_value=iter(())), \
                mock.patch.object(shot_labels, "ask", side_effect=ask):
            try:
                return q.choose({"assets": []}, "在家打两个鸡蛋做蛋液", notes.append), prompts, notes
            except ValueError as error:
                return error, prompts, notes

    @staticmethod
    def reply(beats, finals=(), unrelated=(), missing="", shown=False):
        return {"title": "打蛋液", "result_shown": shown, "missing": missing, "final_results": list(finals),
                "unrelated": list(unrelated), "beats": beats}

    def test_too_few_different_pictures_names_what_to_film(self):
        footage = {key: value for key, value in egg_footage().items() if key in ("C02", "C06")}
        result, prompts, _ = self.run_choose(footage, [self.reply([], unrelated=["C06"], missing="缺搅打和成品画面")])
        self.assertIsInstance(result, q.Shortage)
        self.assertEqual(len(prompts), 1)
        text = str(result)
        self.assertIn("只有 1 个", text)
        self.assertIn("C02「敲蛋」", text)
        self.assertIn("建议补拍：缺搅打和成品画面", text)     # the planner's own list for this topic
        # Without one, the generic needs say what kind of shot to add.
        generic = q.shortage(footage, {"C02": "P1", "C06": "P2"}, {"C06"}, "")
        self.assertIn("成品近景", generic)
        self.assertIn("同一件事的前一步或后一步", generic)

    def test_short_plan_is_sent_back_once_with_the_unused_pictures(self):
        footage = egg_footage()
        short = self.reply([beat("C02", 2, "敲蛋", "鸡蛋一磕就开"), beat("C03", 3, "搅打", "打到起泡")], finals=["C04"])
        full = self.reply([beat("C02", 2, "敲蛋", "鸡蛋在碗边轻轻一磕，蛋液就流进碗里"),
                           beat("C03", 3, "搅打", "打蛋器贴着碗底快速搅，蛋液越来越细"),
                           beat("C04", 4, "蛋液", "最后打成一碗颜色均一、带细泡的蛋液")],
                          finals=["C04"], unrelated=["C06"], shown=True)
        # C05 is the same whisking from another angle, so after the full plan nothing different is left.
        alike = {**{key: [] for key in footage}, "C03": ["C05"], "C05": ["C03"]}
        result, prompts, notes = self.run_choose(footage, [short, full], alike)
        self.assertIn("最后一段请用它收尾", prompts[1])
        title, beats, missing, *_ = result
        self.assertEqual([item["shot"] for item in beats], ["C02", "C03", "C04"])
        self.assertEqual(missing, "")

    def test_short_plan_lists_the_different_pictures_left_over(self):
        footage = egg_footage()
        short = self.reply([beat("C03", 3, "搅打", "打蛋器快速搅打"), beat("C04", 4, "蛋液", "一碗打好的蛋液")],
                           finals=["C04"], unrelated=["C06"])
        fuller = self.reply([beat("C02", 2, "敲蛋", "鸡蛋在碗边轻轻一磕，蛋液就流进碗里"),
                             beat("C03", 3, "搅打", "打蛋器贴着碗底快速搅，蛋液越来越细"),
                             beat("C04", 4, "蛋液", "最后打成一碗颜色均一、带细泡的蛋液")],
                            finals=["C04"], unrelated=["C05", "C06"], shown=True)
        result, prompts, _ = self.run_choose(footage, [short, fuller])
        self.assertIn("还有这些不同的画面没用上：C02「敲蛋」、C05「搅打」", prompts[1])
        self.assertNotIn("C01", prompts[1].split("上一版分镜有问题")[1])   # setup is not offered as filler
        self.assertNotIn("C06", prompts[1].split("上一版分镜有问题")[1])   # nor footage called unrelated
        self.assertEqual([item["shot"] for item in result[1]], ["C02", "C03", "C04"])

    def test_short_cut_is_accepted_when_nothing_else_fits(self):
        footage = egg_footage()
        plan = self.reply([beat("C02", 2, "敲蛋", "鸡蛋在碗边轻轻一磕，蛋液滑进碗里"),
                           beat("C03", 3, "搅打", "打蛋器贴着碗底快速搅，蛋液越搅越细，颜色也慢慢变浅")],
                          unrelated=["C01", "C04", "C05", "C06"])
        result, prompts, _ = self.run_choose(footage, [plan])
        self.assertEqual(len(prompts), 1)
        title, beats, missing, *_ = result
        self.assertEqual(len(beats), 2)
        self.assertIn("缺少能看清最终结果的画面", missing)
        self.assertIn("打蛋器和蛋液", missing)

    def test_a_few_words_are_never_the_fallback(self):
        footage = egg_footage()
        thin = self.reply([beat("C02", 2, "敲蛋", "磕开鸡蛋"), beat("C03", 3, "搅打", "快速搅打")],
                          unrelated=["C01", "C04", "C05", "C06"])
        result, prompts, _ = self.run_choose(footage, [thin, thin, thin])
        self.assertEqual(len(prompts), 3)
        self.assertIn("每段在字数上限内把话讲充分", prompts[1])
        self.assertIsInstance(result, q.Shortage)

    def test_three_failed_tries_with_few_pictures_end_in_a_reshoot_list(self):
        footage = {key: value for key, value in egg_footage().items() if key in ("C02", "C03")}
        bad = self.reply([beat("C03", 3, "搅打"), beat("C02", 2, "敲蛋")])
        result, prompts, notes = self.run_choose(footage, [bad, bad, bad])
        self.assertEqual(len(prompts), 3)
        self.assertIsInstance(result, q.Shortage)
        self.assertIn("建议补拍", str(result))
        self.assertEqual(sum("退回" in note for note in notes), 3)


class Wording(unittest.TestCase):
    def test_wrapping_flowers_is_not_a_guarantee(self):
        for text in ("给顾客包好一束花", "包好后用包装纸裹着", "花束包好了", "打包好的饺子"):
            self.assertEqual(wording.check(text), [], text)
        self.assertIn(("包好", "绝对化或保证类说法"), wording.check("用三天包好"))


if __name__ == "__main__":
    unittest.main()
