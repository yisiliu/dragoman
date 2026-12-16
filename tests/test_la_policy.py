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


class SoftFinalTest(unittest.TestCase):
    """A pause is not a sentence end: on real talks more than half of the recognizer's pause-driven finals fall inside
    a sentence (en_ins 73/131, zh_ins 22/29). With carry_max set, such a final keeps the sentence open."""

    def test_a_pause_inside_a_sentence_does_not_close_it(self):
        mt = ScriptedMT(["所以我要讲五个", "所以我要讲五个理论，它们似乎很有粘性"])
        la = LocalAgreement(mt, "en", holdback=0, carry_max=300)
        la.update("So I'm going to take five", now=2.0)
        self.assertIsNone(la.update("So I'm going to take five", now=3.0, final=True, soft=True))
        utt = la.update("theories that seem to have a sticky quality", now=6.0)
        self.assertEqual(mt.calls[-1]["source"], "So I'm going to take five theories that seem to have a sticky quality")
        self.assertFalse(mt.calls[-1]["final"])
        self.assertEqual(utt.text, "所以我要讲五个")   # agreement runs across the pause

    def test_the_sentence_closes_when_the_next_one_begins_after_the_pause(self):
        mt = ScriptedMT(["这不是我的观点", "这不是我的观点。", "我的观点是"])
        la = LocalAgreement(mt, "en", holdback=0, carry_max=300)
        la.update("But it's not my point", now=2.0)
        la.update("But it's not my point", now=3.0, final=True, soft=True)
        la.update(". My point is", now=5.0)   # the streaming punctuator prints the stop with the next sentence
        self.assertEqual([c["source"] for c in mt.calls[-2:]], ["But it's not my point.", "My point is"])
        self.assertTrue(mt.calls[-2]["final"])

    def test_silence_after_the_pause_closes_it_and_the_next_utterance_starts_clean(self):
        mt = ScriptedMT(["这很重要", "这很重要。", "现在"])
        la = LocalAgreement(mt, "en", holdback=0, carry_max=300)
        la.update("That is important", now=2.0)
        la.update("That is important", now=3.0, final=True, soft=True)
        self.assertEqual(la.idle(4.0).text, "这很重要。")
        la.update("Now we turn", now=8.0)
        self.assertEqual(mt.calls[-1]["source"], "Now we turn")

    def test_a_sentence_that_never_ends_is_closed_once_it_is_too_long_to_carry(self):
        mt = ScriptedMT(["甲", "甲乙"])
        la = LocalAgreement(mt, "en", holdback=0, carry_max=20)
        la.update("our life our lifetime shrinks always online", now=2.0)
        la.update("our life our lifetime shrinks always online", now=3.0, final=True, soft=True)
        self.assertTrue(mt.calls[-1]["final"])

    def test_without_carry_max_a_soft_final_closes_as_before(self):
        mt = ScriptedMT(["所以我要讲五个", "所以我要讲五个。"])
        la = LocalAgreement(mt, "en", holdback=0)
        la.update("So I'm going to take five", now=2.0)
        la.update("So I'm going to take five", now=3.0, final=True, soft=True)
        self.assertTrue(mt.calls[-1]["final"])

    def test_with_resume_silence_says_what_there_is_and_the_sentence_goes_on(self):
        mt = ScriptedMT(["我们没有看到这一点", "我们当时没有看到这一点。", "我们当时没有看到这一点，三十年后",
                         "我们当时没有看到这一点，三十年后"])
        la = LocalAgreement(mt, "en", holdback=0, carry_max=300, resume=True)
        la.update("We did not see this point", now=2.0)
        la.update("We did not see this point", now=3.0, final=True, soft=True)
        self.assertEqual(la.idle(4.0).text, "我们当时没有看到这一点。")
        self.assertTrue(mt.calls[-1]["final"])   # said as a whole sentence, as before
        self.assertIsNone(la.update("now", now=7.5))   # one word: too early to tell
        la.update("now thirty years after", now=8.0)
        self.assertEqual(mt.calls[-1]["source"], "We did not see this point now thirty years after")
        self.assertEqual(mt.calls[-1]["committed"], "我们当时没有看到这一点")

    def test_with_resume_a_sentence_that_was_over_costs_no_second_translation(self):
        mt = ScriptedMT(["今天还在", "今天还在。", "大金字塔"])
        la = LocalAgreement(mt, "en", holdback=0, carry_max=300, resume=True)
        la.update("that is still standing today", now=5.0)
        la.update("that is still standing today", now=6.0, final=True, soft=True)
        la.idle(7.0)
        la.update(". The Great Pyramid", now=9.0)
        self.assertEqual([c["source"] for c in mt.calls], ["that is still standing today"] * 2 + ["The Great Pyramid"])
        self.assertEqual(mt.calls[-1]["H"], "that is still standing today.")

    def test_with_resume_a_stop_in_the_translation_starts_a_new_sentence_when_the_recognizer_printed_none(self):
        mt = ScriptedMT(["晚上11点35分", "晚上11点35分。", "晚上11点35分。一个真正的", "一个真正的隐形"])
        la = LocalAgreement(mt, "en", holdback=0, carry_max=300, resume=True)
        la.update("by eleven thirty five PM", now=5.0)
        la.update("by eleven thirty five PM", now=6.0, final=True, soft=True)
        la.idle(7.0)
        la.update("The presence of", now=9.0)
        self.assertEqual(mt.calls[-1]["source"], "The presence of")
        self.assertEqual(mt.calls[-1]["H"], "by eleven thirty five PM")
        self.assertEqual(mt.calls[-1]["committed"], "")

    def test_with_resume_the_dots_on_an_unfinished_sentence_are_not_forced_on_its_continuation(self):
        mt = ScriptedMT(["这位官员一直", "这位官员一直致力于……", "这位官员一直致力于让", "这位官员一直致力于让"])
        la = LocalAgreement(mt, "en", holdback=0, carry_max=300, resume=True)
        la.update("who has been committed to", now=1.0)
        la.update("who has been committed to", now=2.0, final=True, soft=True)
        la.idle(3.0)
        la.update("getting the last mile online", now=5.0)
        self.assertEqual(mt.calls[-1]["committed"], "这位官员一直致力于")

    def test_with_resume_a_translation_that_drops_what_was_said_closes_the_sentence(self):
        mt = ScriptedMT(["甲乙丙丁", "甲乙丙丁戊", "别的译法。", "新"])
        la = LocalAgreement(mt, "en", holdback=0, carry_max=300, resume=True)
        la.update("one two three four", now=1.0)
        la.update("one two three four five", now=2.0)
        la.update("one two three four five", now=3.0, final=True, soft=True)
        la.idle(4.0)
        la.update("six seven eight", now=6.0)
        self.assertEqual(mt.calls[-1]["source"], "six seven eight")
        self.assertEqual(la.carry, "")

    def test_chinese_is_carried_without_a_space(self):
        mt = ScriptedMT(["a", "a", "a b"])
        la = LocalAgreement(mt, "zh", holdback=0, carry_max=100)
        la.update("你给它很多猫的照片", now=2.0)
        la.update("你给它很多猫的照片", now=3.0, final=True, soft=True)
        la.update("你说这是狗", now=5.0)
        self.assertEqual(mt.calls[-1]["source"], "你给它很多猫的照片你说这是狗")


