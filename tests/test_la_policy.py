import unittest

from dragoman.la_policy import LocalAgreement


class ScriptedMT:
    """Returns scripted full-target hypotheses; records what it was asked."""

    def __init__(self, hyps):
        self.hyps = list(hyps)
        self.calls = []

    def translate_prefix(self, direction, H, Y, source, committed, final):
        self.calls.append(dict(H=H, Y=Y, source=source, committed=committed, final=final))
        return self.hyps.pop(0)


def texts(utts):
    return [u.text for u in utts if u]


class LocalAgreementTest(unittest.TestCase):
    def test_nothing_is_spoken_on_a_single_hypothesis(self):
        la = LocalAgreement(ScriptedMT(["数学家可以选择是否"]), "en", holdback=0)
        self.assertIsNone(la.update("Mathematicians have a choice", now=2.0))

    def test_the_prefix_two_consecutive_hypotheses_agree_on_is_spoken(self):
        mt = ScriptedMT(["数学家可以选择是否采用", "数学家可以选择如何采用人工智能"])
        la = LocalAgreement(mt, "en", holdback=0)
        la.update("Mathematicians have a choice", now=2.0)
        utt = la.update("Mathematicians have a choice about how to adopt AI", now=3.0)
        self.assertEqual(utt.text, "数学家可以选择")

    def test_a_full_stop_that_arrives_after_the_pause_closed_its_sentence_is_not_translated(self):
        # the recognizer prints the full stop when the next sentence starts; by then the idle
        # rule has closed the sentence, and ". The Great Pyramid" went to the translator as it was
        mt = ScriptedMT(["今天还在", "今天还在。", "大金字塔"])
        la = LocalAgreement(mt, "en", holdback=0)
        la.update("that is still standing today", now=5.0)
        la.idle(7.0)
        la.update("that is still standing today. The Great Pyramid", now=9.0)
        self.assertEqual(mt.calls[-1]["source"], "The Great Pyramid")

    def test_what_was_spoken_is_forced_as_the_prefix_of_later_hypotheses(self):
        mt = ScriptedMT(["数学家可以选择是否", "数学家可以选择如何", "数学家可以选择如何采用"])
        la = LocalAgreement(mt, "en", holdback=0)
        la.update("a", now=1.0)
        la.update("a b", now=2.0)
        la.update("a b c", now=3.0)
        self.assertEqual(mt.calls[2]["committed"], "数学家可以选择")

    def test_only_the_new_part_is_spoken_each_time(self):
        mt = ScriptedMT(["数学家可以选择是否", "数学家可以选择如何", "数学家可以选择如何采用"])
        la = LocalAgreement(mt, "en", holdback=0)
        out = [la.update(s, now=i) for i, s in enumerate(["a", "a b", "a b c"])]
        self.assertEqual(texts(out), ["数学家可以选择", "如何"])

    def test_english_agreement_stops_at_whole_words(self):
        mt = ScriptedMT(["Colleagues, today we discuss", "Colleagues, today we discussed the plan"])
        la = LocalAgreement(mt, "zh", holdback=0)
        la.update("各位同事今天我们", now=1.0)
        utt = la.update("各位同事今天我们讨论了方案", now=2.0)
        self.assertEqual(utt.text, "Colleagues, today we")

    def test_the_unreliable_tail_of_a_hypothesis_is_held_back(self):
        mt = ScriptedMT(["数学家可以选择是否采用", "数学家可以选择是否采用"])
        la = LocalAgreement(mt, "en", holdback=2)
        la.update("a", now=1.0)
        utt = la.update("a b", now=2.0)
        self.assertEqual(utt.text, "数学家可以选择是否")

    def test_end_of_utterance_speaks_the_whole_remaining_translation(self):
        mt = ScriptedMT(["数学家可以选择是否", "数学家可以选择如何采用人工智能。"])
        la = LocalAgreement(mt, "en", holdback=2)
        la.update("a b", now=1.0)
        utt = la.update("a b c.", now=2.0, final=True)
        self.assertEqual(utt.text, "数学家可以选择如何采用人工智能。")
        self.assertTrue(mt.calls[1]["final"])

    def test_next_utterance_starts_clean_with_the_previous_one_as_context(self):
        mt = ScriptedMT(["第一句。", "第二"])
        la = LocalAgreement(mt, "en", holdback=0)
        la.update("First sentence.", now=1.0, final=True)
        la.update("Second", now=3.0)
        self.assertEqual(mt.calls[1]["committed"], "")
        self.assertEqual((mt.calls[1]["H"], mt.calls[1]["Y"]), ("First sentence.", "第一句。"))

    def test_unchanged_source_does_not_cost_an_mt_call(self):
        mt = ScriptedMT(["数学家"])
        la = LocalAgreement(mt, "en", holdback=0)
        la.update("Mathematicians", now=1.0)
        la.update("Mathematicians", now=2.0)
        self.assertEqual(len(mt.calls), 1)

    def test_source_that_barely_grew_does_not_cost_an_mt_call(self):
        mt = ScriptedMT(["数学家", "数学家可以选择"])
        la = LocalAgreement(mt, "en", holdback=0, min_growth=8)
        la.update("Mathematicians", now=1.0)
        la.update("Mathematicians ha", now=1.2)
        self.assertEqual(len(mt.calls), 1)
        la.update("Mathematicians have a choice", now=2.0)
        self.assertEqual(len(mt.calls), 2)

    def test_english_pieces_are_separated_by_a_space_when_joined(self):
        mt = ScriptedMT(["Good afternoon everyone", "Good afternoon colleagues today", "Good afternoon colleagues today we"])
        la = LocalAgreement(mt, "zh", holdback=0)
        out = [la.update(s, now=i) for i, s in enumerate(["各位", "各位同事", "各位同事今天"])]
        self.assertEqual(texts(out), ["Good afternoon", "colleagues today"])
        self.assertEqual(la.spoken, "Good afternoon colleagues today")

    def test_agreement_never_splits_a_model_token(self):
        class PieceMT(ScriptedMT):
            def pieces(self, text):
                return {"交通流是困难的": ["交通", "流", "是", "困难", "的"],
                        "交通流是困境": ["交通", "流", "是", "困境"]}[text]
        la = LocalAgreement(PieceMT(["交通流是困难的", "交通流是困境"]), "en", holdback=0)
        la.update("a", now=1.0)
        utt = la.update("a b", now=2.0)
        self.assertEqual(utt.text, "交通流是")

    def test_english_agreement_on_model_tokens_still_ends_on_a_whole_word(self):
        class PieceMT(ScriptedMT):
            def pieces(self, text):
                return {"Trump and Turkish": ["Trump", " and", " Turk", "ish"],
                        "Trump and Turkey": ["Trump", " and", " Turk", "ey"]}[text]
        la = LocalAgreement(PieceMT(["Trump and Turkish", "Trump and Turkey"]), "zh", holdback=0)
        la.update("特朗普", now=1.0)
        utt = la.update("特朗普和", now=2.0)
        self.assertEqual(utt.text, "Trump and")

    def test_a_held_back_token_that_continues_the_word_keeps_the_word_back(self):
        # "in September 201" + "7": the year's last digit was the held-back token, the check for
        # an unfinished word looked only at what was left after the holdback, and "201" was spoken
        class PieceMT(ScriptedMT):
            def pieces(self, text):
                return {"in September 2017": ["in", " September", " 201", "7"],
                        "in September 2018": ["in", " September", " 201", "8"]}[text]
        la = LocalAgreement(PieceMT(["in September 2017", "in September 2018"]), "zh", holdback=1)
        la.update("于2017年9月", now=1.0)
        utt = la.update("于2017年9月全面", now=2.0)
        self.assertEqual(utt.text, "in September")

    def test_a_source_sentence_that_has_closed_is_spoken_in_full_without_waiting_for_a_pause(self):
        mt = ScriptedMT(["火被扑灭了。"])
        la = LocalAgreement(mt, "en", holdback=2)
        utt = la.update("The fire was put out.", now=1.0)
        self.assertEqual(utt.text, "火被扑灭了。")
        self.assertTrue(mt.calls[0]["final"])

    def test_after_a_closed_sentence_only_the_new_sentence_is_translated(self):
        mt = ScriptedMT(["火被扑灭了。", "没有人"])
        la = LocalAgreement(mt, "en", holdback=0)
        la.update("The fire was put out.", now=1.0)
        la.update("The fire was put out. Nobody", now=2.0)
        self.assertEqual(mt.calls[1]["source"], "Nobody")
        self.assertEqual(mt.calls[1]["committed"], "")
        self.assertEqual(mt.calls[1]["H"], "The fire was put out.")

    def test_a_decimal_point_does_not_close_the_sentence(self):
        mt = ScriptedMT(["预算是2"])
        la = LocalAgreement(mt, "en", holdback=0)
        la.update("The requested budget is 2.", now=1.0)
        self.assertFalse(mt.calls[0]["final"])

    def test_asr_final_after_the_sentence_already_closed_costs_nothing(self):
        mt = ScriptedMT(["火被扑灭了。"])
        la = LocalAgreement(mt, "en")
        la.update("The fire was put out.", now=1.0)
        self.assertIsNone(la.update("The fire was put out.", now=2.0, final=True))
        self.assertEqual(len(mt.calls), 1)

    def test_a_new_asr_utterance_after_final_is_read_from_its_start(self):
        mt = ScriptedMT(["火被扑灭了。", "没有人"])
        la = LocalAgreement(mt, "en", holdback=0)
        la.update("The fire was put out.", now=1.0)
        la.update("The fire was put out.", now=2.0, final=True)
        la.update("Nobody", now=3.0)
        self.assertEqual(mt.calls[1]["source"], "Nobody")

    def test_silence_speaks_what_is_still_unspoken(self):
        mt = ScriptedMT(["各位同事", "各位同事下午好"])
        la = LocalAgreement(mt, "en", holdback=0)
        la.update("Good afternoon colleagues", now=1.0)
        utt = la.idle(now=2.5)
        self.assertEqual(utt.text, "各位同事下午好")

    def test_silence_with_nothing_unspoken_costs_nothing(self):
        mt = ScriptedMT(["火被扑灭了。"])
        la = LocalAgreement(mt, "en")
        la.update("The fire was put out.", now=1.0)
        self.assertIsNone(la.idle(now=3.0))
        self.assertEqual(len(mt.calls), 1)

    def test_english_punctuation_is_attached_without_a_space(self):
        mt = ScriptedMT(["Good afternoon", "Good afternoon, colleagues today", "Good afternoon, colleagues today we"])
        la = LocalAgreement(mt, "zh", holdback=0)
        for i, s in enumerate(["各位", "各位同事", "各位同事今天"]):
            la.update(s, now=i)
        self.assertEqual(la.spoken, "Good afternoon, colleagues today")

    def test_a_sentence_that_closed_in_the_middle_of_the_source_is_spoken_and_the_rest_starts_fresh(self):
        mt = ScriptedMT(["火被扑灭了。", "没有人"])
        la = LocalAgreement(mt, "en", holdback=0)
        utt = la.update("The fire was put out. Nobody", now=1.0)
        self.assertEqual(utt.text, "火被扑灭了。")
        self.assertEqual([(c["source"], c["final"]) for c in mt.calls],
                         [("The fire was put out.", True), ("Nobody", False)])

    def test_punctuation_carried_over_from_the_previous_utterance_is_ignored(self):
        mt = ScriptedMT(["That day"])
        la = LocalAgreement(mt, "zh", holdback=0)
        la.update("。当天格林尼治时间", now=1.0)
        self.assertEqual(mt.calls[0]["source"], "当天格林尼治时间")

    def test_spaces_the_recognizer_puts_after_chinese_punctuation_are_removed(self):
        mt = ScriptedMT(["That day"])
        la = LocalAgreement(mt, "zh", holdback=0)
        la.update("当天约十二时许， 该车辆", now=1.0)
        self.assertEqual(mt.calls[0]["source"], "当天约十二时许，该车辆")

    def test_mt_outage_keeps_state_and_speaks_nothing(self):
        class DownMT:
            def translate_prefix(self, *a):
                raise TimeoutError("timed out")
        la = LocalAgreement(DownMT(), "en")
        self.assertIsNone(la.update("Mathematicians", now=1.0))


if __name__ == "__main__":
    unittest.main()
