import unittest

from dragoman import mt_server


class ServingTest(unittest.TestCase):
    def test_the_right_model_on_the_port_is_reused(self):
        self.assertEqual(mt_server.verdict("/a/b/Hy-MT2-30B-A3B-Q4_K_M.gguf", "/x/Hy-MT2-30B-A3B-Q4_K_M.gguf"), "ok")

    def test_nothing_on_the_port_means_start_one(self):
        self.assertEqual(mt_server.verdict(None, "/x/model.gguf"), "start")

    def test_another_model_on_the_port_is_refused(self):
        self.assertEqual(mt_server.verdict("/q/Qwen3.5-35B.gguf", "/x/Hy-MT2-30B-A3B-Q4_K_M.gguf"), "wrong")

    def test_a_server_that_does_not_name_its_model_is_refused(self):
        self.assertEqual(mt_server.verdict("", "/x/model.gguf"), "wrong")

    def test_ensure_refuses_a_foreign_server_with_a_message_naming_both_models(self):
        with self.assertRaisesRegex(RuntimeError, "Qwen3.5-35B.gguf.*model.gguf"):
            mt_server.ensure(port=1, model="/x/model.gguf", serving=lambda port: "/q/Qwen3.5-35B.gguf")


class PidFileTest(unittest.TestCase):
    def test_stop_only_signals_a_process_that_is_a_llama_server(self):
        killed = []
        out = mt_server.stop(read_pid=lambda: 4242, command_of=lambda pid: "/usr/bin/python3", kill=killed.append)
        self.assertEqual((out, killed), ("not-ours", []))

    def test_stop_signals_the_recorded_llama_server(self):
        killed = []
        out = mt_server.stop(read_pid=lambda: 4242, command_of=lambda pid: "/m/tools/llama-b11064/llama-server",
                             kill=killed.append)
        self.assertEqual((out, killed), ("stopped", [4242]))

    def test_stop_without_a_record_does_nothing(self):
        self.assertEqual(mt_server.stop(read_pid=lambda: None, command_of=None, kill=None), "none")


class FilesPerPortTest(unittest.TestCase):
    def test_the_default_port_keeps_the_names_people_already_know(self):
        self.assertEqual(mt_server.pid_file(8090), "/tmp/dragoman-mt.pid")
        self.assertEqual(mt_server.log_file(8090), "/tmp/dragoman-mt.log")

    def test_another_port_gets_its_own_files(self):
        self.assertEqual(mt_server.pid_file(8190), "/tmp/dragoman-mt-8190.pid")
        self.assertEqual(mt_server.log_file(8190), "/tmp/dragoman-mt-8190.log")


if __name__ == "__main__":
    unittest.main()