class GatedMT(ScriptedMT):
    def __init__(self, hyps, over):
        super().__init__(hyps)
        self.over, self.asked = over, []

    def stop_prob(self, source):
        self.asked.append(source)
        return self.over[source]


class SourceHoldTest(unittest.TestCase):
    """A fifth of the English partials end inside a word or before its punctuation ('econom' -> 'economically',
    'lee' -> 'leeway'; en_ins 489 of 2534). With src_hold the last word waits for the next update."""

    def test_the_last_word_of_a_partial_is_not_translated_yet(self):
        mt = ScriptedMT(["有一些", "有一些余地"])
        la = LocalAgreement(mt, "en", holdback=0, src_hold=1)
        la.update("there is some lee", now=1.0)
        self.assertEqual(mt.calls[-1]["source"], "there is some")
        la.update("there is some leeway for", now=2.0)
        self.assertEqual(mt.calls[-1]["source"], "there is some leeway")

    def test_a_final_and_the_idle_rule_take_the_whole_source(self):
        mt = ScriptedMT(["有一些", "有一些余地。", "好", "好的。"])
        la = LocalAgreement(mt, "en", holdback=0, src_hold=1)
        la.update("there is some leeway", now=1.0)
        la.update("there is some leeway", now=2.0, final=True)
        self.assertEqual(mt.calls[-1]["source"], "there is some leeway")
        la.update("all right", now=5.0)
        la.idle(7.0)
        self.assertEqual(mt.calls[-1]["source"], "all right")

    def test_one_word_is_still_said_on_silence(self):
        mt = ScriptedMT(["好的。"])
        la = LocalAgreement(mt, "en", holdback=0, src_hold=1)
        self.assertIsNone(la.update("Okay", now=1.0))
        self.assertEqual(la.idle(3.0).text, "好的。")


