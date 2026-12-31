"""Tests for Hub, the saved links. Run with:  python -m unittest discover tests"""
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image

import bigmove
from apps.hub import links
from core import lang


class LinksTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = os.path.join(tmp.name, "sub", "links.json")

    def test_addresses(self):
        for given, kept in ((" docs.google.com/a?b=1#c ", "https://docs.google.com/a?b=1#c"), ("http://localhost:3000", "http://localhost:3000"),
                            ("HTTPS://Example.com", "HTTPS://Example.com"), ("mailto:ana@example.com", "mailto:ana@example.com")):
            self.assertEqual(links.address(given), kept)
        for bad in ("", "hello", "two words.com", "javascript:alert(1)", "javascript://x.com/%0aalert(1)", "file:///etc/hosts",
                    "file://server.com/a.exe", "ms-settings:display", "https://", "https://a.com:port", "https://[", "mailto:x"):
            with self.assertRaises(ValueError, msg=bad):
                links.address(bad)

    def test_saved_and_read_back(self):
        self.assertEqual(links.load(self.file), [])
        links.save([{"name": " Contas ", "url": "drive.google.com/x", "folder": "Finanças"}, {"url": "example.com"}], self.file)
        a, b = links.load(self.file)
        self.assertEqual((a["name"], a["url"], a["folder"]), ("Contas", "https://drive.google.com/x", "Finanças"))
        self.assertEqual(b, {"name": "https://example.com", "url": "https://example.com", "folder": "", "tags": [], "fav": False,
                             "about": "", "site": "", "pic": "", "icon": ""})

    def test_unreadable_file_is_never_replaced(self):
        os.makedirs(os.path.dirname(self.file))
        for text in ("{broken", "[]", '{"links": [1]}'):
            with open(self.file, "w") as f:
                f.write(text)
            with self.assertRaises(OSError):
                links.save([], self.file)
            with open(self.file) as f:
                self.assertEqual(f.read(), text)

    def test_window_calls(self):
        api = bigmove.Api()
        with mock.patch.object(links, "path", return_value=self.file), mock.patch.object(bigmove.webbrowser, "open") as browser:
            self.assertEqual(api.links_save([{"name": "A", "url": "example.com"}])["links"][0]["url"], "https://example.com")
            self.assertEqual(len(api.links_load()["links"]), 1)
            self.assertIn("Only web links", api.links_save([{"name": "B", "url": "file:///x"}])["error"])
            self.assertEqual(len(api.links_load()["links"]), 1)
            self.assertIsNone(api.link_open("https://example.com"))
            self.assertTrue(api.link_open("file:///Applications"))
        browser.assert_called_once_with("https://example.com")

    def test_favorite_tags_and_order_are_kept(self):
        links.save([{"url": "b.com", "fav": True, "tags": [" Work ", "work", "", "Ads"]}, {"url": "a.com"}], self.file)
        rows = links.load(self.file)
        self.assertEqual([x["url"] for x in rows], ["https://b.com", "https://a.com"])
        self.assertEqual((rows[0]["fav"], rows[0]["tags"]), (True, ["Work", "Ads"]))

    def test_a_picture_name_can_never_point_elsewhere(self):
        for bad in ("../settings.json", "/etc/hosts", "x.jpg", None):
            self.assertEqual(links._clean([{"url": "a.com", "pic": bad}])[0]["pic"], "")
        self.assertEqual(links.pictures(["../links.json"], self.file), {})


PAGE = b"""<html><head><title>Plain</title><meta property="og:title" content="A &amp; B"><meta name="description" content="About it">
<meta property="og:site_name" content="Site"><meta property="og:image" content="/big.png"><meta property="og:type" content="video.other">
<link rel="icon" href="fav.png"></head><body><title>Not this</title></body></html>"""


def png(w, h):
    out = io.BytesIO()
    Image.new("RGB", (w, h), "teal").save(out, "PNG")
    return out.getvalue()


