"""Polite HTTP client with a delay between requests and a SQLite page cache."""
import hashlib
import sqlite3
import threading
import time

import requests

from . import config

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36 CardFlipFinder/1.0")


class Blocked(Exception):
    """The site refused us (bot check, 403, 429)."""


class Fetcher:
    def __init__(self, delay=1.5, cache_hours=12):
        self.delay = delay
        self.cache_seconds = cache_hours * 3600
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
        })
        self._last = {}
        self._lock = threading.Lock()
        self._db = sqlite3.connect(config.CACHE_PATH, check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS pages (k TEXT PRIMARY KEY, t REAL, body TEXT)")
        self._db.commit()

    def _key(self, method, url, data):
        raw = f"{method} {url} {sorted((data or {}).items())}"
        return hashlib.sha256(raw.encode()).hexdigest()

    def _cached(self, key):
        with self._lock:
            row = self._db.execute("SELECT t, body FROM pages WHERE k=?", (key,)).fetchone()
        if row and time.time() - row[0] < self.cache_seconds:
            return row[1]
        return None

    def _store(self, key, body):
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO pages VALUES (?,?,?)", (key, time.time(), body))
            self._db.commit()

    def _wait_turn(self, host):
        last = self._last.get(host, 0)
        gap = time.time() - last
        if gap < self.delay:
            time.sleep(self.delay - gap)
        self._last[host] = time.time()

    def get_text(self, url, method="GET", data=None, params=None, headers=None, use_cache=True):
        full = requests.Request(method, url, params=params).prepare().url
        key = self._key(method, full, data)
        if use_cache:
            hit = self._cached(key)
            if hit is not None:
                return hit
        host = requests.utils.urlparse(full).netloc
        self._wait_turn(host)
        resp = self.session.request(method, full, data=data, headers=headers, timeout=30)
        body = resp.text
        if resp.status_code in (403, 429, 503) or "<title>Just a moment" in body[:2000]:
            raise Blocked(f"{host} refused the request (HTTP {resp.status_code}). "
                          "The site may be blocking automated visits from this network; "
                          "try again later, or add an API key in Settings.")
        resp.raise_for_status()
        if use_cache:
            self._store(key, body)
        return body

    def get_json(self, url, params=None, headers=None, use_cache=True):
        import json
        return json.loads(self.get_text(url, params=params, headers=headers, use_cache=use_cache))
