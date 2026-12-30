"""Moving a capture picture to the Recycle Bin: only pictures of the capture folder, never for good."""
import os
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from apps.snap import capture  # noqa: E402


class TrashTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = os.path.join(self.tmp.name, "Captures")
        os.makedirs(self.folder)
        self.pic = os.path.join(self.folder, "Capture 2026-12-23 10-00-00.png")
        Image.new("RGB", (8, 8), (1, 2, 3)).save(self.pic)

    def tearDown(self):
        self.tmp.cleanup()

    def test_inside(self):
        self.assertTrue(capture.inside(self.pic, self.folder))
        self.assertFalse(capture.inside(os.path.join(self.tmp.name, "other.png"), self.folder))
        self.assertFalse(capture.inside(os.path.join(self.folder, "..", "other.png"), self.folder))
        self.assertFalse(capture.inside(os.path.join(self.folder, "sub", "x.png"), self.folder))

    def test_refuses_a_file_outside_the_folder(self):
        other = os.path.join(self.tmp.name, "keep.png")
        Image.new("RGB", (4, 4)).save(other)
        with self.assertRaises(ValueError):
            capture.trash(other, self.folder)
        self.assertTrue(os.path.isfile(other))

    def test_refuses_other_file_types(self):
        txt = os.path.join(self.folder, "notes.txt")
        open(txt, "w").write("x")
        with self.assertRaises(ValueError):
            capture.trash(txt, self.folder)
        self.assertTrue(os.path.isfile(txt))

    def test_refuses_empty_and_missing(self):
        with self.assertRaises(ValueError):
            capture.trash("", self.folder)
        with self.assertRaises(ValueError):
            capture.trash(os.path.join(self.folder, "gone.png"), self.folder)

    @unittest.skipUnless(sys.platform == "win32", "uses the Windows Recycle Bin")
    def test_real_recycle_bin_windows(self):
        capture.trash(self.pic, self.folder)
        self.assertFalse(os.path.exists(self.pic))

    def make_more(self, n=3):
        out = []
        for i in range(n):
            path = os.path.join(self.folder, "Capture 2026-12-23 11-00-0%d.png" % i)
            Image.new("RGB", (8, 8), (i, 2, 3)).save(path)
            out.append(path)
        return out

    def test_all_pictures_lists_only_pngs_in_the_folder(self):
        self.make_more(2)
        open(os.path.join(self.folder, "notes.txt"), "w").close()
        os.makedirs(os.path.join(self.folder, "sub"))
        Image.new("RGB", (4, 4)).save(os.path.join(self.folder, "sub", "x.png"))
        names = sorted(os.path.basename(p) for p in capture.all_pictures(self.folder))
        self.assertEqual(len(names), 3)
        self.assertTrue(all(n.endswith(".png") for n in names))

    def test_many_are_refused_together_if_one_is_outside(self):
        other = os.path.join(self.tmp.name, "keep.png")
        Image.new("RGB", (4, 4)).save(other)
        with self.assertRaises(ValueError):
            capture.trash_many([self.pic, other], self.folder)
        self.assertTrue(os.path.isfile(self.pic) and os.path.isfile(other))

    def test_nothing_to_move_is_zero(self):
        self.assertEqual(capture.trash_many([], self.folder), 0)

    @unittest.skipUnless(sys.platform == "win32", "uses the Windows Recycle Bin")
    def test_clear_all_windows(self):
        self.make_more(3)
        self.assertEqual(len(capture.all_pictures(self.folder)), 4)
        n = capture.trash_many(capture.all_pictures(self.folder), self.folder)
        self.assertEqual(n, 4)
        self.assertEqual(capture.all_pictures(self.folder), [])


if __name__ == "__main__":
    unittest.main()
