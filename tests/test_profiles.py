import os
import unittest
from unittest import mock

from dragoman.profiles import profile


class ProfileTest(unittest.TestCase):
    def test_live_profile_is_the_shipped_product_config(self):
        p = profile("live", "en")
        self.assertEqual(p["decision"], "la")
        self.assertTrue(p["asr_dir"].endswith("nemotron-560ms"))
        self.assertTrue(p["mt_model"].endswith("Hy-MT2-30B-A3B-Q4_K_M.gguf"))

    def test_offline_profile_uses_the_accurate_gpu_asr_and_sentence_translation(self):
        p = profile("offline", "zh")
        self.assertTrue(p["asr_dir"].endswith("r2t2-8bit"))
        self.assertEqual(p["decision"], "sentence")

    def test_direction_picks_the_asr_model(self):
        self.assertTrue(profile("live", "zh")["asr_dir"].endswith("x-asr-480ms"))

    def test_asr_dir_env_switches_the_live_model_together_with_its_tuning(self):
        with mock.patch.dict(os.environ, {"DRAGOMAN_ASR_DIR": "/m/asr/r2t2-8bit"}):
            p = profile("live", "en")
            self.assertEqual(p["asr_dir"], "/m/asr/r2t2-8bit")
            self.assertEqual(p["min_growth"], 10)
            self.assertTrue(profile("offline", "en")["asr_dir"].endswith("r2t2-8bit"))

    def test_the_bench_pipeline_takes_every_product_key_and_no_defaults_of_its_own(self):
        from dragoman.config import product
        import benchpath  # noqa: F401
        from pipeline import LEGACY_SENTENCE, run_pipeline
        self.assertEqual(set(LEGACY_SENTENCE), set(product("en")))
        with self.assertRaises(TypeError):
            run_pipeline("x.wav", "en", "tts", "o.wav", "log", holdbak=1)

    def test_bench_pipeline_and_live_profile_name_the_same_asr_models(self):
        from dragoman import config
        for d in ("en", "zh"):
            self.assertEqual(profile("live", d)["asr_dir"], config.LIVE_ASR[d])

    def test_unknown_mode_is_an_error(self):
        with self.assertRaises(KeyError):
            profile("batch", "en")


if __name__ == "__main__":
    unittest.main()