class GateTest(unittest.TestCase):
    """With `gate` set, a silence asks the translator's language model whether the source reads as finished
    (P(next token is a full stop) > gate; AUC 0.79 on en_ins, where the length of the pause scores 0.54)."""

    def test_silence_in_an_unfinished_sentence_says_what_is_safe_and_keeps_it_open(self):
        mt = GatedMT(["所以我要讲五个", "所以我要讲五个", "所以我要讲五个理论"], {"So I'm going to take five": 0.01})
        la = LocalAgreement(mt, "en", holdback=0, carry_max=300, gate=0.1)
        la.update("So I'm going to take five", now=2.0)
        utt = la.idle(3.5)
        self.assertEqual(utt.text, "所以我要讲五个")
        self.assertFalse(mt.calls[-1]["final"])
        la.update("So I'm going to take five theories", now=6.0)
        self.assertEqual(mt.calls[-1]["source"], "So I'm going to take five theories")
        self.assertEqual(mt.calls[-1]["committed"], "所以我要讲五个")

    def test_silence_after_a_finished_sentence_closes_it(self):
        mt = GatedMT(["这很重要", "这很重要。", "现在"], {"That is important": 0.6})
        la = LocalAgreement(mt, "en", holdback=0, carry_max=300, gate=0.1)
        la.update("That is important", now=2.0)
        self.assertEqual(la.idle(3.5).text, "这很重要。")
        self.assertTrue(mt.calls[-1]["final"])
        la.update("That is important Now we turn", now=8.0)
        self.assertEqual(mt.calls[-1]["source"], "Now we turn")

    def test_a_pause_final_closes_a_finished_sentence_and_carries_an_unfinished_one(self):
        mt = GatedMT(["这很重要", "这很重要。", "所以我要讲五个", "所以我要讲五个理论"],
                     {"That is important": 0.6, "So I'm going to take five": 0.01})
        la = LocalAgreement(mt, "en", holdback=0, carry_max=300, gate=0.1)
        la.update("That is important", now=2.0)
        la.update("That is important", now=3.0, final=True, soft=True)
        self.assertTrue(mt.calls[-1]["final"])
        la.update("So I'm going to take five", now=5.0)
        la.update("So I'm going to take five", now=6.0, final=True, soft=True)
        la.update("theories", now=8.0)
        self.assertEqual(mt.calls[-1]["source"], "So I'm going to take five theories")

    def test_an_unfinished_sentence_too_long_to_carry_is_closed(self):
        mt = GatedMT(["甲", "甲乙"], {"our life our lifetime shrinks always online": 0.0})
        la = LocalAgreement(mt, "en", holdback=0, carry_max=20, gate=0.1)
        la.update("our life our lifetime shrinks always online", now=2.0)
        la.idle(3.5)
        self.assertTrue(mt.calls[-1]["final"])


if __name__ == "__main__":
    unittest.main()
