import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class SharedScriptsTest(unittest.TestCase):
    def test_the_page_and_the_extension_run_the_same_audio_code(self):
        # the extension has no build step, so it keeps copies; a fix made in one place only would
        # leave the other with the old jitter buffer
        for name in ("pcm.js", "capture-worklet.js", "player-worklet.js"):
            with open(os.path.join(ROOT, "extension", name), "rb") as a, \
                    open(os.path.join(ROOT, "src", "dragoman", "web", "js", name), "rb") as b:
                self.assertEqual(a.read(), b.read(), name)

    def test_every_file_the_service_offers_exists(self):
        from dragoman import webapp
        for path, (name, _) in webapp.STATIC.items():
            self.assertTrue(os.path.exists(os.path.join(webapp.WEB, name)), path)


if __name__ == "__main__":
    unittest.main()
