"""Is the voice keeping up? The wait between a unit being handed to the voice and its first sound.

On a GPU with nothing else on it that wait is about half a second (a 117 s classroom clip, zh->en,
one run each, 2026-12-25: median 0.52 s, longest 1.0 s; with a cloned voice 0.56 s). With something
else working the same GPU it was 1.97 s (longest 4.2 s), and 2.31 s in the run of 12-12 that first
showed it: the interpretation then trails by seconds while the queue of sound to play stays empty,
so nothing else in the session notices. The thresholds sit between those two."""
import threading
from statistics import median

SLOW, FINE, LAST, LEAST = 1.5, 1.0, 5, 3
QUIET = 10.0  # nothing asked and nothing sounded for this long: the notice comes down, the talk has stopped
STUCK = 3.0   # a unit with no sound yet after this long: with the GPU taken whole the first sound came after 6 s, the third after 63


class Pace:
    def __init__(self):
        self.waits = []      # of the last units, in seconds
        self.slow = False
        self._stuck = False   # `slow` was raised by late(), not by the waits
        self._last = 0.0      # when a unit was last asked for or sounded
        self._asked = {}
        self._lock = threading.Lock()   # asked() and late() come from the controller's thread, sounded() from the voice's reader

    def asked(self, seq, now):
        with self._lock:
            self._asked[seq] = self._last = now

    def sounded(self, seq, now):
        """The first sound of a unit. -> True / False when `slow` has just changed, else None."""
        with self._lock:
            return self._sounded(seq, now)

    def _sounded(self, seq, now):
        mine = [s for s in self._asked if s <= seq]   # with it, any unit before it that never sounded: said in one go with this one, or cancelled
        if seq not in self._asked:
            return None
        at = min(self._asked.pop(s) for s in mine)
        self._last = now
        self.waits = (self.waits + [now - at])[-LAST:]
        return self._judge()

    def _judge(self):
        was, stuck, self._stuck = self.slow, self._stuck, False
        if len(self.waits) < LEAST and not stuck:
            return None                # too few to say
        if not self.waits:
            self.slow = False          # what late() raised never sounded and is gone
        else:                          # after late(), the few waits there are decide
            self.slow = median(self.waits) >= (FINE if was else SLOW)   # it ends only when the waits are short again
        return self.slow if self.slow != was else None

    def late(self, now):
        """Called between units: a voice that is stuck reports no wait at all. -> True once, when
        a unit has gone STUCK seconds without its first sound; False when `slow` ends because
        nothing has been said for QUIET seconds; else None."""
        with self._lock:
            if self.slow and not self._asked and now - self._last >= QUIET:
                self.slow = self._stuck = False
                return False
            if self.slow or not self._asked or now - min(self._asked.values()) < STUCK:
                return None
            self.slow = self._stuck = True
            return True

    def forget(self, upto):
        """Units numbered up to `upto` were cancelled or failed: no sound will come for them.
        -> False when that ends a `slow` that only they had raised, else None."""
        with self._lock:
            for seq in [s for s in self._asked if s <= upto]:
                del self._asked[seq]
            if self._stuck and not self._asked:
                return self._judge()
            return None
