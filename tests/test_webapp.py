import unittest

from dragoman import webapp as w


class RequestTest(unittest.TestCase):
    def test_only_its_own_address_is_served(self):
        self.assertEqual(w.request_verdict("127.0.0.1:8780", "/"), ("serve", None))

    def test_localhost_is_sent_to_the_address_the_microphone_grant_belongs_to(self):
        self.assertEqual(w.request_verdict("localhost:8780", "/?e2e=en"), ("redirect", "http://127.0.0.1:8780/?e2e=en"))

    def test_any_other_host_is_refused(self):
        # a page elsewhere whose name resolves to 127.0.0.1 (DNS rebinding) arrives with its own Host
        for host in ("evil.example:8780", None, "", "127.0.0.1:9999", "127.0.0.1"):
            self.assertEqual(w.request_verdict(host, "/"), ("forbidden", None), host)

    def test_the_port_is_the_one_it_was_started_on(self):
        self.assertEqual(w.request_verdict("127.0.0.1:9000", "/", port=9000), ("serve", None))


class OriginTest(unittest.TestCase):
    def test_only_its_own_page_may_open_a_socket(self):
        self.assertTrue(w.origin_ok("http://127.0.0.1:8780"))
        for origin in (None, "", "null", "http://localhost:8780", "http://127.0.0.1:8781", "https://127.0.0.1:8780",
                       "http://evil.example"):
            self.assertFalse(w.origin_ok(origin), origin)


class CommandTest(unittest.TestCase):
    def test_the_commands(self):
        for name in ("install", "retry", "quit", "cast-stop"):
            self.assertEqual(w.command('{"do": "%s"}' % name), name)

    def test_anything_else_is_nothing(self):
        for raw in ("", "not json", "[]", '"install"', '{"do": "rm"}', '{"do": 1}', '{"other": "install"}'):
            self.assertIsNone(w.command(raw), raw)


class StaticTest(unittest.TestCase):
    def test_only_the_listed_files(self):
        self.assertEqual(w.STATIC["/"][1], "text/html; charset=utf-8")
        self.assertTrue(all(ctype == "text/javascript; charset=utf-8" for path, (_, ctype) in w.STATIC.items() if path != "/"))
        self.assertNotIn("/js/../cli.py", w.STATIC)
        self.assertNotIn("/js/x.js", w.STATIC)


