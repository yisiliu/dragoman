import unittest

from dragoman.stable_prefix import StablePrefix


def feed(sp, updates):
    out = []
    for now, text in updates:
        c = sp.update(text, now)
        if c:
            out.append(c)
    return out


class StablePrefixTest(unittest.TestCase):
    def test_text_is_committed_once_it_has_survived_the_stability_window(self):
        sp = StablePrefix("zh", min_chars=2, stable_sec=1.5)
        self.assertEqual(feed(sp, [(1.0, "各位"), (1.5, "各位同"), (2.0, "各位同事")]), [])
        commits = feed(sp, [(2.5, "各位同事下")])
        self.assertEqual([c.text for c in commits], ["各位"])

    def test_stability_is_measured_in_source_time_not_partial_count(self):
        # a chunked recognizer emits one partial per ~1.1s: two partials already span the window
        sp = StablePrefix("en", min_chars=2, stable_sec=1.0)
        commits = feed(sp, [(1.0, "Technological "), (2.1, "Technological developments have ")])
        self.assertEqual([c.text for c in commits], ["Technological"])

    def test_text_revised_inside_the_window_is_not_committed(self):
        sp = StablePrefix("zh", min_chars=2, stable_sec=1.0)
        commits = feed(sp, [(1.0, "同士们"), (1.5, "同事们好"), (2.0, "同事们好啊")])
        self.assertEqual([c.text for c in commits], [])

    def test_commit_is_stamped_with_the_source_time_its_text_first_appeared(self):
        sp = StablePrefix("zh", min_chars=2, stable_sec=1.5)
        commits = feed(sp, [(1.0, "各位"), (1.5, "各位同"), (2.0, "各位同事"), (2.5, "各位同事下")])
        self.assertEqual((commits[0].src_start, commits[0].src_end), (1.0, 1.0))

    def test_second_commit_starts_where_the_first_ended(self):
        sp = StablePrefix("zh", min_chars=2, stable_sec=1.5)
        commits = feed(sp, [(1.0, "各位"), (1.5, "各位同"), (2.0, "各位同事"), (2.5, "各位同事下"),
                            (3.0, "各位同事下午"), (3.5, "各位同事下午好")])
        self.assertEqual([c.text for c in commits], ["各位", "同事"])
        self.assertEqual((commits[1].src_start, commits[1].src_end), (1.0, 2.0))

    def test_english_prefix_ending_mid_word_commits_only_the_whole_words(self):
        sp = StablePrefix("en", min_chars=2, stable_sec=1.5)
        commits = feed(sp, [(1, "Good after"), (2, "Good aftern"), (3, "Good afterno"), (4, "Good afternoon")])
        self.assertEqual([c.text for c in commits], ["Good"])

    def test_append_only_recognizer_commits_at_once_but_holds_the_unfinished_last_word(self):
        sp = StablePrefix("en", min_chars=2, stable_sec=0)
        commits = feed(sp, [(1.0, "Technological developments have repeatedly trans")])
        self.assertEqual([c.text for c in commits], ["Technological developments have repeatedly"])

    def test_last_word_closed_by_punctuation_is_committed(self):
        sp = StablePrefix("en", min_chars=2, stable_sec=0)
        commits = feed(sp, [(1.0, "the practice of mathematics.")])
        self.assertEqual([c.text for c in commits], ["the practice of mathematics."])

    def test_chunk_shorter_than_min_chars_is_held_back(self):
        sp = StablePrefix("zh", min_chars=5, stable_sec=1.5)
        commits = feed(sp, [(1, "各位"), (2, "各位同"), (3, "各位同事"), (4, "各位同事下")])
        self.assertEqual(commits, [])

    def test_finalize_returns_the_uncommitted_remainder_up_to_speech_end(self):
        sp = StablePrefix("zh", min_chars=2, stable_sec=1.5)
        feed(sp, [(1.0, "各位"), (1.5, "各位同"), (2.0, "各位同事"), (2.5, "各位同事下")])
        c = sp.finalize("各位同事下午好", speech_end=3.2)
        self.assertEqual((c.text, c.src_start, c.src_end), ("同事下午好", 1.0, 3.2))

    def test_finalize_after_asr_rewrote_committed_text_returns_the_whole_text(self):
        sp = StablePrefix("zh", min_chars=2, stable_sec=1.5)
        feed(sp, [(1.0, "各位"), (1.5, "各位同"), (2.0, "各位同事"), (2.5, "各位同事下")])
        c = sp.finalize("诸位同事", speech_end=3.0)
        self.assertEqual(c.text, "诸位同事")

    def test_state_is_cleared_after_finalize(self):
        sp = StablePrefix("zh", min_chars=2, stable_sec=1.5)
        feed(sp, [(1.0, "各位"), (1.5, "各位同"), (2.0, "各位同事"), (2.5, "各位同事下")])
        sp.finalize("各位同事下午好", speech_end=3.2)
        self.assertEqual(feed(sp, [(5.0, "今天"), (5.5, "今天我")]), [])
        c = sp.finalize("今天我们", speech_end=6.0)
        self.assertEqual((c.text, c.src_start), ("今天我们", 5.0))


if __name__ == "__main__":
    unittest.main()
