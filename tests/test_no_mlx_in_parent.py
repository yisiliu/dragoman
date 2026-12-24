import os
import subprocess
import sys
import unittest


class ParentStaysMlxFreeTest(unittest.TestCase):
    def test_importing_the_orchestrators_does_not_load_mlx(self):
        # the TTS spawn worker hangs if the parent process has initialised MLX
        bench = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bench")
        code = (f"import sys; sys.path.insert(0, {bench!r});"
                "import pipeline, legacy_live, dragoman.api, dragoman.offline, dragoman.cli, dragoman.webapp, dragoman.jobs, dragoman.filejob, dragoman.media, dragoman.room, dragoman.rtc, bench;"
                "sys.exit(any(m == 'mlx' or m.startswith('mlx.') for m in sys.modules))")
        self.assertEqual(subprocess.run([sys.executable, "-c", code]).returncode, 0)


if __name__ == "__main__":
    unittest.main()
