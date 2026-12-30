import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apps.shift import engine  # noqa: E402
from apps.pulse import pulse   # noqa: E402

NATIVE = sys.platform in ("win32", "darwin")
OLD = time.time() - 30 * 24 * 3600


class PulseTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.top = os.path.realpath(self.dir.name)
        self.bin = os.path.join(self.top, "bin")            # stands in for the Trash
        os.mkdir(self.bin)
        self.moved = []

    def tearDown(self):
        self.dir.cleanup()

    def make(self, name, data=b"x" * 5000, old=True):
        path = os.path.join(self.top, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        if old:
            os.utime(path, (OLD, OLD))
            os.utime(os.path.dirname(path), (OLD, OLD))
        return path

    def to_bin(self, path):
        self.moved.append(path)
        os.rename(path, os.path.join(self.bin, str(len(self.moved))))

    def search(self, folder):
        c = pulse.Cleaner()
        c.start(folder)
        c.now["thread"].join(30)
        self.assertIsNone(c.status()["error"])
        return c

    # -- what the computer says --
    @unittest.skipUnless(NATIVE, "Windows and Mac only")
    def test_this_computer(self):
        got = pulse.computer()
        rows = {label: value for g in got["groups"] for label, value in g["rows"]}
        self.assertTrue(rows["System"])
        self.assertTrue(rows["Processor"])
        self.assertIn("GB", rows["Memory"])
        self.assertGreaterEqual(len(got["links"]), 2)

    @unittest.skipUnless(NATIVE, "Windows and Mac only")
    def test_these_drives(self):
        got = pulse.drives()
        self.assertTrue(got)
        for d in got:
            self.assertGreater(d["total"], 0)
            self.assertIn(d["health"], ("good", "watch", "bad", ""))

    def test_windows_answer(self):
        parts, links = pulse.windows_parts({
            "system": {"Manufacturer": "ASUS", "Model": "System Product Name"}, "board": {"Manufacturer": "ASUSTeK", "Product": "PRIME Z690-P"},
            "bios": {"Manufacturer": "AMI", "SMBIOSBIOSVersion": "2004", "Day": "2024-01-02"}, "os": {"Caption": "Microsoft Windows 11 Pro", "BuildNumber": "26100"},
            "cpu": {"Name": "Intel(R) Core(TM) i7-12700K", "NumberOfCores": 12}, "slots": 4,
            "ram": [{"Capacity": 17179869184, "Speed": 4800, "ConfiguredClockSpeed": 5200}] * 2,
            "gpu": [{"Name": "NVIDIA GeForce RTX 3070", "DriverVersion": "32.0", "Day": "2026-01-05"}],
            "chipset": ["Intel(R) Z690 Chipset LPC/eSPI Controller"], "trouble": ["Unknown device"]})
        rows = [r for _, rows in parts for r in rows]
        self.assertIn(("Memory", "32 GB · 5200 MHz · 2 of 4 slots"), rows)
        self.assertIn(("Mainboard", "ASUSTeK · PRIME Z690-P"), rows)
        self.assertIn(("Chipset", "Intel(R) Z690 Chipset LPC/eSPI Controller"), rows)
        self.assertIn(("Problem", "Unknown device"), rows)
        self.assertEqual([name for name, _ in links], ["Update", "Windows 11", "ASUS", "NVIDIA", "Intel"])

    def test_log_errors_make_a_good_drive_watched(self):
        d = {"disks": [{"Id": "1", "Name": "WD_BLACK", "Kind": "SSD", "Health": "Healthy", "Bus": "NVMe"}],
             "more": [{"Id": "1", "Style": "GPT", "Firmware": "731100WD", "System": True}],
             "vols": [{"Letter": "D", "Label": "TLG", "Fs": "NTFS"}],
             "parts": [{"Letter": "", "Id": "1", "Size": 16000000, "Type": "Reserved"}, {"Letter": "D", "Id": "1", "Size": 2000000000000, "Type": "Basic"},
                       {"Letter": "", "Id": "1", "Size": 100000000, "Type": "System"}],
             "log": [{"T": "2026-12-26T17:55:02", "M": "The system failed to flush data to the transaction log. Corruption may occur in VolumeId: D:, DeviceName: x"},
                     {"T": "2026-12-26T18:40:49", "M": "An error was detected on device \\Device\\Harddisk1\\DR1 during a paging operation."},
                     {"T": "2026-12-26T18:41:00", "M": "An error was detected on device \\Device\\Harddisk7\\DR7 during a paging operation."}]}
        with mock.patch.object(engine, "drive_info", return_value={"name": "D:", "path": "D:\\", "total": 2, "free": 1, "used": 1}):
            got = pulse.windows_drives(d, ["D:\\"])[0]
        self.assertEqual(got["health"], "watch")
        self.assertEqual(got["problems"], {"count": 2, "last": "2026-12-26T18:40:49", "many": False})
        self.assertEqual([(p["letter"], p["kind"], p["label"], p["fs"]) for p in got["parts"]], [("", "Reserved", "", ""), ("D", "Data", "TLG", "NTFS"), ("", "Boot files", "", "")])
        self.assertEqual((got["bus"], got["style"], got["system"], got["disk"]), ("NVMe", "GPT", True, 1))

    def test_quiet_log_keeps_a_good_drive_good(self):
        d = {"disks": [{"Id": "0", "Name": "S", "Kind": "SSD", "Health": "Healthy"}], "parts": [{"Letter": "C", "Id": "0", "Size": 5, "Type": "Basic"}], "log": []}
        with mock.patch.object(engine, "drive_info", return_value={"name": "C:", "path": "C:\\", "total": 2, "free": 1, "used": 1}):
            self.assertEqual(pulse.windows_drives(d, ["C:\\"])[0]["health"], "good")

    def test_help_links_and_tips(self):
        d = {"system": {"Manufacturer": "ASUS", "Model": "System Product Name"}, "board": {"Manufacturer": "ASUSTeK", "Product": "ROG STRIX B660-G GAMING WIFI"},
             "bios": {"Day": "2023-09-11"}, "gpu": [{"Name": "Parsec Virtual Display Adapter"}, {"Name": "NVIDIA GeForce RTX 4090", "DriverVersion": "32", "Day": "2026-01-05"}],
             "trouble": [{"Name": "PCI Device", "ConfigManagerErrorCode": 28, "HW": "PCI\\VEN_8086&DEV_7ACE&SUBSYS_1"}, {"Name": "", "HW": "ACPI\\VEN_INTC&DEV_1056"}]}
        got = pulse.windows_help(d, today=__import__("datetime").date(2026, 12, 26))
        board = got["rows"]["Mainboard|ASUSTeK · ROG STRIX B660-G GAMING WIFI"]
        self.assertEqual(board[0][0], "ASUS support")
        self.assertIn("site%3Aasus.com", board[0][1])
        self.assertIn("ROG+STRIX+B660-G", board[0][1])
        self.assertNotIn("Parsec", " ".join(got["rows"]))
        self.assertEqual(got["rows"]["Graphics|NVIDIA GeForce RTX 4090"][0][0], "NVIDIA drivers")
        problem = got["rows"]["Problem|PCI Device · 8086:7ACE"]
        self.assertEqual(problem[0], ["Identify", "https://devicehunt.com/search/type/pci/vendor/8086/device/7ACE"])
        self.assertEqual(problem[1][0], "Intel drivers")
        self.assertIn("Problem|Unknown device · INTC1056", got["rows"])
        self.assertEqual([(t["id"], t.get("n") or t.get("months")) for t in got["tips"]], [("missing", 2), ("gpu", 12), ("bios", 40)])

    def test_every_help_link_is_a_page_or_a_settings_page(self):
        got = pulse.windows_help({"board": {"Manufacturer": "Gigabyte", "Product": "B550"}, "trouble": [{"Name": "x", "HW": "USB\\VID_046D&PID_C52B"}]})
        for links in list(got["rows"].values()) + [t["links"] for t in got["tips"]]:
            for _, address in links:
                self.assertTrue(address.startswith(("https://", "ms-settings:")), address)

    def test_windows_without_answers(self):
        parts, links = pulse.windows_parts({})
        self.assertFalse([v for _, rows in parts for _, v in rows if v])
        self.assertEqual(len(links), 2)

    def test_health(self):
        self.assertEqual(pulse._verdict("good", 6, 0), "good")
        self.assertEqual(pulse._verdict("good", 95, 0), "watch")
        self.assertEqual(pulse._verdict("good", 5, 3), "watch")
        self.assertEqual(pulse._verdict("bad", 0, 0), "bad")
        self.assertEqual(pulse._verdict("", None, None), "")

    def test_speed_leaves_nothing_behind(self):
        with mock.patch.object(pulse, "LIMIT", 16 * 1024 * 1024), mock.patch.object(engine, "same_drive", return_value=False):
            got = pulse.speed(self.top)
        self.assertGreater(got["write"], 0)
        self.assertGreater(got["read"], 0)
        self.assertEqual(os.listdir(self.top), ["bin"])

    # -- cleaning --
    def test_junk_must_be_a_week_old(self):
        self.make("cache/old/a")
        self.make("cache/mixed/old")
        self.make("cache/mixed/new", old=False)
        self.make("cache/new", old=False)
        self.make("cache/com.apple.thing/a")
        self.make("cache/_MEI123/a")
        found = pulse.find_junk(lambda *a: None, threading.Event(), [("Caches", os.path.join(self.top, "cache")), ("Logs", ""), ("Logs", "/no/such")])
        self.assertEqual([(k["name"], k["bytes"], [os.path.basename(p) for p, _ in k["paths"]]) for k in found], [("Caches", 5000, ["old"])])

    def test_twins(self):
        self.make("f/a.jpg")
        self.make("f/sub/b.jpg")
        self.make("f/other.jpg", b"y" * 5000)
        self.make("f/late.jpg", b"x" * 4999 + b"z")          # same size, different at the very end
        self.make("f/small1", b"1")
        self.make("f/small2", b"1")
        self.make("f/My.app/a.jpg")
        self.make("f/.hidden/a.jpg")
        found = self.search(os.path.join(self.top, "f")).status()["found"]
        self.assertEqual([sorted(os.path.basename(f["path"]) for f in g["files"]) for g in found], [["a.jpg", "b.jpg"]])

    def test_big_files_are_compared_to_the_end(self):
        self.make("f/a", b"x" * 300000 + b"1")
        self.make("f/b", b"x" * 300000 + b"2")
        self.assertEqual(self.search(os.path.join(self.top, "f")).status()["found"], [])

    def test_one_copy_always_stays(self):
        a, b, c = self.make("f/a"), self.make("f/b"), self.make("f/c")
        cleaner = self.search(os.path.join(self.top, "f"))
        with mock.patch.object(pulse, "trash", self.to_bin):
            self.assertEqual(cleaner.clean_twins([a, b, c])["moved"], 0)
            self.assertEqual(cleaner.clean_twins([a, b]), {"moved": 2, "bytes": 10000, "kept": 0})
            self.assertEqual(cleaner.clean_twins([c])["moved"], 0)
        self.assertTrue(os.path.exists(c))

    def test_changed_or_unknown_files_stay(self):
        a, b, mine = self.make("f/a"), self.make("f/b"), self.make("mine")
        cleaner = self.search(os.path.join(self.top, "f"))
        self.make("f/b", b"new words", old=False)
        with mock.patch.object(pulse, "trash", self.to_bin):
            self.assertEqual(cleaner.clean_twins([b, mine])["moved"], 0)
            self.assertEqual(cleaner.clean_twins([a])["moved"], 0)       # b is no longer a copy, so a is the only one
        self.assertEqual(self.moved, [])

    def test_only_chosen_junk_moves(self):
        a, b = self.make("one/a"), self.make("two/b")
        cleaner = pulse.Cleaner()
        with mock.patch.object(pulse, "junk_places", lambda: [("Caches", os.path.dirname(a)), ("Logs", os.path.dirname(b))]):
            cleaner.start()
            cleaner.now["thread"].join(30)
        self.assertNotIn(a, str(cleaner.status()))
        with mock.patch.object(pulse, "trash", self.to_bin):
            self.assertEqual(cleaner.clean_junk(["Logs"]), {"moved": 1, "bytes": 5000, "kept": 0})
        self.assertEqual(self.moved, [b])

    @unittest.skipUnless(sys.platform == "win32", "Recycle Bin")
    def test_recycle_bin(self):
        path = self.make("to the bin é.txt")
        pulse.trash(path)
        self.assertFalse(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()
