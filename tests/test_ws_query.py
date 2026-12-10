import unittest

from dragoman.ws_server import session_params

DEFAULTS = dict(direction="en", layout="dual", voices=None)


class SessionParamsTest(unittest.TestCase):
    def test_no_query_gives_the_server_defaults(self):
        self.assertEqual(session_params("/", DEFAULTS), (DEFAULTS, None))

    def test_the_query_overrides_them(self):
        params, err = session_params("/?direction=zh&layout=stereo&voices=speaker", DEFAULTS)
        self.assertIsNone(err)
        self.assertEqual(params, dict(direction="zh", layout="stereo", voices="speaker"))

    def test_an_unknown_direction_is_an_error_message_not_an_exception(self):
        params, err = session_params("/?direction=fr", DEFAULTS)
        self.assertIsNone(params)
        self.assertIn("direction", err)
        self.assertIn("fr", err)

    def test_an_unknown_layout_is_an_error(self):
        self.assertIn("layout", session_params("/?layout=5.1", DEFAULTS)[1])

    def test_an_unknown_voices_value_is_an_error_instead_of_silently_meaning_pool(self):
        self.assertIn("voices", session_params("/?voices=robot", DEFAULTS)[1])


class ControlTest(unittest.TestCase):
    def test_the_three_commands(self):
        from dragoman.ws_server import control
        self.assertEqual(control("EOS"), ("eos", None))
        self.assertEqual(control(" CANCEL\n"), ("cancel", None))
        self.assertEqual(control("DIRECTION zh-en"), ("direction", "zh-en"))

    def test_an_unknown_pair_or_word_is_named_back_and_not_obeyed(self):
        from dragoman.ws_server import control
        self.assertEqual(control("DIRECTION xx-yy"), ("unknown", "xx-yy"))
        self.assertEqual(control("PAUSE"), ("unknown", "PAUSE"))


if __name__ == "__main__":
    unittest.main()
