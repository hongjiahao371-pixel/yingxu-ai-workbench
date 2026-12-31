"""Offline checks with synthetic segment-local frames and source times in seconds."""
import unittest
from copy import deepcopy

from backend.minimax47 import notes, prompt


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.unit = dict(id=7, frames=90, cues=[[20, 40, "显存 ８ GB"], [40, 60, "散热风扇"]])
        self.segment = dict(id=7, shots=[["a", 0, 90, 1]], labels=[])
        self.schema = dict(fps=30, units=[self.unit], assets={"a": {}})
        self.plan = dict(segments=[self.segment])

    def check_labels(self, labels, expected):
        self.segment["labels"] = labels
        before = deepcopy((self.schema, self.plan))
        result = notes(self.schema, self.plan)
        self.assertEqual([(r["kind"], r["frame"]) for r in result], expected)
        self.assertEqual((self.schema, self.plan), before)
        return result

    def test_mixed_capacity(self):
        self.unit["cues"].append([60,90,"显存 16G"])
        self.check_labels([[20,40,"L","tag","8GB/16GB"]],[("参数时机",20)])

    def test_punctuation(self):
        self.unit["cues"].append([60,90,"低，噪声"])
        self.check_labels([[20,40,"L","tag","低噪声"]],[("词句时机",20)])

    def test_capacity(self):
        self.check_labels([[0, 20, "L", "tag", "08g"]], [("参数时机", 0)])
        self.check_labels([[0, 21, "L", "tag", "8GB"]], [])
        self.check_labels([[20, 27, "L", "tag", "8G"], [30, 40, "L", "tag", "８ｇ"]],
                          [("参数连闪", 30)])

    def test_unique_phrase_and_pointer(self):
        label = [60, 70, "L", "note", "风 扇"]
        self.check_labels([label], [("词句时机", 60), ("指向", 60)])
        self.unit["cues"].append([75, 89, "风扇转速"])
        self.check_labels([label], [("指向", 60)])

    def test_reading_overlap(self):
        for start, expected in [(17, []), (16, [("并排阅读", 16)])]:
            self.check_labels([[0, 30, "L", "tag", "左侧"], [start, 45, "R", "tag", "右侧"]],
                              expected)

    def test_response_source_offset_rate_and_confidence(self):
        self.unit["response_windows"] = [dict(range=[15, 45], subject_roles=["host"], text="惊讶")]
        self.segment["shots"] = [["a", 0, 30, 1], ["b", 5, 60, 2]]
        # Only the second shot shows the subject, at source times [5, 6).
        event = dict(start=5.8, end=6.1, confidence=.65)
        asset = self.schema["assets"]["b"] = dict(roles=["host"], expressions=[event])
        self.check_labels([], [])
        for still, start, confidence in [(True, 5.8, .65), (False, 5.8, .64), (False, 6, 1)]:
            asset["still"] = still
            event.update(start=start, confidence=confidence)
            rows = self.check_labels([], [("情绪回应", 15)])
            self.assertIn("主体可见约15帧", rows[0]["reason"])
        asset["roles"] = ["guest"]
        event.update(start=5.8)
        rows = self.check_labels([], [("情绪回应", 15)])
        self.assertIn("主体可见约0帧", rows[0]["reason"])

    def test_prompt_and_budget(self):
        self.assertEqual(prompt([]), "")
        rows = self.check_labels([[i, i+5, "L", "note", "提示"] for i in (0, 10, 20, 30)],
                                 [("指向", i) for i in (0, 10, 20, 30)] + [("数量", 0)])
        self.assertEqual(prompt(rows).count("固定引线"), 1)
        self.assertIn("共4个角标", prompt(rows))

    def test_bad_alignment(self):
        for change in [dict(id=6), dict(shots=[["a", 0, 89, 1]])]:
            with self.assertRaises(ValueError):
                notes(self.schema, dict(segments=[{**self.segment, **change}]))
        with self.assertRaises(ValueError):
            notes(self.schema, dict(segments=[]))


if __name__ == "__main__":
    unittest.main()
