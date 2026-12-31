import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apps.snap import annotate  # noqa: E402


class AnnotateTest(unittest.TestCase):
    def test_norm_rect_any_order(self):
        self.assertEqual(annotate.norm_rect((50, 60), (10, 20)), (10, 20, 50, 60))

    def test_constrain_line_snaps_to_45(self):
        x, y = annotate.constrain("line", (0, 0), (100, 8))        # nearly flat
        self.assertAlmostEqual(y, 0, places=6)
        self.assertAlmostEqual(x, math.hypot(100, 8), places=6)
        x, y = annotate.constrain("arrow", (0, 0), (50, 60))        # near 45 degrees
        self.assertAlmostEqual(x, y, places=6)

    def test_constrain_box_is_square(self):
        self.assertEqual(annotate.constrain("box", (10, 10), (110, 40)), (110, 110))
        self.assertEqual(annotate.constrain("circle", (10, 10), (-30, 20)), (-30, 50))

    def test_long_enough(self):
        self.assertTrue(annotate.long_enough("dot", (1, 1), (1, 1)))
        self.assertTrue(annotate.long_enough("text", (1, 1), (1, 1)))
        self.assertFalse(annotate.long_enough("arrow", (1, 1), (3, 2)))
        self.assertTrue(annotate.long_enough("box", (1, 1), (20, 2)))

    def test_arrow_head(self):
        h = annotate.arrow_head((0, 0), (100, 0), head_len=20, half_w=9)
        self.assertEqual(h["tip"], (100, 0))
        self.assertEqual(h["base"], (80, 0))
        self.assertEqual(sorted([round(h["left"][1]), round(h["right"][1])]), [-9, 9])
        short = annotate.arrow_head((0, 0), (10, 0), head_len=20)
        self.assertEqual(short["base"], (0, 0))                      # head shrinks to fit

    def test_text_color(self):
        self.assertEqual(annotate.text_color((255, 255, 255)), (17, 18, 20))
        self.assertEqual(annotate.text_color((239, 68, 68)), (255, 255, 255))

    def test_callout_above_by_default(self):
        c = annotate.callout_layout((200, 200), 80, 20, (0, 0, 400, 300))
        x, y, w, h = c["rect"]
        self.assertFalse(c["below"])
        self.assertLess(y + h, 200)
        self.assertEqual(c["tail"][1], (200, 200))
        self.assertAlmostEqual(c["tail"][0][1], y + h)               # tail starts on the bottom edge

    def test_callout_flips_below_near_top(self):
        c = annotate.callout_layout((100, 20), 80, 20, (0, 0, 400, 300))
        x, y, w, h = c["rect"]
        self.assertTrue(c["below"])
        self.assertGreater(y, 20)
        self.assertAlmostEqual(c["tail"][0][1], y)                   # tail starts on the top edge

    def test_callout_stays_inside_picture(self):
        clip = (0, 0, 300, 200)
        for anchor in [(295, 100), (5, 100), (150, 5), (150, 195)]:
            x, y, w, h = annotate.callout_layout(anchor, 90, 22, clip)["rect"]
            self.assertGreaterEqual(x, 0)
            self.assertGreaterEqual(y, 0)
            self.assertLessEqual(x + w, 300)
            self.assertLessEqual(y + h, 200)

    def test_shape_bounds_cover_the_shape(self):
        l, t, r, b = annotate.shape_bounds({"p0": (50, 60), "p1": (10, 20)})
        self.assertLess(l, 10)
        self.assertLess(t, 20)
        self.assertGreater(r, 50)
        self.assertGreater(b, 60)


class MoveNoteTest(unittest.TestCase):
    BOX = (0, 0, 300, 200)

    def test_each_kind_can_be_grabbed(self):
        line = {"kind": "line", "p0": (10, 10), "p1": (110, 110)}
        self.assertTrue(annotate.hit_shape(line, (60, 65)))
        self.assertFalse(annotate.hit_shape(line, (100, 20)))
        box = {"kind": "box", "p0": (110, 90), "p1": (50, 50)}
        self.assertTrue(annotate.hit_shape(box, (80, 70), inside=True))     # the Move tool grabs it anywhere
        self.assertFalse(annotate.hit_shape(box, (150, 70), inside=True))
        self.assertTrue(annotate.hit_shape({"kind": "dot", "p0": (30, 30)}, (36, 30)))
        text = {"kind": "text", "p0": (100, 100)}
        self.assertTrue(annotate.hit_shape(text, (120, 70), bubble=(82, 56, 80, 30)))
        self.assertFalse(annotate.hit_shape(text, (250, 70), bubble=(82, 56, 80, 30)))

    def test_a_moved_note_keeps_its_shape_and_stays_in_the_picture(self):
        s = {"kind": "arrow", "p0": (100, 50), "p1": (60, 90)}
        self.assertEqual(annotate.move_shape(s, 10, 5, self.BOX)["p1"], (70, 95))
        far = annotate.move_shape(s, 999, -999, self.BOX)
        self.assertEqual((far["p0"], far["p1"]), ((300, 0), (260, 40)))
        self.assertEqual(s["p0"], (100, 50))                       # the original is kept for Undo


