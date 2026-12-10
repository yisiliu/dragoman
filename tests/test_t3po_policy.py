import unittest

import benchpath  # noqa: F401
from t3po_policy import T3po, user_message


class Fake:
    """Scripted model: answers by the CURRENT_INPUT it is shown."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def __call__(self, message, force):
        current = message.split("<CURRENT_INPUT>\n", 1)[1]
        self.calls.append((current, force, message))
        return self.answers.get(current, "FORCED" if force else "")


class T3poTest(unittest.TestCase):
    def test_wait_keeps_buffer_and_trans_commits_it(self):
        fake = Fake({"消防救援人员最终": "Firefighters eventually"})
        p = T3po(fake, "zh")
        self.assertIsNone(p.update("消防救援", 1.8))
        utt = p.update("消防救援人员最终", 2.8)
        self.assertEqual((utt.text, utt.src_start, utt.src_end), ("Firefighters eventually", 1.8, 2.8))
        p.update("消防救援人员最终在晚上", 3.7)
        current, _, message = fake.calls[-1]
        self.assertEqual(current, "在晚上")
        self.assertIn("<STREAMING_HISTORY>\n消防救援人员最终¦Firefighters eventually§\n", message)

    def test_unfinished_english_word_is_held_back(self):
        fake = Fake({})
        p = T3po(fake, "en")
        p.update("Fire rescue crews eventually dous", 3.8)
        self.assertEqual(fake.calls[-1][0], "Fire rescue crews eventually")
        p.update("Fire rescue crews eventually doused the fire", 4.3, final=True)
        self.assertEqual(fake.calls[-1][:2], ("Fire rescue crews eventually doused the fire", True))

    def test_same_buffer_is_not_asked_twice(self):
        fake = Fake({})
        p = T3po(fake, "en")
        p.update("The presence of", 1.0)
        p.update("The presence of", 1.5)
        p.update("The presence invis", 1.6)  # only the held-back last word changed
        self.assertEqual([c[0] for c in fake.calls], ["The presence"])

    def test_long_buffer_is_forced(self):
        fake = Fake({})
        p = T3po(fake, "zh", force_units=6)
        utt = p.update("真正隐形团队的存在", 2.0)
        self.assertEqual(utt.text, "FORCED")
        self.assertTrue(fake.calls[-1][1])

    def test_final_forces_the_rest_and_starts_a_new_utterance(self):
        fake = Fake({"大火": "the fire"})
        p = T3po(fake, "zh")
        p.update("扑灭了", 1.0)
        utt = p.update("扑灭了大火", 2.0, final=True)
        self.assertEqual(utt.text, "FORCED")
        utt = p.update("。大火", 5.0)  # the full stop belongs to the previous utterance
        self.assertEqual(utt.text, "the fire")

    def test_idle_forces_what_is_left(self):
        fake = Fake({})
        p = T3po(fake, "en")
        p.update("The presence of", 1.0)
        utt = p.idle(2.5)
        self.assertEqual((utt.text, fake.calls[-1][:2]), ("FORCED", ("The presence of", True)))
        self.assertIsNone(p.idle(4.0))

    def test_english_segments_join_with_a_space_chinese_without(self):
        fake = Fake({"你好": "Hello", "世界": "world"})
        p = T3po(fake, "zh")
        raws = [p.update("你好", 1.0).raw, p.update("你好世界", 2.0).raw]
        self.assertEqual("".join(raws), "Hello world")
        fake = Fake({"Hello there": "你好", "big world": "世界"})
        p = T3po(fake, "en")
        raws = [p.update("Hello there x", 1.0).raw, p.update("Hello there big world x", 2.0).raw]
        self.assertEqual("".join(raws), "你好世界")

    def test_protocol_marks_in_a_reply_cannot_corrupt_the_history(self):
        fake = Fake({"你好": "Hi¦there§"})
        p = T3po(fake, "zh")
        self.assertEqual(p.update("你好", 1.0).text, "Hi｜there；")

    def test_history_window(self):
        fake = Fake({"一": "1", "二": "2", "三": "3"})
        p = T3po(fake, "zh", history_window=1)
        p.update("一", 1.0)
        p.update("一二", 2.0)
        p.update("一二三", 3.0)
        self.assertIn("<STREAMING_HISTORY>\n二¦2§\n", fake.calls[-1][2])

    def test_glossary_block_only_for_terms_in_the_buffer(self):
        with_term = user_message("zh", "", "合金很硬", [("合金", "alloy"), ("格林尼治", "Greenwich")])
        self.assertIn("- 合金 -> alloy", with_term)
        self.assertNotIn("Greenwich", with_term)
        self.assertEqual(user_message("zh", "", "你好", [("合金", "alloy")]), user_message("zh", "", "你好"))


if __name__ == "__main__":
    unittest.main()
