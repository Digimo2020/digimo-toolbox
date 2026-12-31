import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apps.pulse import net  # noqa: E402

NATIVE = sys.platform in ("win32", "darwin")


class MeterTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.file = os.path.join(self.dir.name, "sub", "internet.json")
        self.meter = net.Meter(self.file)

    def tick(self, down, up, at, day="2026-12-29", name="en0"):
        self.meter.tick(name, down, up, at, day)

    def test_speed_is_the_difference_over_time(self):
        self.tick(1000, 100, 10)
        self.tick(5000, 300, 12)
        s = self.meter.status("2026-12-29")
        self.assertEqual(s["history"], [[2000, 100]])
        self.assertEqual(s["today"], {"down": 4000, "up": 200})

    def test_counter_that_starts_over_at_4_gb_is_not_lost(self):
        self.tick(2 ** 32 - 1000, 0, 10)
        self.tick(500, 0, 12)
        self.assertEqual(self.meter.status("2026-12-29")["today"]["down"], 1500)

    def test_counter_that_was_reset_adds_nothing(self):
        self.tick(9_000_000, 5000, 10)
        self.tick(100, 10, 12)
        self.assertEqual(self.meter.status("2026-12-29")["today"], {"down": 0, "up": 0})

    def test_another_connection_starts_a_new_count(self):
        self.tick(1000, 0, 10)
        self.tick(900_000, 0, 12, name="en1")
        self.tick(900_500, 0, 14, name="en1")
        self.assertEqual(self.meter.status("2026-12-29")["today"]["down"], 500)

    def test_no_connection_shows_zero(self):
        self.tick(1000, 0, 10)
        self.meter.tick(None, 0, 0, 12, "2026-12-29")
        self.assertEqual(self.meter.status("2026-12-29")["history"], [[0, 0]])

    def test_days_are_kept_and_the_last_30_are_added_up(self):
        self.tick(0, 0, 0, "2026-10-01")
        self.tick(7, 0, 2, "2026-10-01")
        self.tick(107, 0, 4, "2026-12-28")
        self.tick(1107, 0, 6, "2026-12-29")
        self.meter.save()
        s = net.Meter(self.file).status("2026-12-29")
        self.assertEqual((s["today"]["down"], s["month"]["down"]), (1000, 1100))

    def test_a_file_that_cannot_be_read_is_left_alone(self):
        os.makedirs(os.path.dirname(self.file))
        with open(self.file, "w") as f:
            f.write("half a fi")
        m = net.Meter(self.file)
        m.tick("en0", 0, 0, 0, "2026-12-29")
        m.tick("en0", 9, 0, 2, "2026-12-29")
        m.save()
        self.assertEqual(m.status("2026-12-29")["today"]["down"], 9)
        with open(self.file) as f:
            self.assertEqual(f.read(), "half a fi")

    def test_strange_values_in_the_file_do_not_stop_the_app(self):
        os.makedirs(os.path.dirname(self.file))
        with open(self.file, "w") as f:
            json.dump({"days": {"2026-12-29": "x"}, "tests": [5]}, f)
        s = net.Meter(self.file).status("2026-12-29")
        self.assertEqual((s["today"], s["tests"]), ({"down": 0, "up": 0}, []))

    def test_newest_test_first_and_only_the_last_20(self):
        for n in range(25):
            self.meter.add_test({"time": n, "down": n, "up": 1, "delay": None})
        tests = net.Meter(self.file).status("2026-12-29")["tests"]
        self.assertEqual((len(tests), tests[0]["time"]), (20, 24))


