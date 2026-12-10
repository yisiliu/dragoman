"""Imported for its effect: bench/ on sys.path, for the tests of the modules that live there
(the benchmark's own logic: latency, metrics, playback, pipeline, simbench, judge)."""
import os
import sys

BENCH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bench")
if BENCH not in sys.path:
    sys.path.insert(0, BENCH)
