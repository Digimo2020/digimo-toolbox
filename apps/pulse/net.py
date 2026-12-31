"""The internet part of Pulse: how fast it is, how much is used, and by which programs.

Watching only reads the counters of this computer; nothing is sent. Only the speed test uses the
internet: it moves empty test data to and from Cloudflare, and starts only when a person asks for it.
"""
import json
import os
import re
import socket
import ssl
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter, deque
from urllib.parse import urlsplit

import certifi
import psutil

from core import settings

MAC, WINDOWS = sys.platform == "darwin", sys.platform == "win32"
EVERY = 2                    # seconds between two looks at the counters
POINTS = 60                  # looks in the graph: two minutes
KEEP_DAYS, KEEP_TESTS = 30, 20


def path():
    return os.path.join(settings.folder(), "internet.json")


# ---------- the connection ----------
def _interface():
    """The name of the connection that leads to the internet, or None. Nothing is sent: for UDP,
    "connect" only asks the system which way it would go."""
    for family, address in ((socket.AF_INET, "1.1.1.1"), (socket.AF_INET6, "2606:4700:4700::1111")):
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as s:
                s.connect((address, 53))
                mine = s.getsockname()[0]
        except OSError:
            continue
        for name, addresses in psutil.net_if_addrs().items():
            if any(a.address.split("%")[0] == mine for a in addresses):
                return name
    return None


_ports = {}


def _friendly(name):
    """"Wi-Fi" for en0. Windows already gives such names."""
    if not MAC:
        return name
    if name.startswith(("utun", "ppp", "ipsec")):
        return "VPN"
    if name not in _ports:
        try:
            out = subprocess.run(["networksetup", "-listallhardwareports"], capture_output=True, timeout=10).stdout.decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError):
            out = ""
        _ports.update({device: port for port, device in re.findall(r"Hardware Port: (.+)\nDevice: (\S+)", out)})
    return _ports.setdefault(name, name)


def connection():
    name = _interface()
    return {"online": bool(name), "name": _friendly(name) if name else ""}


# ---------- how much is used ----------
def _moved(before, now):
    """Bytes since the last look. macOS starts its counter again at 4 GB; a reset counter adds nothing."""
    if now >= before:
        return now - before
    wrapped = now + 2 ** 32 - before
    return wrapped if 0 <= wrapped < 2 ** 30 else 0


def _pair(value):
    try:
        return [max(0, int(value[0])), max(0, int(value[1]))]
    except (TypeError, ValueError, KeyError, IndexError):
        return [0, 0]


