import os
import unittest
from unittest import mock

from dragoman.config import product


class AsrTuningTest(unittest.TestCase):
    def test_default_asr_uses_the_validated_growth_gate_of_zero(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DRAGOMAN_ASR_DIR", None)
            self.assertEqual(product("zh")["min_growth"], 0)

    def test_opting_into_r2t2_applies_its_tuning(self):
        with mock.patch.dict(os.environ, {"DRAGOMAN_ASR_DIR": "/models/asr/r2t2-8bit"}):
            self.assertEqual(product("zh")["min_growth"], 4)
            self.assertEqual(product("en")["min_growth"], 10)


if __name__ == "__main__":
    unittest.main()
