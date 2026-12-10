"""Start the llama-server that serves the configured MT model, unless it is already up."""
import subprocess
import time
import urllib.request

from dragoman.config import LLAMA_SERVER, MT_MODEL, MT_PORT, MT_URL


def alive():
    try:
        urllib.request.urlopen(MT_URL + "/health", timeout=2)
        return True
    except OSError:
        return False


def ensure():
    """Returns the Popen handle if this call started the server, else None."""
    if alive():
        return None
    log = open("/tmp/dragoman-mt.log", "w")
    proc = subprocess.Popen([LLAMA_SERVER, "-m", MT_MODEL, "-ngl", "99", "-c", "4096", "-np", "1",
                             "--host", "127.0.0.1", "--port", str(MT_PORT), "--temp", "0"],
                            stdout=log, stderr=subprocess.STDOUT)
    for _ in range(120):
        if alive():
            return proc
        time.sleep(1)
    proc.terminate()
    raise RuntimeError("llama-server did not start; see /tmp/dragoman-mt.log")