class Meter:
    """Looks at the counters every two seconds while the app runs, and keeps the total of each day."""

    def __init__(self, file=None):
        self.file = file or path()
        self.lock = threading.RLock()
        self.history = deque(maxlen=POINTS)
        self.last = None                         # (connection, down, up, time) of the last look
        self.days, self.tests, self.may_save = {}, [], True
        self.thread = None
        try:
            with open(self.file, encoding="utf-8") as f:
                kept = json.load(f)
            self.days = {str(d): _pair(v) for d, v in kept["days"].items()}
            self.tests = [t for t in kept["tests"] if isinstance(t, dict) and {"time", "down", "up"} <= t.keys()][:KEEP_TESTS]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self.may_save = False                # never write over a file that could not be read

    def start(self):
        if not self.thread:
            self.thread = threading.Thread(target=self._watch, daemon=True)
            self.thread.start()

    def _watch(self):
        looks = 0
        while True:
            try:
                name = _interface()
                c = psutil.net_io_counters(pernic=True).get(name) if name else None
                self.tick(name if c else None, c.bytes_recv if c else 0, c.bytes_sent if c else 0, time.monotonic(), time.strftime("%Y-%m-%d"))
                looks += 1
                if looks % 30 == 0:
                    self.save()
            except OSError:
                pass                             # the next look tries again
            time.sleep(EVERY)

    def tick(self, name, down, up, at, day):
        with self.lock:
            last, self.last = self.last, (name, down, up, at) if name else None
            if not name:
                self.history.append([0, 0])
            elif last and last[0] == name and at > last[3]:
                moved = [_moved(last[1], down), _moved(last[2], up)]
                self.history.append([m / (at - last[3]) for m in moved])
                total = self.days.setdefault(day, [0, 0])
                total[0] += moved[0]
                total[1] += moved[1]

    def add_test(self, result):
        with self.lock:
            self.tests = [result, *self.tests][:KEEP_TESTS]
            self.save()

    def save(self):
        with self.lock:
            if not self.may_save:
                return
            self.days = {d: self.days[d] for d in sorted(self.days)[-KEEP_DAYS:]}
            try:
                os.makedirs(os.path.dirname(self.file), exist_ok=True)
                with open(os.open(self.file + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
                    json.dump({"days": self.days, "tests": self.tests}, f)
                os.replace(self.file + ".new", self.file)
            except OSError:
                pass                             # a full drive must not stop the watching

    def status(self, day=None):
        day = day or time.strftime("%Y-%m-%d")
        first = time.strftime("%Y-%m-%d", time.localtime(time.mktime(time.strptime(day, "%Y-%m-%d")) - (KEEP_DAYS - 1) * 86400 + 7200))
        with self.lock:
            month = [v for d, v in self.days.items() if first <= d <= day]
            today = self.days.get(day, [0, 0])
            return {"history": [list(h) for h in self.history], "tests": list(self.tests),
                    "today": {"down": today[0], "up": today[1]},
                    "month": {"down": sum(v[0] for v in month), "up": sum(v[1] for v in month)}}


# ---------- which programs ----------
def parse_nettop(text):
    """{pid: (name, down, up)} from the list of the Mac: "Mail.123,900,40,". A name can hold commas and dots."""
    found = {}
    for line in text.splitlines():
        m = re.fullmatch(r"(.+)\.(\d+),(\d+),(\d+),?", line.strip())
        if m and (m[3] != "0" or m[4] != "0"):
            found[int(m[2])] = (m[1], int(m[3]), int(m[4]))
    return found


def program_name(exe, fallback):
    """The app a person knows: the helpers of a browser count for the browser."""
    app = re.search(r"/([^/]+)\.app/", exe)
    return app[1] if app else re.sub(r"\.exe$", "", re.split(r"[\\/]", exe)[-1], flags=re.I) or fallback


def count_connections(names):
    return [{"name": n, "links": c} for n, c in sorted(Counter(names).items(), key=lambda x: (-x[1], x[0].lower()))]


class Programs:
    """The Mac tells how much each program moves. Windows keeps that for administrators, so there
    the list shows how many connections each program has open."""

    def __init__(self):
        self.lock = threading.Lock()
        self.names, self.last, self.at, self.total = {}, None, 0, {}

    def _label(self, pid, name):
        if (pid, name) not in self.names:
            try:
                exe = psutil.Process(pid).exe()
            except (psutil.Error, OSError):
                exe = ""
            self.names[pid, name] = program_name(exe, name)
        return self.names[pid, name]

    def amounts(self, found, at):
        """What each program moved since the first look, the most first."""
        rate = {}
        if self.last is not None:
            for pid, (name, down, up) in found.items():
                before = self.last.get(pid, (name, 0, 0))
                label = self._label(pid, name)
                total, now = self.total.setdefault(label, [0, 0]), rate.setdefault(label, [0, 0])
                for i, moved in enumerate((max(0, down - before[1]), max(0, up - before[2]))):
                    total[i] += moved
                    now[i] += moved
        span = max(0.1, at - self.at)
        self.last, self.at = found, at
        rows = [{"name": n, "down": t[0], "up": t[1], "down_rate": rate.get(n, (0, 0))[0] / span, "up_rate": rate.get(n, (0, 0))[1] / span}
                for n, t in self.total.items() if t[0] or t[1]]
        return sorted(rows, key=lambda r: (-r["down"] - r["up"], r["name"].lower()))

    def list(self):
        with self.lock:
            try:
                if MAC:
                    out = subprocess.run(["nettop", "-P", "-x", "-n", "-L", "1", "-t", "external", "-J", "bytes_in,bytes_out"],
                                         capture_output=True, timeout=10).stdout.decode("utf-8", "replace")
                    return self.amounts(parse_nettop(out), time.monotonic())
                away = [c.pid for c in psutil.net_connections("inet") if c.pid and c.status == "ESTABLISHED"
                        and c.raddr and not c.raddr.ip.startswith(("127.", "::1"))]
                return count_connections([self._label(pid, "") or "System" for pid in away])
            except (OSError, psutil.Error, subprocess.SubprocessError):
                return []


# ---------- the speed test ----------
SERVER = "https://speed.cloudflare.com"
SECONDS, WARM = 6.0, 1.0                         # each way; the first second is the line getting up to speed
LIMIT_DOWN, LIMIT_UP = 400_000_000, 200_000_000  # a very fast line stops here
WORKERS, CHUNK = 4, 65536
NO_ANSWER = "The internet does not answer. Check your connection and try again."
BUSY = "The test service is busy. Try again in a few minutes."


class _Stop(Exception):
    pass


class Test:
    """One speed test at a time, in the background. `keep` gets the result when it is complete."""

    def __init__(self, keep):
        self.keep = keep
        self.lock = threading.Lock()
        self.halt = threading.Event()
        self.state = {"running": False, "step": "", "rate": 0, "error": None}

    def status(self):
        return dict(self.state)

    def stop(self):
        self.halt.set()

    def start(self):
        with self.lock:
            if self.state["running"]:
                return
            self.halt = threading.Event()
            self.state = {"running": True, "step": "delay", "rate": 0, "error": None}
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        error = None
        try:
            ctx = ssl.create_default_context()
            ctx.load_verify_locations(certifi.where())      # a packed Mac app does not find the system's list by itself
            self.opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx))
            result = {"delay": self._delay()}
            for step, work, limit in (("down", self._down, LIMIT_DOWN), ("up", self._up, LIMIT_UP)):
                self.state.update(step=step, rate=0)
                result[step] = self._measure(work, limit)
            self.keep(dict(result, time=time.time()))
        except _Stop:
            error = "Stopped"
        except urllib.error.HTTPError as e:
            error = BUSY if e.code in (403, 429, 503) else NO_ANSWER
        except (OSError, ValueError):
            error = NO_ANSWER
        self.state = {"running": False, "step": "", "rate": 0, "error": error}

    def _delay(self):
        """Milliseconds there and back: how long the server takes to pick up. None when a proxy is in between."""
        to = urlsplit(SERVER)
        times = []
        try:
            where = socket.getaddrinfo(to.hostname, to.port or 443, type=socket.SOCK_STREAM)[0][4][:2]
            for _ in range(5):
                if self.halt.is_set():
                    raise _Stop
                start = time.perf_counter()
                socket.create_connection(where, timeout=3).close()
                times.append((time.perf_counter() - start) * 1000)
        except OSError:
            pass
        return statistics.median(times) if times else None

    def _measure(self, work, limit):
        """Bytes per second over a few lines at the same time."""
        done, over, errors, count = [0] * WORKERS, threading.Event(), [], threading.Lock()

        def add(n, size):
            with count:
                done[n] += size
                if sum(done) >= limit:
                    over.set()

        def run(n):
            try:
                while not over.is_set():
                    work(lambda size: add(n, size), over)
            except _Stop:
                pass
            except Exception as e:                          # any reason: this line stops, the others go on
                errors.append(e)
        lines = [threading.Thread(target=run, args=(n,), daemon=True) for n in range(WORKERS)]
        start = time.perf_counter()
        for line in lines:
            line.start()
        warm, seen = None, deque(maxlen=20)
        while True:
            over.wait(0.05)
            now, total = time.perf_counter() - start, sum(done)
            if warm is None and now >= WARM:
                warm = (now, total)
            seen.append((now, total))
            if now > seen[0][0]:
                self.state["rate"] = (total - seen[0][1]) / (now - seen[0][0])
            if self.halt.is_set():
                over.set()
                raise _Stop
            if over.is_set() or now >= SECONDS or not any(line.is_alive() for line in lines):
                break
        over.set()
        if not total:
            raise next((e for e in errors if isinstance(e, urllib.error.HTTPError)), None) or OSError("no data")
        if warm and now - warm[0] >= 0.3 and total > warm[1]:
            return (total - warm[1]) / (now - warm[0])
        return total / now

    def _open(self, address, data=None, size=None):
        head = {"User-Agent": "DigimoToolbox"}
        if data is not None:
            head.update({"Content-Type": "application/octet-stream", "Content-Length": str(size)})
        return self.opener.open(urllib.request.Request(SERVER + address, data=data, headers=head), timeout=8)

    def _down(self, add, over):
        with self._open("/__down?bytes=50000000") as r:
            while not over.is_set():
                data = r.read(CHUNK)
                if not data:
                    return
                add(len(data))

    def _up(self, add, over):
        block, blocks = os.urandom(CHUNK), 400

        def body():
            for _ in range(blocks):
                if over.is_set():
                    raise _Stop
                yield block
                add(CHUNK)
        self._open("/__up", body(), CHUNK * blocks).close()
