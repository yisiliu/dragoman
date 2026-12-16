import unittest

from dragoman.asr_worker import _backend_of


class BackendOfTest(unittest.TestCase):
    def test_model_directories_map_to_their_loaders(self):
        self.assertEqual(_backend_of("/m/asr/r2t2-8bit", "x"), "r2t2")
        self.assertEqual(_backend_of("/m/asr/nemotron-560ms", "x"), "nemotron")
        self.assertEqual(_backend_of("/m/asr/x-asr-480ms", "x"), "xasr")
        self.assertEqual(_backend_of("/m/asr/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8", "x"), "parakeet-tdt")
        self.assertEqual(_backend_of("/m/asr/parakeet-unified-560ms", "x"), "x")
        self.assertEqual(_backend_of("/m/asr/sherpa-onnx-streaming-paraformer-bilingual-zh-en", "x"), "paraformer")

    def test_unknown_directory_keeps_the_configured_backend(self):
        self.assertEqual(_backend_of("/m/asr/something", "zipformer"), "zipformer")


if __name__ == "__main__":
    unittest.main()
