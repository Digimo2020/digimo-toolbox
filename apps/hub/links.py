"""Hub: the links a user opens often (documents, websites), sorted in folders.

One JSON file on this computer, next to the settings, readable only by this user; the order in the
file is the user's own order. When a link is added, its page is read once for a title, a text and a
picture, as a browser would. Nothing else is sent; a click opens the address in the normal browser.
"""
import base64
import hashlib
import html.parser
import io
import ipaddress
import json
import os
import re
import socket
import ssl
import threading
import time
import urllib.request
from urllib.parse import urljoin, urlsplit

import certifi
from PIL import Image, ImageOps

from core import lang
from core import settings

MAX_LINKS = 5000
MAX_PAGE, MAX_PICTURE = 2_000_000, 8_000_000
_lock = threading.RLock()                    # the window and a page being read both change the file

# Folder for a new link when the user has none for that site yet.
HOMES = {
    "Documents": ("docs.google.com", "drive.google.com", "dropbox.com", "onedrive.live.com", "1drv.ms", "sharepoint.com", "notion.so"),
    "Videos": ("youtube.com", "youtu.be", "vimeo.com", "twitch.tv"),
    "Social": ("facebook.com", "instagram.com", "linkedin.com", "x.com", "twitter.com", "tiktok.com", "pinterest.com", "reddit.com"),
    "Code": ("github.com", "gitlab.com", "bitbucket.org", "stackoverflow.com"),
    "Design": ("figma.com", "canva.com", "behance.net", "dribbble.com"),
}


def path():
    return os.path.join(settings.folder(), "links.json")


def address(text):
    """A complete web or mail address, or ValueError. "docs.google.com/x" gets https:// in front.
    Other kinds (file:, javascript:, programs) are refused: a click must only open a page."""
    text = str(text).strip()
    if not text or any(c.isspace() or ord(c) < 32 for c in text):
        raise ValueError("That is not a complete link. Copy it from the address bar of your browser.")
    low = text.lower()
    if low.startswith("mailto:") and "@" in text:
        return text
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
        good = parts.scheme.lower() in ("http", "https") and parts.hostname and (
            "." in parts.hostname or ":" in parts.hostname or parts.hostname == "localhost") and (parts.port or True)
    except ValueError:
        good = False
    if not good:
        raise ValueError("Only web links (https://…) and e-mail links (mailto:…) work here.")
    return text


def _tags(given):
    tags = {}
    for t in given if isinstance(given, list) else []:
        t = str(t).strip().lstrip("#").strip()[:30]
        if t:
            tags.setdefault(t.lower(), t)
    return list(tags.values())[:10]


def _picture(name):
    """The name of a picture this app has saved itself, or "": never a path to somewhere else."""
    return name if isinstance(name, str) and re.fullmatch(r"[0-9a-f]{40}\.png|[0-9a-f]{40}\.jpg", name) else ""


def _clean(rows):
    kept = []
    for r in rows[:MAX_LINKS]:
        url = address(r["url"])
        kept.append({"name": str(r.get("name", ""))[:200].strip() or url, "url": url,
                     "folder": str(r.get("folder", ""))[:60].strip(), "tags": _tags(r.get("tags")), "fav": r.get("fav") is True,
                     "about": str(r.get("about", ""))[:300].strip(), "site": str(r.get("site", ""))[:60].strip(),
                     "pic": _picture(r.get("pic")), "icon": _picture(r.get("icon"))})
    return kept


def load(file=None):
    """The links as _clean() makes them. Raises OSError or ValueError when the file is there but
    cannot be read, so that it is never mistaken for empty and written over."""
    try:
        with open(file or path(), encoding="utf-8") as f:
            return _clean(json.load(f)["links"])
    except FileNotFoundError:
        return []
    except (KeyError, TypeError, AttributeError):
        raise ValueError("not a list of links")


def save(rows, file=None):
    """Keep all links. Written to a new file first, then swapped in, so a crash never leaves half a
    file. Refuses to replace a file it cannot read. Returns the links as they were kept."""
    file = file or path()
    rows = _clean(rows)
    with _lock:
        try:
            load(file)
        except ValueError:
            raise OSError("the saved links cannot be read, so they were left as they are: " + file)
        os.makedirs(os.path.dirname(file), exist_ok=True)
        tmp = file + ".new"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump({"links": rows}, f, indent=2, ensure_ascii=False)
        os.replace(tmp, file)
    return rows


# ---------- Adding a link ----------
def _host(url):
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def short(url):
    """The address as people say it: the name of a link until its page has been read."""
    return re.sub(r"^(https?://|mailto:)(www\.)?", "", url, flags=re.I).rstrip("/")


def home(url, rows):
    """The folder for a new link: where the user keeps other links of that site, else by kind of site, else ""."""
    host = _host(url)
    if not host:
        return lang.t("E-mail")
    for r in rows:
        if r["folder"] and _host(r["url"]) == host:
            return r["folder"]
    return next((lang.t(name) for name, sites in HOMES.items() if any(host == x or host.endswith("." + x) for x in sites)), "")