class ProgramsTest(unittest.TestCase):
    TEXT = ",bytes_in,bytes_out,\nGoogle Chrome H.2216,900,40,\nChat, the app.12,5,6,\nidle.3,0,0,\nbroken\n"

    def test_list_of_the_mac_is_read(self):
        self.assertEqual(net.parse_nettop(self.TEXT), {2216: ("Google Chrome H", 900, 40), 12: ("Chat, the app", 5, 6)})

    def test_helpers_count_for_their_app(self):
        helper = "/Applications/Google Chrome.app/Contents/Frameworks/X.framework/Helpers/Google Chrome Helper.app/Contents/MacOS/Google Chrome Helper"
        self.assertEqual(net.program_name(helper, "Google Chrome H"), "Google Chrome")
        self.assertEqual(net.program_name("/usr/libexec/language_server", "language_serv"), "language_server")
        self.assertEqual(net.program_name("C:\\Program Files\\App\\chrome.exe", "x"), "chrome")
        self.assertEqual(net.program_name("", "mDNSResponder"), "mDNSResponder")

    def amounts(self, *looks):
        p = net.Programs()
        with mock.patch.object(p, "_label", lambda pid, name: "Chrome" if pid in (1, 2) else name):
            return [p.amounts(found, at) for found, at in looks][-1]

    def test_speed_and_amount_since_the_first_look(self):
        rows = self.amounts(({1: ("a", 100, 0), 2: ("b", 50, 0), 3: ("Mail", 10, 10)}, 10),
                            ({1: ("a", 300, 0), 2: ("b", 50, 20), 3: ("Mail", 10, 10)}, 12))
        self.assertEqual(rows, [{"name": "Chrome", "down": 200, "up": 20, "down_rate": 100, "up_rate": 10}])

    def test_a_closed_connection_keeps_what_was_counted(self):
        rows = self.amounts(({3: ("Mail", 10, 0)}, 10), ({3: ("Mail", 90, 0)}, 12), ({3: ("Mail", 5, 0)}, 14), ({}, 16))
        self.assertEqual(rows, [{"name": "Mail", "down": 80, "up": 0, "down_rate": 0, "up_rate": 0}])

    def test_a_program_that_starts_later_counts_from_its_first_byte(self):
        self.assertEqual(self.amounts(({}, 10), ({3: ("Mail", 90, 0)}, 12))[0]["down"], 90)

    def test_windows_counts_connections(self):
        self.assertEqual(net.count_connections(["chrome", "Teams", "chrome"]),
                         [{"name": "chrome", "links": 2}, {"name": "Teams", "links": 1}])

    def test_windows_list_leaves_out_this_computer_itself(self):
        def link(pid, ip, status="ESTABLISHED"):
            return SimpleNamespace(pid=pid, status=status, raddr=SimpleNamespace(ip=ip) if ip else ())
        found = [link(1, "93.184.216.34"), link(2, "127.0.0.1"), link(3, None, "LISTEN"), link(None, "93.184.216.34")]
        p = net.Programs()
        with mock.patch.object(net, "MAC", False), mock.patch.object(net.psutil, "net_connections", return_value=found), \
                mock.patch.object(p, "_label", lambda pid, name: "app%d" % pid):
            self.assertEqual(p.list(), [{"name": "app1", "links": 1}])

    @unittest.skipUnless(NATIVE, "Windows and Mac only")
    def test_this_computer_answers(self):
        p = net.Programs()
        p.list()
        for row in p.list():
            self.assertTrue(row["name"])
        self.assertIn("online", net.connection())


class Server(BaseHTTPRequestHandler):
    """Stands in for the speed service."""
    code, got = 200, 0
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        n = int(self.path.split("bytes=")[1])
        self.send_response(self.code)
        self.send_header("Content-Length", str(n if self.code == 200 else 0))
        self.end_headers()
        try:
            while n > 0 and self.code == 200:
                n -= self.wfile.write(b"0" * min(n, 65536))
        except OSError:
            pass

    def do_POST(self):
        left = int(self.headers["Content-Length"])
        try:
            while left > 0:
                data = self.rfile.read(min(left, 65536))
                if not data:
                    return
                left -= len(data)
                Server.got += len(data)
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
        except OSError:
            pass

    def log_message(self, *_):
        pass


class Quiet(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, *_):
        pass


class SpeedTest(unittest.TestCase):
    def setUp(self):
        Server.code, Server.got = 200, 0
        self.server = Quiet(("127.0.0.1", 0), Server)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        for name, value in (("SERVER", "http://127.0.0.1:%d" % self.server.server_port), ("SECONDS", 0.6), ("WARM", 0.1)):
            patch = mock.patch.object(net, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def wait(self, test):
        end = time.time() + 15
        while test.status()["running"] and time.time() < end:
            time.sleep(0.02)
        self.assertFalse(test.status()["running"])
        return test.status()

    def test_measures_both_ways_and_hands_over_the_result(self):
        kept = []
        t = net.Test(kept.append)
        t.start()
        s = self.wait(t)
        self.assertIsNone(s["error"])
        self.assertGreater(kept[0]["down"], 0)
        self.assertGreater(kept[0]["up"], 0)
        self.assertGreaterEqual(kept[0]["delay"], 0)
        self.assertGreater(Server.got, 0)

    def test_never_uses_much_more_than_the_limit(self):
        kept = []
        with mock.patch.object(net, "LIMIT_DOWN", 3_000_000), mock.patch.object(net, "LIMIT_UP", 2_000_000):
            t = net.Test(kept.append)
            t.start()
            self.wait(t)
        self.assertLess(Server.got, 2_000_000 + net.WORKERS * net.CHUNK * 2)
        self.assertGreater(kept[0]["down"], 0)

    def test_stop_ends_it_and_keeps_nothing(self):
        kept = []
        with mock.patch.object(net, "SECONDS", 30), mock.patch.object(net, "LIMIT_DOWN", 10 ** 12):
            t = net.Test(kept.append)
            t.start()
            t.stop()
            s = self.wait(t)
        self.assertEqual((s["error"], kept), ("Stopped", []))

    def test_a_busy_service_is_said_in_plain_words(self):
        Server.code = 429
        kept = []
        t = net.Test(kept.append)
        t.start()
        self.assertEqual((self.wait(t)["error"], kept), (net.BUSY, []))

    def test_no_internet_is_said_in_plain_words(self):
        with mock.patch.object(net, "SERVER", "http://127.0.0.1:1"):
            t = net.Test(lambda r: self.fail("no result expected"))
            t.start()
            self.assertEqual(self.wait(t)["error"], net.NO_ANSWER)


if __name__ == "__main__":
    unittest.main()
