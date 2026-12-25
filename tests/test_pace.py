import unittest

from dragoman.pace import Pace


class PaceTest(unittest.TestCase):
    def wait(self, p, seq, asked, waited):
        p.asked(seq, asked)
        return p.sounded(seq, asked + waited)

    def test_the_usual_half_second_is_not_slow(self):
        p = Pace()
        for i in range(8):
            self.assertIsNone(self.wait(p, i, i * 3.0, 0.5))
        self.assertFalse(p.slow)

    def test_one_long_wait_among_quick_ones_says_nothing(self):
        p = Pace()
        for i, w in enumerate([0.5, 0.5, 4.2, 0.6, 0.5, 0.5]):
            self.assertIsNone(self.wait(p, i, i * 3.0, w))

    def test_slow_is_said_once_when_most_of_the_last_five_waited_long(self):
        p = Pace()
        said = [self.wait(p, i, i * 3.0, w) for i, w in enumerate([0.5, 0.5, 2.0, 1.9, 2.3, 2.0, 2.1])]
        self.assertEqual(said, [None, None, None, None, True, None, None])
        self.assertTrue(p.slow)

    def test_it_takes_quick_waits_again_not_just_a_dip_to_say_it_is_over(self):
        p = Pace()
        for i in range(5):
            self.wait(p, i, i * 3.0, 2.0)
        said = [self.wait(p, 5 + i, 20 + i * 3.0, w) for i, w in enumerate([1.2, 1.3, 1.2, 0.5, 0.5, 0.6, 0.5])]
        self.assertEqual(said, [None] * 5 + [False, None])   # the median of five falls under 1.0 only at the sixth
        self.assertFalse(p.slow)

    def test_only_the_first_sound_of_a_unit_counts_and_strangers_are_ignored(self):
        p = Pace()
        p.asked(1, 0.0)
        p.sounded(1, 0.5)
        self.assertIsNone(p.sounded(1, 9.0))    # a later piece of the same unit
        self.assertIsNone(p.sounded(7, 9.0))    # never asked for
        self.assertEqual(p.waits, [0.5])

    def test_a_unit_that_has_had_no_sound_for_seconds_is_slow_before_it_ever_sounds(self):
        p = Pace()   # a voice that is stuck never reports a wait: with the GPU fully taken the first sound came after 6 s, the third after 63
        p.asked(1, 0.0)
        self.assertIsNone(p.late(2.9))
        self.assertIs(p.late(3.1), True)
        self.assertIsNone(p.late(4.0))          # said once
        self.assertTrue(p.slow)
        self.assertIsNone(p.sounded(1, 6.0))    # still slow: one wait is not five

    def test_with_nothing_to_say_for_a_while_the_notice_comes_down(self):
        p = Pace()   # the speaker stopped: the last judgement is not news any more
        for n in range(3):
            p.asked(n, n * 10.0)
            p.sounded(n, n * 10.0 + 5)
        self.assertTrue(p.slow)
        self.assertIsNone(p.late(34.0))
        self.assertIs(p.late(35.1), False)
        self.assertFalse(p.slow)
        p.asked(9, 60.0)
        self.assertIs(p.sounded(9, 65.0), True)   # still slow when the talk goes on: said again

    def test_while_a_unit_is_waited_for_the_notice_stays(self):
        p = Pace()
        for n in range(3):
            p.asked(n, n * 10.0)
            p.sounded(n, n * 10.0 + 5)
        p.asked(3, 30.0)
        self.assertIsNone(p.late(60.0))
        self.assertTrue(p.slow)

    def test_a_cancelled_unit_is_not_waited_for(self):
        p = Pace()
        p.asked(1, 0.0)
        p.asked(2, 0.1)
        p.forget(1)
        self.assertIsNone(p.late(2.0))
        p.forget(2)
        self.assertIsNone(p.late(60.0))
        self.assertFalse(p.slow)

    def test_two_threads_at_once_do_not_trip_over_each_other(self):
        import threading
        p, bad = Pace(), []   # the controller asks and looks for late ones while the voice's reader reports sounds

        def reader():
            try:
                for i in range(20000):
                    p.sounded(i, i + 0.5)
            except Exception as e:
                bad.append(e)
        th = threading.Thread(target=reader)
        th.start()
        for i in range(20000):
            p.asked(i, float(i))
            p.late(float(i))
        th.join()
        self.assertEqual(bad, [])

    def test_a_unit_that_never_sounds_and_is_forgotten_does_not_leave_the_notice_up(self):
        p = Pace()
        p.asked(1, 0.0)
        self.assertTrue(p.late(3.1))
        self.assertIs(p.forget(1), False)   # it failed or was cancelled: nothing is waited for, and no wait was slow
        self.assertFalse(p.slow)

    def test_a_first_unit_that_was_late_is_over_once_it_sounds(self):
        p = Pace()
        p.asked(1, 0.0)
        self.assertTrue(p.late(3.5))
        self.assertIsNone(p.sounded(1, 4.0))
        p.asked(2, 5.0)
        self.assertIsNone(p.sounded(2, 5.5))
        p.asked(3, 6.0)
        self.assertIs(p.sounded(3, 6.5), False)   # one slow start (a voice used for the first time) is not a slow computer

    def test_stuck_then_really_slow_stays_up(self):
        p = Pace()
        for n in range(3):
            p.asked(n, n * 10.0)
            p.late(n * 10.0 + 4)
            p.sounded(n, n * 10.0 + 5)
        self.assertTrue(p.slow)

    def test_too_few_units_say_nothing(self):
        p = Pace()
        self.assertEqual([self.wait(p, i, i * 3.0, 3.0) for i in range(2)], [None, None])


if __name__ == "__main__":
    unittest.main()
