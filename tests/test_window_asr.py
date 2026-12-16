import unittest

import numpy as np

from dragoman.window_asr import SR, WindowRecognizer, sentence_end


def toks(text):
    """"Be firm. Cultural" -> [" Be", " firm", ".", " Cultural"]: one token a word, punctuation its own."""
    out = []
    for w in text.split():
        body = w.rstrip(".?!,")
        out.append(" " + body)
        if body != w:
            out.append(w[len(body):])
    return out


class SentenceEnd(unittest.TestCase):
    def test_a_closed_sentence_the_model_has_gone_past(self):
        t = toks("Stand your ground. Cultural differences or")
        self.assertEqual(t[sentence_end(t)], ".")

    def test_the_last_full_stop_is_not_trusted(self):
        self.assertIsNone(sentence_end(toks("Stand your ground.")))
        self.assertIsNone(sentence_end(toks("Stand your ground. Cultural")))   # one word is not "gone past"

    def test_abbreviations_and_decimals_do_not_close(self):
        self.assertIsNone(sentence_end([" by", " 11", ":", "35", " p", ".", "m", ".", " on", " the", " same"]))
        self.assertIsNone(sentence_end([" costs", " 12", ".", "5", " dollars", " a", " day"]))

    def test_the_last_of_several(self):
        t = toks("One two. Three four. Five six seven")
        self.assertEqual(sentence_end(t), 5)


class Fake(WindowRecognizer):
    """The model is a script: (seconds, word) pairs on the stream's clock; a pass returns the words that began
    before the window's end, with a full stop after the last one, as the real model closes whatever it gets."""

    def __init__(self, words, **kw):
        self.words = words
        self.setup(**kw)
        self.windows = []

    def transcribe(self, audio, offset):
        a, b = offset / SR, (offset + len(audio)) / SR
        self.windows.append((round(a, 2), round(b, 2)))
        tokens, times = [], []
        for t, w in self.words:
            if a <= t < b:
                for tok in toks(w):
                    tokens.append(tok)
                    times.append(t - a)
        if tokens and tokens[-1] not in (".", "?"):
            tokens.append(".")
            times.append(times[-1])
        return tokens, times


def run(rec, seconds):
    """Feed silence-shaped audio in 100ms chunks; -> [(time, kind, text)] as asr_events would see them."""
    s, out, last = rec.create_stream(), [], ""
    for i in range(int(seconds * 10)):
        s.accept_waveform(SR, np.zeros(1600, np.float32))
        while rec.is_ready(s):
            rec.decode_stream(s)
        text = rec.get_result(s)
        if text != last:
            out.append((round((i + 1) / 10, 1), "partial", text))
            last = text
        if rec.is_endpoint(s):
            out.append((round((i + 1) / 10, 1), "final", rec.final_result(s)))
            rec.reset(s)
            last = ""
    return out


WORDS = [(0.5, "Stand"), (0.8, "your"), (1.1, "ground."), (1.6, "Cultural"), (2.0, "differences"), (2.4, "or"), (2.8, "not.")]


class Window(unittest.TestCase):
    def test_partials_grow_and_carry_no_closing_stop_mid_speech(self):
        ev = run(Fake(WORDS, step=0.5, pause=1.0, stop_age=0.0), 2.0)
        texts = [t for _, k, t in ev if k == "partial"]
        self.assertEqual(texts[:2], ["Stand your", "Stand your ground"])
        self.assertTrue(all(not t.endswith(".") for t in texts), texts)

    def test_a_passed_sentence_is_frozen_and_its_audio_dropped(self):
        rec = Fake(WORDS, step=0.5, pause=1.0, stop_age=0.0)
        ev = run(rec, 3.0)
        self.assertIn("Stand your ground. Cultural differences or", [t for _, _, t in ev])
        self.assertGreater(rec.windows[-1][0], 1.1)    # the window no longer starts at 0
        self.assertLess(rec.windows[-1][0], 1.6)       # and was cut before the next sentence's first word

    def test_the_utterance_ends_a_pause_after_the_last_word_with_its_full_stop(self):
        ev = run(Fake(WORDS, step=0.5, pause=1.0, stop_age=0.0), 6.0)
        finals = [(t, x) for t, k, x in ev if k == "final"]
        self.assertEqual([x for _, x in finals], ["Stand your ground. Cultural differences or not."])
        self.assertGreaterEqual(finals[0][0], 3.8)
        self.assertLessEqual(finals[0][0], 4.6)

    def test_the_full_stop_is_believed_once_the_last_word_is_old(self):
        ev = run(Fake(WORDS, step=0.5, pause=5.0, stop_age=0.5), 4.4)
        self.assertEqual(ev[-1][1:], ("partial", "Stand your ground. Cultural differences or not."))
        self.assertLessEqual(ev[-1][0], 3.6)

    def test_what_follows_the_last_word_survives_the_reset(self):
        late = WORDS + [(3.6, "Popular"), (3.9, "sports")]   # begun, but in no pass yet, when the pause rule fires at 3.8
        rec = Fake(late, step=0.5, pause=1.0, stop_age=0.0)
        ev = run(rec, 8.0)
        self.assertEqual([x for _, k, x in ev if k == "final"][0], "Stand your ground. Cultural differences or not.")
        self.assertIn("Popular sports", [x for _, _, x in ev])

    def test_silence_does_not_grow_the_window(self):
        rec = Fake([(20.5, "Hello")], step=0.5, pause=1.0, stop_age=0.0)
        run(rec, 21.0)
        self.assertLess(max(b - a for a, b in rec.windows), 2.0)


if __name__ == "__main__":
    unittest.main()