def add(text, folder="", file=None):
    """Save a new link on top, at once and without the internet. Returns (all links, the new one)."""
    url = address(text)
    with _lock:
        rows = load(file)
        if any(short(r["url"]) == short(url) for r in rows):
            raise ValueError("This link is already in Hub.")
        rows = save([{"url": url, "name": short(url), "folder": folder or home(url, rows)}, *rows], file)
    return rows, rows[0]


# ---------- What a page says about itself ----------
def _public(url):
    """Raise OSError unless the address is on the open internet. A page must not be able to point
    this app at a router or another device in the user's own network."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise OSError("not a web page")
    found = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80), type=socket.SOCK_STREAM)
    if not found or not all(ipaddress.ip_address(a[4][0].split("%")[0]).is_global for a in found):
        raise OSError("not on the open internet")


class _Careful(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _public(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _get(url, limit):
    """(final address, at most `limit` bytes)."""
    _public(url)
    ctx = ssl.create_default_context()
    ctx.load_verify_locations(certifi.where())      # a packed Mac app does not find the system's list by itself
    opener = urllib.request.build_opener(_Careful, urllib.request.HTTPSHandler(context=ctx))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; LinkPreview/1.0)", "Accept-Language": lang.now() + ",en;q=0.5"})
    end, data = time.monotonic() + 15, b""
    with opener.open(req, timeout=8) as r:
        while len(data) < limit and time.monotonic() < end:
            part = r.read1(65536)
            if not part:
                break
            data += part
        return r.geturl(), data[:limit]


class _Head(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta, self.icons, self.title, self._in = {}, [], "", False

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag == "title":
            self._in = not self.title
        elif tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key and a.get("content", "").strip():
                self.meta.setdefault(key, " ".join(a["content"].split()))
        elif tag == "link" and a.get("href") and "icon" in a.get("rel", "").lower():
            big = "apple-touch-icon" in a["rel"].lower()
            self.icons.insert(0 if big else len(self.icons), a["href"])

    def handle_endtag(self, tag):
        if tag == "title":
            self._in = False

    def handle_data(self, data):
        if self._in:
            self.title += data


def _shrink(data, size):
    """A smaller copy in the same shape as (bytes, ending), or None when it is not a usable picture."""
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.width * im.height > 40_000_000:
                return None
            im = ImageOps.exif_transpose(im)
            clear = im.mode in ("RGBA", "LA", "P", "PA")
            im = im.convert("RGBA" if clear else "RGB")
            im.thumbnail((size, size))
            out = io.BytesIO()
            im.save(out, "PNG" if clear else "JPEG", **({} if clear else {"quality": 82}))
            return out.getvalue(), ".png" if clear else ".jpg"
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def pictures_folder(file=None):
    return os.path.join(os.path.dirname(file or path()), "link-pictures")


def _keep(addresses, size, file):
    """Save the first of these pictures that can be read. Returns its name, or ""."""
    for url in addresses:
        try:
            small = _shrink(_get(url, MAX_PICTURE)[1], size)
        except (OSError, ValueError):
            continue
        if small:
            name = hashlib.sha1(small[0]).hexdigest() + small[1]
            os.makedirs(pictures_folder(file), exist_ok=True)
            with open(os.path.join(pictures_folder(file), name), "wb") as f:
                f.write(small[0])
            return name
    return ""


def pictures(names, file=None):
    """{name: data address} for the window; a picture that is gone is left out."""
    shown = {}
    for name in names[:50]:
        try:
            with open(os.path.join(pictures_folder(file), _picture(name) or "-"), "rb") as f:
                shown[name] = "data:image/%s;base64,%s" % ("png" if name.endswith("png") else "jpeg", base64.b64encode(f.read()).decode())
        except OSError:
            pass
    return shown


def look(url, new=False, file=None):
    """Read the page of a saved link and keep what it says about itself. A name the user typed stays;
    `new` may also choose a folder. Returns False when the page tells nothing."""
    try:
        final, data = _get(url, MAX_PAGE)
    except (OSError, ValueError):
        return False
    final = final or url
    where = urlsplit(final)
    if _host(final) != _host(url) and re.match(r"(accounts|login|signin|consent|auth|sso)\b", where.hostname or ""):
        return False                         # a sign-in page says nothing about the document behind it
    head = _Head()
    code = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", data[:4096], re.I)
    try:
        head.feed(data.decode(code.group(1).decode() if code else "utf-8", "replace"))
    except LookupError:
        head.feed(data.decode("utf-8", "replace"))
    m = head.meta
    title = m.get("og:title") or m.get("twitter:title") or " ".join(head.title.split())
    found = {"about": m.get("og:description") or m.get("description") or "", "site": m.get("og:site_name") or ""}
    big = [urljoin(final, m[k]) for k in ("og:image", "og:image:url", "twitter:image") if k in m][:2]
    found["pic"] = _keep(big, 640, file)
    found["icon"] = _keep([urljoin(final, x) for x in head.icons[:3]] + [urljoin(final, "/favicon.ico")], 96, file)
    with _lock:
        rows = load(file)
        for r in rows:
            if r["url"] == url:
                r.update({k: v for k, v in found.items() if v})
                if title and r["name"] in (short(url), url):
                    r["name"] = title
                if new and not r["folder"] and m.get("og:type", "").startswith("video"):
                    r["folder"] = lang.t("Videos")
                save(rows, file)
    return bool(title or any(found.values()))
