import unittest

import numpy as np

from dragoman.r2t2_llama import R2T2LlamaRecognizer

PIECE = 16000


class PiecesTest(unittest.TestCase):
    def setUp(self):
        self.r = R2T2LlamaRecognizer.__new__(R2T2LlamaRecognizer)
        self.r.window = 8 * 16000
        self.r.piece = PIECE

    def test_the_tail_piece_always_carries_two_to_four_seconds(self):
        self.assertEqual([len(p) for p in self.r._pieces(np.zeros(2 * PIECE + 4000, np.float32))],
                         [PIECE, PIECE + 4000])
        self.assertEqual([len(p) for p in self.r._pieces(np.zeros(3 * PIECE, np.float32))],
                         [PIECE, 2 * PIECE])
        self.assertEqual([len(p) for p in self.r._pieces(np.zeros(3 * PIECE + 16, np.float32))],
                         [PIECE, PIECE, PIECE + 16])

    def test_short_audio_is_a_single_piece(self):
        self.assertEqual([len(p) for p in self.r._pieces(np.zeros(PIECE + 4000, np.float32))], [PIECE + 4000])

    def test_window_drops_whole_pieces_so_kept_boundaries_stay_cache_stable(self):
        pieces = self.r._pieces(np.zeros(9 * PIECE + 4000, np.float32))  # 9.25s > 8s window
        # two whole pieces dropped from the front (7.25s kept), boundaries unchanged
        self.assertEqual([len(p) for p in pieces], [PIECE] * 6 + [PIECE + 4000])


if __name__ == "__main__":
    unittest.main()