class StateTest(unittest.TestCase):
    def setUp(self):
        self.seen = []
        self.s = w.State(self.seen.append)

    def test_with_everything_in_place_it_goes_on_to_start_the_translation_server(self):
        self.s.begin(dict(live_ready=True), missing_bytes=0, free_bytes=10)
        self.assertEqual(self.s.phase, "starting")
        self.assertTrue(self.s.mt_ready())
        self.assertEqual([x["phase"] for x in self.seen], ["starting", "ready"])

    def test_news_that_is_not_a_change_of_phase_does_not_start_the_translation_server_again(self):
        # a record recovered, or a glossary found, while the server loaded announced the state with
        # the phase still "starting": a second server was started, the first was stopped for it,
        # and the page said the translation had failed (2026-12-27)
        phases = []
        s = w.State(self.seen.append, phases.append)
        s.begin(dict(live_ready=True), missing_bytes=0, free_bytes=10)
        s.tell(files=[])
        s.tell(glossaries=[])
        self.assertEqual(phases, ["starting"])
        self.assertEqual(len(self.seen), 3)
        s.mt_ready()
        self.assertEqual(phases, ["starting", "ready"])

    def test_with_models_missing_it_waits_to_be_told(self):
        self.s.begin(dict(live_ready=False), missing_bytes=27, free_bytes=100)
        self.assertEqual(self.seen[-1], dict(kind="state", phase="need-setup", missing_bytes=27, free_bytes=100,
                                             error=None, failed_at=None, last=None, plan=None,
                                             busy=None, job=None, files=[], file_ready=False, cast=None, export=None, glossaries=[]))
        self.assertTrue(self.s.install())
        self.assertEqual(self.s.phase, "installing")

    def test_what_check_says_about_files_is_passed_on(self):
        self.s.begin(dict(live_ready=True, file_ready=True), missing_bytes=0, free_bytes=10)
        self.assertTrue(self.seen[-1]["file_ready"])

    def test_news_about_files_reaches_the_page_without_a_change_of_phase(self):
        self.s.begin(dict(live_ready=True), missing_bytes=0, free_bytes=10)
        self.s.tell(busy="job", job={"id": "x", "stage": "translate"})
        self.assertEqual((self.seen[-1]["phase"], self.seen[-1]["busy"], self.seen[-1]["job"]["stage"]),
                         ("starting", "job", "translate"))
        self.s.tell(busy=None)
        self.assertEqual(self.seen[-1]["job"]["stage"], "translate")   # what just ended stays to be shown

    def test_a_second_install_while_one_runs_changes_nothing(self):
        self.s.begin(dict(live_ready=False), 27, 100)
        self.s.install()
        n = len(self.seen)
        self.assertFalse(self.s.install())
        self.assertEqual(len(self.seen), n)

    def test_progress_is_kept_for_a_page_that_opens_later(self):
        self.s.begin(dict(live_ready=False), 27, 100)
        self.s.install()
        self.s.setup_event(dict(kind="plan", files=2, bytes=27))
        self.s.setup_event(dict(kind="progress", path="a", done=1, size=2, total_done=1))
        snap = self.s.snapshot()
        self.assertEqual((snap["plan"]["bytes"], snap["last"]["total_done"]), (27, 1))

    def test_a_retry_or_an_unpack_does_not_lose_how_far_the_download_is(self):
        self.s.begin(dict(live_ready=False), 27, 100)
        self.s.install()
        self.s.setup_event(dict(kind="progress", path="a", done=1, size=2, total_done=11))
        self.s.setup_event(dict(kind="retry", path="a", attempt=2, reason="timed out"))
        last = self.s.snapshot()["last"]
        self.assertEqual((last["kind"], last["total_done"], last["reason"]), ("retry", 11, "timed out"))

    def test_a_failure_says_which_step_it_was(self):
        self.s.begin(dict(live_ready=False), 27, 100)
        self.s.install()
        self.s.setup_event(dict(kind="failed", path="a", reason="no network"))
        self.assertEqual(self.s.snapshot()["failed_at"], "setup")
        self.s.install()
        self.s.setup_event(dict(kind="done"))
        self.s.mt_failed("llama-server did not start")
        self.assertEqual(self.s.snapshot()["failed_at"], "translation")

    def test_what_is_missing_can_be_measured_again(self):
        self.s.begin(dict(live_ready=False), 27, 10)
        self.s.measure(9, 30)
        snap = self.s.snapshot()
        self.assertEqual((snap["missing_bytes"], snap["free_bytes"]), (9, 30))

    def test_done_goes_on_to_starting_and_failed_can_be_retried(self):
        self.s.begin(dict(live_ready=False), 27, 100)
        self.s.install()
        self.s.setup_event(dict(kind="failed", path="a", reason="no network"))
        self.assertEqual((self.s.phase, self.s.snapshot()["error"]), ("failed", "a: no network"))
        self.assertTrue(self.s.install())
        self.s.setup_event(dict(kind="done"))
        self.assertEqual(self.s.phase, "starting")

    def test_a_translation_server_that_does_not_start_is_a_failure_with_its_reason(self):
        self.s.begin(dict(live_ready=True), 0, 10)
        self.s.mt_failed("llama-server did not start")
        self.assertEqual((self.s.phase, self.s.snapshot()["error"]), ("failed", "llama-server did not start"))

    def test_events_out_of_place_are_ignored(self):
        self.s.begin(dict(live_ready=False), 27, 100)
        self.assertFalse(self.s.mt_ready())
        self.assertFalse(self.s.setup_event(dict(kind="done")))
        self.assertEqual(self.s.phase, "need-setup")


class IdleTest(unittest.TestCase):
    def test_nobody_for_ten_minutes_ends_it(self):
        self.assertFalse(w.idle_expired("ready", 0, idle_since=0, now=599))
        self.assertTrue(w.idle_expired("ready", 0, idle_since=0, now=600))

    def test_a_page_that_is_open_keeps_it(self):
        self.assertFalse(w.idle_expired("ready", 1, idle_since=0, now=10_000))

    def test_a_file_being_worked_on_keeps_it_alive_with_no_page_open(self):
        for busy in ("upload", "job", "live"):
            self.assertFalse(w.idle_expired("ready", 0, idle_since=0, now=10_000, busy=busy), busy)

    def test_a_download_goes_on_with_the_page_closed(self):
        for phase in ("installing", "starting"):
            self.assertFalse(w.idle_expired(phase, 0, idle_since=0, now=10_000), phase)
        for phase in ("need-setup", "failed"):
            self.assertTrue(w.idle_expired(phase, 0, idle_since=0, now=10_000), phase)


if __name__ == "__main__":
    unittest.main()
