"""Translate only the fixed interface labels, and cache each language locally."""
import hashlib
import html
import json
import os
import re
from functools import lru_cache
from labels import LABELS
from threading import Lock
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = {"el", "en", "de", "fr"}
VERSION = hashlib.sha256(json.dumps(LABELS, sort_keys=True).encode()).hexdigest()
LOCK = Lock()
ENDPOINT = "https://translation.googleapis.com/language/translate/v2"


def enabled():
    return bool(os.environ.get("GOOGLE_TRANSLATION_API_KEY"))


def google(path="", payload=None, **query):
    query["key"] = os.environ["GOOGLE_TRANSLATION_API_KEY"]
    body = json.dumps(payload).encode() if payload else None
    request = Request(ENDPOINT + path + "?" + urlencode(query), data=body,
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=12) as result:
        return json.load(result)["data"]


@lru_cache(maxsize=1)
def catalog():
    rows = google("/languages", target="en")["languages"]
    return {r["language"]: r["name"] for r in rows if re.fullmatch(r"[a-zA-Z]{2,3}(-[a-zA-Z0-9]+)*", r["language"])}


def cached(db, lang):
    row = db.execute("SELECT labels FROM languages WHERE code=? AND version=?", (lang, VERSION)).fetchone()
    return json.loads(row[0]) if row else None


def prepare(db, lang):
    with LOCK:
        existing = cached(db, lang)
        if existing:
            return existing
        if not enabled() or lang not in catalog():
            raise ValueError("language")
        keys = list(LABELS)
        labels = {}
        for offset in range(0, len(keys), 64):
            batch = keys[offset:offset+64]
            answer = google(payload={"q": [LABELS[k]["en"] for k in batch], "source": "en",
                                     "target": lang, "format": "text"})["translations"]
            if len(answer) != len(batch):
                raise ValueError("incomplete")
            for key, entry in zip(batch, answer):
                labels[key] = html.unescape(entry["translatedText"])
        db.execute("INSERT OR REPLACE INTO languages(code,version,labels) VALUES(?,?,?)",
                   (lang, VERSION, json.dumps(labels, ensure_ascii=False)))
        db.commit()
        return labels

