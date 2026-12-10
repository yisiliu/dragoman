import unittest

from dragoman.config import clone_setup


class CloneSetupTest(unittest.TestCase):
    def test_same_language_reference_keeps_its_transcript(self):
        self.assertEqual(clone_setup("me.wav", "我们等一下会在最后的时候看一下各国的反应。", "zh"),
                         ("me.wav", "我们等一下会在最后的时候看一下各国的反应。"))

    def test_cross_language_reference_drops_the_transcript(self):
        # x-vector cloning: measured steadier than ICL when the reference is in another language
        self.assertEqual(clone_setup("me.wav", "我们等一下会在最后的时候看一下各国的反应。", "en"), ("me.wav", None))

    def test_english_reference_for_english_output_keeps_its_transcript(self):
        self.assertEqual(clone_setup("me.wav", "Hello everyone, welcome.", "en"), ("me.wav", "Hello everyone, welcome."))

    def test_a_few_foreign_words_do_not_change_the_reference_language(self):
        text = "他说 I don't see 啊，就是说你们在这个实验室到底看到了什么呢"
        self.assertEqual(clone_setup("me.wav", text, "zh")[1], text)


if __name__ == "__main__":
    unittest.main()
