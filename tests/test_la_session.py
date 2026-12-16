import unittest

from dragoman.la_policy import LaSession, supersede


class ScriptedMT:
    def __init__(self, hyps):
        self.hyps = list(hyps)

    def translate_prefix(self, direction, H, Y, source, committed, final):
        return self.hyps.pop(0)


def P(text, src):
    return {"type": "partial", "text": text, "src": src}


def F(text, src):
    return {"type": "final", "text": text, "src": src}


class SupersedeTest(unittest.TestCase):
    def test_only_the_newest_of_piled_up_partials_is_kept(self):
        self.assertEqual(supersede([P("a", 1), P("a b", 2), P("a b c", 3)]), [P("a b c", 3)])

    def test_a_final_is_never_dropped_and_supersedes_earlier_partials(self):
        evs = [P("a", 1), F("a b.", 2), P("c", 3), P("c d", 4)]
        self.assertEqual(supersede(evs), [F("a b.", 2), P("c d", 4)])


class LaSessionTest(unittest.TestCase):
    def session(self, hyps, **kw):
        return LaSession(ScriptedMT(hyps), "en", holdback=0, idle_sec=1.5, speak_units=(4, 12), **kw)

    def test_increments_too_short_to_say_are_held(self):
        s = self.session(["不幸的", "不幸的是"])
        s.on_partial("Unfortunately", 1.0)
        self.assertEqual(s.on_partial("Unfortunately studying", 2.0), [])

    def test_closing_a_sentence_releases_the_held_words_with_their_source_span(self):
        s = self.session(["不幸", "不幸。"])
        s.on_partial("Unfortunately", 1.0)
        units = s.on_final("Unfortunately.", 2.0)
        self.assertEqual([(u.text, u.src_start, u.src_end) for u in units], [("不幸。", 1.0, 2.0)])

    def test_quiet_speaker_triggers_a_flush_only_after_idle_sec(self):
        s = self.session(["各位同事", "各位同事下午好"])
        s.on_partial("Good afternoon colleagues", 1.0)
        self.assertEqual(s.on_tick(2.0), [])
        self.assertEqual([u.text for u in s.on_tick(2.6)], ["各位同事下午好"])
        self.assertEqual(s.on_tick(5.0), [])

    def test_a_soft_final_holds_the_words_and_silence_still_closes_the_sentence(self):
        s = LaSession(ScriptedMT(["所以我要讲五个", "所以我要讲五个。"]), "en", 0, 1.5, (4, 30), carry_max=300)
        s.on_partial("So I'm going to take five", 2.0)
        self.assertEqual(s.on_final("So I'm going to take five", 2.9, soft=True), [])
        self.assertEqual(s.on_tick(3.2), [])
        self.assertEqual([u.text for u in s.on_tick(3.6)], ["所以我要讲五个。"])



class EagerSessionTest(unittest.TestCase):
    def session(self, hyps, queue, **kw):
        return LaSession(ScriptedMT(hyps), "en", holdback=0, idle_sec=1.5, speak_units=(4, 12),
                         eager=(3, 1.0), queued=lambda: queue[0], **kw)

    def test_held_words_go_out_once_the_speaker_is_about_to_run_dry(self):
        queue = [3.0]
        s = self.session(["技术", "技术的发展", "技术的发展不断"], queue)
        s.on_partial("Technological", 1.0)
        s.on_partial("Technological developments", 1.5)
        self.assertEqual(s.on_partial("Technological developments have", 2.0), [])   # 3s still queued
        queue[0] = 0.4
        self.assertEqual([(u.text, u.src_start, u.src_end) for u in s.on_tick(2.3)], [("技术的发展", 1.0, 2.3)])

    def test_a_sentence_held_as_unfinished_is_closed_when_the_silence_lasts(self):
        class Mt(ScriptedMT):
            def stop_prob(self, source):
                return 0.0
        s = LaSession(Mt(["所以我要讲五个", "所以我要讲五个", "所以我要讲五个。"]), "en", holdback=0, idle_sec=1.5,
                      speak_units=(4, 12), carry_max=300, gate=0.1, hold_sec=2.0)
        s.on_partial("So I'm going to take five", 1.0)
        self.assertEqual([u.text for u in s.on_tick(2.6)], ["所以我要讲五个"])
        self.assertEqual(s.on_tick(4.0), [])
        s.on_tick(4.6)   # nothing left to say but the stop
        self.assertEqual(s.la.mt.hyps, [])   # the closing translation was asked for
        self.assertIsNone(s.la.last_source)


if __name__ == "__main__":
    unittest.main()
