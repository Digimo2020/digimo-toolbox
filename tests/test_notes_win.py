"""The notes drawing on Windows: the same Painter that draws the preview draws the final picture."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@unittest.skipUnless(sys.platform == "win32", "the notes screen is Windows only")
class PainterTest(unittest.TestCase):
    def render(self, shapes, size=(200, 120), clip=(0, 0, 200, 120)):
        from apps.snap import area_win
        from System.Drawing import Bitmap, Color, Graphics
        from System.Drawing.Imaging import PixelFormat
        painter = area_win.Painter()
        bmp = Bitmap(size[0], size[1], PixelFormat.Format32bppArgb)
        g = Graphics.FromImage(bmp)
        g.Clear(Color.Transparent)
        painter.prepare(g)
        for s in shapes:
            painter.draw(g, s, clip)
        g.Dispose()
        img = area_win.bitmap_to_pil(bmp)
        bmp.Dispose()
        painter.free()
        return img

    def test_box_outline_is_drawn_and_inside_stays_clear(self):
        img = self.render([{"kind": "box", "color": (239, 68, 68), "p0": (20, 20), "p1": (120, 90)}])
        self.assertEqual(img.getpixel((70, 20))[:3], (239, 68, 68))     # on the top edge
        self.assertEqual(img.getpixel((70, 20))[3], 255)
        self.assertEqual(img.getpixel((70, 55))[3], 0)                  # inside: see-through
        self.assertEqual(img.getpixel((5, 5))[3], 0)                    # outside: see-through

    def test_dot_circle_line_arrow_leave_marks(self):
        shapes = [
            {"kind": "dot", "color": (0, 198, 165), "p0": (30, 30)},
            {"kind": "circle", "color": (59, 130, 246), "p0": (60, 10), "p1": (120, 70)},
            {"kind": "line", "color": (255, 183, 3), "p0": (10, 100), "p1": (100, 100)},
            {"kind": "arrow", "color": (239, 68, 68), "p0": (120, 110), "p1": (190, 80)},
        ]
        img = self.render(shapes)
        self.assertEqual(img.getpixel((30, 30))[:3], (0, 198, 165))
        self.assertEqual(img.getpixel((90, 10))[3], 255)                # top of the circle
        self.assertEqual(img.getpixel((50, 100))[:3], (255, 183, 3))
        self.assertGreater(img.getpixel((188, 81))[3], 0)               # near the arrow tip

    def test_text_note_is_a_filled_bubble_with_a_tail(self):
        s = {"kind": "text", "color": (239, 68, 68), "p0": (100, 90), "p1": (100, 90), "text": "Hi"}
        img = self.render([s])
        opaque = [(x, y) for y in range(120) for x in range(200) if img.getpixel((x, y))[3] == 255]
        self.assertGreater(len(opaque), 600)
        ys = [y for _, y in opaque]
        self.assertLess(max(ys), 92)                                    # bubble sits above the clicked spot
        self.assertGreater(max(ys), 84)                                 # and its tail reaches down to it

    def test_empty_text_note_draws_nothing(self):
        img = self.render([{"kind": "text", "color": (1, 2, 3), "p0": (50, 50), "text": ""}])
        self.assertEqual(img.getbbox() and img.getchannel("A").getbbox(), None)


@unittest.skipUnless(sys.platform == "win32", "the notes screen is Windows only")
class MoveToolTest(unittest.TestCase):
    def test_drag_moves_a_note_and_undo_puts_it_back(self):
        from apps.snap import area_win
        from PIL import Image
        from System.Windows.Forms import MouseButtons, MouseEventArgs
        sel = area_win.AreaSelector(Image.new("RGB", (400, 300)), 0, 0, edit=True)
        try:
            sel.box = (0, 0, 300, 200)
            sel.enter_edit()
            sel.shapes = [{"kind": "box", "color": (239, 68, 68), "p0": (20, 20), "p1": (80, 60)}]
            sel.tool = "move"

            def at(x, y):
                return MouseEventArgs(MouseButtons.Left, 1, x, y, 0)
            sel.edit_mouse_down(at(50, 40))
            sel.edit_mouse_move(at(60, 45))
            sel.edit_mouse_move(at(90, 70))
            sel.edit_mouse_up(at(90, 70))
            self.assertEqual(sel.shapes[0]["p0"], (60, 50))
            sel.undo()
            self.assertEqual(sel.shapes[0]["p0"], (20, 20))
        finally:
            sel.free()

    def test_menu_icons_are_drawn(self):
        from core import tools
        from desktop import tray
        for t in tools.TOOLS:
            bmp = tray.symbol_image(t[4])
            if bmp is not None:
                self.assertTrue(any(bmp.GetPixel(x, y).A for x in range(32) for y in range(32)), t[1])


class Ev:
    """A stand-in for the mouse and key events the window gets."""
    def __init__(self, **kw):
        self.Clicks, self.Shift, self.Control, self.Handled, self.SuppressKeyPress = 1, False, False, False, False
        self.__dict__.update(kw)


@unittest.skipUnless(sys.platform == "win32", "the notes screen is Windows only")
class EditNotesTest(unittest.TestCase):
    """Drives the real notes editor with fake mouse and key events (no window is shown)."""

    def setUp(self):
        from apps.snap import area_win
        from PIL import Image
        self.aw = area_win
        self.sel = area_win.AreaSelector(Image.new("RGB", (400, 300), (90, 90, 90)), 0, 0, edit=True)
        self.sel.box = (10, 10, 390, 290)
        self.sel.enter_edit()

    def tearDown(self):
        self.sel.free()

    # helpers
    def down(self, x, y, clicks=1):
        self.sel.on_mouse_down(None, Ev(Button=self.aw.MouseButtons.Left, X=x, Y=y, Clicks=clicks))

    def move(self, x, y):
        self.sel.on_mouse_move(None, Ev(Button=self.aw.MouseButtons.Left, X=x, Y=y))

    def up(self, x, y):
        self.sel.on_mouse_up(None, Ev(Button=self.aw.MouseButtons.Left, X=x, Y=y))

    def drag(self, a, b):
        self.down(*a)
        self.move(*b)
        self.up(*b)

    def key(self, name, **kw):
        e = Ev(KeyCode=getattr(self.aw.Keys, name), **kw)
        self.sel.on_key_down(None, e)
        return e

    def type(self, text):
        for ch in text:
            self.sel.on_key_press(None, Ev(KeyChar=ch))

    def tool(self, tool_id):
        i = next(i for i, it in enumerate(self.sel.items) if it.get("id") == tool_id)
        self.sel.activate(self.sel.items[i])

    def color(self, name):
        i = next(i for i, it in enumerate(self.sel.items) if it.get("id") == name)
        self.sel.activate(self.sel.items[i])

    def add_box(self):
        self.tool("box")
        self.drag((50, 50), (150, 120))

    # tests
    def test_a_placed_box_can_be_picked_and_moved(self):
        self.add_box()
        self.assertEqual(len(self.sel.shapes), 1)
        self.drag((100, 50), (130, 70))                      # grab the top edge, move by (30, 20)
        self.assertEqual(len(self.sel.shapes), 1)            # moved, not a second box
        s = self.sel.shapes[0]
        self.assertEqual((s["p0"], s["p1"]), ((80, 70), (180, 140)))
        self.assertEqual(self.sel.selected, 0)

    def test_pull_a_corner_to_resize(self):
        self.add_box()
        self.down(100, 50)                                    # pick it first
        self.up(100, 50)
        self.drag((150, 120), (200, 160))                     # the bottom right handle
        s = self.sel.shapes[0]
        self.assertEqual(self.aw.annotate.norm_rect(s["p0"], s["p1"]), (50, 50, 200, 160))

    def test_pick_a_note_and_click_a_color(self):
        self.add_box()
        red = self.sel.shapes[0]["color"]
        self.down(100, 50)
        self.up(100, 50)
        self.color("Blue")
        self.assertNotEqual(self.sel.shapes[0]["color"], red)
        self.assertEqual(self.sel.shapes[0]["color"], (59, 130, 246))

    def test_a_color_click_without_a_picked_note_changes_nothing_placed(self):
        self.add_box()
        red = self.sel.shapes[0]["color"]
        self.color("Green")                                   # nothing picked: only the next note uses green
        self.assertEqual(self.sel.shapes[0]["color"], red)

    def test_undo_walks_back_move_recolor_and_add(self):
        self.add_box()
        self.drag((100, 50), (130, 70))
        self.color("Blue")
        self.sel.undo()                                       # the color
        self.assertEqual(self.sel.shapes[0]["color"], self.aw.annotate.PALETTE[0][1])
        self.sel.undo()                                       # the move
        self.assertEqual(self.sel.shapes[0]["p0"], (50, 50))
        self.sel.undo()                                       # the box itself
        self.assertEqual(self.sel.shapes, [])

    def test_delete_and_back_remove_the_picked_note_and_undo_brings_it_back(self):
        self.add_box()
        self.down(100, 50)
        self.up(100, 50)
        self.key("Delete")
        self.assertEqual(self.sel.shapes, [])
        self.sel.undo()
        self.assertEqual(len(self.sel.shapes), 1)
        self.down(100, 50)
        self.up(100, 50)
        self.key("Back")                                      # a Mac keyboard's delete key
        self.assertEqual(self.sel.shapes, [])

    def test_delete_with_nothing_picked_does_nothing(self):
        self.add_box()
        self.key("Delete")
        self.assertEqual(len(self.sel.shapes), 1)

    def test_arrow_keys_nudge_the_picked_note(self):
        self.add_box()
        self.down(100, 50)
        self.up(100, 50)
        self.key("Right")
        self.key("Down", Shift=True)
        self.assertEqual(self.sel.shapes[0]["p0"], (51, 60))

    def test_text_can_be_edited_after_it_is_placed(self):
        self.tool("text")
        self.down(200, 200)
        self.type("Hello")
        self.key("Return")
        self.assertEqual([s["text"] for s in self.sel.shapes], ["Hello"])
        rect = self.sel.painter.text_rect(self.sel.shapes[0], self.sel.box)
        cx, cy = int(rect[0] + rect[2] / 2), int(rect[1] + rect[3] / 2)
        self.down(cx, cy, clicks=2)                           # double-click the bubble
        self.assertTrue(self.sel.text_active)
        self.type(" world")
        self.key("Return")
        self.assertEqual([s["text"] for s in self.sel.shapes], ["Hello world"])
        self.sel.undo()                                       # one Undo brings the old words back
        self.assertEqual([s["text"] for s in self.sel.shapes], ["Hello"])

    def test_esc_while_editing_text_leaves_the_note_as_it_was(self):
        self.tool("text")
        self.down(200, 200)
        self.type("Keep")
        self.key("Return")
        rect = self.sel.painter.text_rect(self.sel.shapes[0], self.sel.box)
        self.down(int(rect[0] + 5), int(rect[1] + 5), clicks=2)
        self.type("XXX")
        self.key("Escape")
        self.assertFalse(self.sel.text_active)
        self.assertEqual([s["text"] for s in self.sel.shapes], ["Keep"])

    def test_emptying_a_text_note_removes_it(self):
        self.tool("text")
        self.down(200, 200)
        self.type("Bye")
        self.key("Return")
        rect = self.sel.painter.text_rect(self.sel.shapes[0], self.sel.box)
        self.down(int(rect[0] + 5), int(rect[1] + 5), clicks=2)
        for _ in range(3):
            self.key("Back")
        self.key("Return")
        self.assertEqual(self.sel.shapes, [])
        self.sel.undo()
        self.assertEqual([s["text"] for s in self.sel.shapes], ["Bye"])

    def test_a_text_note_can_be_dragged_and_recolored(self):
        self.tool("text")
        self.down(200, 200)
        self.type("Move me")
        self.key("Return")
        rect = self.sel.painter.text_rect(self.sel.shapes[0], self.sel.box)
        cx, cy = int(rect[0] + rect[2] / 2), int(rect[1] + rect[3] / 2)
        self.drag((cx, cy), (cx + 40, cy - 30))
        self.assertEqual(self.sel.shapes[0]["p0"], (240, 170))
        self.color("Green")
        self.assertEqual(self.sel.shapes[0]["color"], (0, 198, 165))

    def test_clicking_empty_space_with_a_tool_still_draws_and_lets_go(self):
        self.add_box()
        self.down(100, 50)
        self.up(100, 50)
        self.assertEqual(self.sel.selected, 0)
        self.drag((250, 150), (330, 230))                     # empty space, the box tool is still on
        self.assertEqual(len(self.sel.shapes), 2)
        self.assertIsNone(self.sel.selected)

    def test_esc_first_lets_go_of_the_note_then_cancels(self):
        self.add_box()
        self.down(100, 50)
        self.up(100, 50)
        self.key("Escape")
        self.assertIsNone(self.sel.selected)
        self.assertIsNone(self.sel.result)
        self.assertEqual(len(self.sel.shapes), 1)

    def test_the_saved_picture_has_the_moved_and_recolored_note_without_handles(self):
        self.add_box()
        self.down(100, 50)
        self.up(100, 50)
        self.color("Blue")
        self.sel.commit_text()
        overlay = self.sel.render_overlay()
        self.assertEqual(overlay.size, (380, 280))
        px = overlay.getpixel((100 - 10, 50 - 10))            # on the top edge, box offset (10, 10)
        self.assertEqual(px[:3], (59, 130, 246))
        self.assertEqual(overlay.getpixel((50 - 10 + 20, 50 - 10 + 20))[3], 0)   # inside stays clear


if __name__ == "__main__":
    unittest.main()