class DetailsTest(unittest.TestCase):
    def setUp(self):
        lang.use("en")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = os.path.join(tmp.name, "links.json")
        self.web = {"https://a.com/x": ("https://a.com/x", PAGE), "https://a.com/big.png": ("", png(1200, 630)), "https://a.com/fav.png": ("", png(64, 32))}
        self.asked = []

        def get(url, limit):
            self.asked.append(url)
            if url not in self.web:
                raise OSError("no answer")
            return self.web[url]
        patch = mock.patch.object(links, "_get", get)
        patch.start()
        self.addCleanup(patch.stop)

    def test_new_link_gets_its_details(self):
        links.add("a.com/x", "", self.file)
        self.assertEqual(self.asked, [])                                  # saved at once, read afterwards
        self.assertTrue(links.look("https://a.com/x", True, self.file))
        row = links.load(self.file)[0]
        self.assertEqual((row["name"], row["about"], row["site"], row["folder"]), ("A & B", "About it", "Site", "Videos"))
        shown = links.pictures([row["pic"], row["icon"]], self.file)
        self.assertTrue(shown[row["pic"]].startswith("data:image/"))
        with Image.open(os.path.join(links.pictures_folder(self.file), row["icon"])) as im:
            self.assertEqual(im.width, 2 * im.height)                     # never another shape

    def test_own_name_and_folder_stay(self):
        links.save([{"url": "a.com/x", "name": "Mine", "folder": "Work"}], self.file)
        links.look("https://a.com/x", True, self.file)
        row = links.load(self.file)[0]
        self.assertEqual((row["name"], row["folder"], row["about"]), ("Mine", "Work", "About it"))

    def test_no_answer_keeps_the_link(self):
        links.add("gone.com", "", self.file)
        self.assertFalse(links.look("https://gone.com", True, self.file))
        self.assertEqual(links.load(self.file)[0]["name"], "gone.com")

    def test_sign_in_page_is_not_the_document(self):
        links.add("docs.google.com/d/1", "", self.file)
        self.web["https://docs.google.com/d/1"] = ("https://accounts.google.com/v3/signin", b"<title>Sign in</title>")
        links.look("https://docs.google.com/d/1", True, self.file)
        self.assertEqual(links.load(self.file)[0]["name"], "docs.google.com/d/1")

    def test_deleted_while_reading_does_not_come_back(self):
        links.add("a.com/x", "", self.file)
        links.save([], self.file)
        links.look("https://a.com/x", True, self.file)
        self.assertEqual(links.load(self.file), [])

    def test_folder_is_chosen_from_the_site(self):
        for url, folder in (("https://www.youtube.com/watch?v=1", "Videos"), ("https://docs.google.com/d/1", "Documents"),
                            ("https://github.com/x", "Code"), ("mailto:a@b.pt", "E-mail"), ("https://notyoutube.com", "")):
            self.assertEqual(links.home(url, []), folder, url)
        own = links._clean([{"url": "https://www.youtube.com/1", "folder": "Training"}])
        self.assertEqual(links.home("https://youtube.com/2", own), "Training")          # the user's own habit wins

    def test_same_link_twice_and_chosen_folder(self):
        links.add("a.com", "Work", self.file)
        self.assertEqual(links.load(self.file)[0]["folder"], "Work")
        with self.assertRaises(ValueError):
            links.add("https://a.com/", "", self.file)


class WebTest(unittest.TestCase):
    def test_only_public_addresses_are_read(self):
        for url in ("http://127.0.0.1/x", "http://localhost:3000", "http://192.168.1.1/", "http://[::1]/", "file:///etc/hosts"):
            with self.assertRaises((OSError, ValueError), msg=url):
                links._get(url, 1000)

    def test_a_huge_or_broken_picture_is_refused(self):
        for data in (b"not a picture", b""):
            self.assertIsNone(links._shrink(data, 480))


if __name__ == "__main__":
    unittest.main()