class EditNotesTest(unittest.TestCase):
    BOX = (0, 0, 200, 100)

    def test_handles_of_each_kind(self):
        self.assertEqual(set(annotate.handles({"kind": "arrow", "p0": (1, 2), "p1": (30, 40)})), {"p0", "p1"})
        self.assertEqual(set(annotate.handles({"kind": "box", "p0": (50, 50), "p1": (10, 10)})), {"nw", "ne", "sw", "se"})
        self.assertEqual(annotate.handles({"kind": "box", "p0": (50, 50), "p1": (10, 10)})["nw"], (10, 10))
        self.assertEqual(annotate.handles({"kind": "dot", "p0": (5, 5)}), {})
        self.assertEqual(annotate.handles({"kind": "text", "p0": (5, 5), "text": "x"}), {})

    def test_handle_at_picks_the_closest_one(self):
        s = {"kind": "line", "p0": (10, 10), "p1": (100, 10)}
        self.assertEqual(annotate.handle_at(s, (12, 12)), "p0")
        self.assertEqual(annotate.handle_at(s, (98, 8)), "p1")
        self.assertIsNone(annotate.handle_at(s, (50, 10)))

    def test_hit_line_dot_and_outlines(self):
        line = {"kind": "line", "p0": (0, 0), "p1": (100, 0)}
        self.assertTrue(annotate.hit_shape(line, (50, 5)))
        self.assertFalse(annotate.hit_shape(line, (50, 30)))
        dot = {"kind": "dot", "p0": (50, 50)}
        self.assertTrue(annotate.hit_shape(dot, (56, 50)))
        self.assertFalse(annotate.hit_shape(dot, (80, 50)))
        box = {"kind": "box", "p0": (10, 10), "p1": (110, 90)}
        self.assertTrue(annotate.hit_shape(box, (60, 10)))          # on the top edge
        self.assertFalse(annotate.hit_shape(box, (60, 50)))         # inside: clear, so something else can be drawn there
        self.assertFalse(annotate.hit_shape(box, (300, 50)))
        circle = {"kind": "circle", "p0": (0, 0), "p1": (100, 100)}
        self.assertTrue(annotate.hit_shape(circle, (50, 0)))        # top of the circle
        self.assertTrue(annotate.hit_shape(circle, (100, 50)))
        self.assertFalse(annotate.hit_shape(circle, (50, 50)))      # the middle

    def test_hit_text_uses_the_bubble(self):
        t = {"kind": "text", "p0": (100, 80), "text": "Hi"}
        self.assertFalse(annotate.hit_shape(t, (20, 20)))
        self.assertTrue(annotate.hit_shape(t, (100, 80)))                                   # the tip
        self.assertTrue(annotate.hit_shape(t, (30, 30), text_rect=(10, 10, 60, 30)))       # the bubble
        self.assertFalse(annotate.hit_shape(t, (150, 30), text_rect=(10, 10, 60, 30)))

    def test_topmost_hit_is_the_last_drawn(self):
        a = {"kind": "dot", "p0": (50, 50)}
        b = {"kind": "dot", "p0": (52, 50)}
        self.assertEqual(annotate.topmost_hit([a, b], (51, 50)), 1)
        self.assertIsNone(annotate.topmost_hit([a, b], (150, 90)))

    def test_move_stays_inside_the_picture(self):
        box = {"kind": "box", "p0": (10, 10), "p1": (60, 40)}
        m = annotate.move_shape(box, 20, 5, self.BOX)
        self.assertEqual((m["p0"], m["p1"]), ((30, 15), (80, 45)))
        far = annotate.move_shape(box, 500, 500, self.BOX)           # pushed against the right and bottom edges
        self.assertEqual((far["p0"], far["p1"]), ((150, 70), (200, 100)))
        back = annotate.move_shape(box, -500, -500, self.BOX)
        self.assertEqual((back["p0"], back["p1"]), ((0, 0), (50, 30)))
        self.assertEqual(box["p0"], (10, 10))                        # the original is not changed
        dot = annotate.move_shape({"kind": "dot", "p0": (10, 10)}, 5, -50, self.BOX)
        self.assertEqual(dot["p0"], (15, 0))

    def test_resize_line_end_and_box_corner(self):
        arrow = {"kind": "arrow", "p0": (10, 10), "p1": (100, 10)}
        r = annotate.resize_shape(arrow, "p1", (150, 60), self.BOX)
        self.assertEqual((r["p0"], r["p1"]), ((10, 10), (150, 60)))
        r = annotate.resize_shape(arrow, "p0", (-50, 500), self.BOX)       # kept inside the picture
        self.assertEqual(r["p0"], (0, 100))
        box = {"kind": "box", "p0": (110, 90), "p1": (10, 10)}              # corners in "wrong" order
        r = annotate.resize_shape(box, "se", (150, 80), self.BOX)           # se = bottom right: (110, 90) -> (150, 80)
        self.assertEqual(annotate.norm_rect(r["p0"], r["p1"]), (10, 10, 150, 80))
        r = annotate.resize_shape(box, "nw", (0, 0), self.BOX)
        self.assertEqual(annotate.norm_rect(r["p0"], r["p1"]), (0, 0, 110, 90))

    def test_resize_with_shift_keeps_the_shape(self):
        box = {"kind": "box", "p0": (10, 10), "p1": (60, 60)}
        r = annotate.resize_shape(box, "se", (80, 40), self.BOX, keep_shape=True)
        l, t, rr, b = annotate.norm_rect(r["p0"], r["p1"])
        self.assertEqual(rr - l, b - t)                                     # square
        line = {"kind": "line", "p0": (0, 0), "p1": (50, 0)}
        r = annotate.resize_shape(line, "p1", (100, 8), self.BOX, keep_shape=True)
        self.assertAlmostEqual(r["p1"][1], 0, places=6)                     # snapped flat


if __name__ == "__main__":
    unittest.main()
