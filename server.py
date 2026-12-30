"""ParkTime local parking marketplace. Start with python app.py."""
import base64
import hashlib
import hmac
import io
import math
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from flask import Flask, Response, g, jsonify, redirect, request
from PIL import Image, ImageOps, UnidentifiedImageError

import languages
import photo_check
import places

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("PARKTIME_DATA") or os.environ.get("PARKVIA_DATA") or ROOT / "data")
DATABASE = DATA / "parktime.sqlite3"
if not DATABASE.exists() and (DATA / "parkvia.sqlite3").exists():
    DATABASE = DATA / "parkvia.sqlite3"
DAY = 86400
LANGUAGES = languages.BASE
THEMES = {"light", "dark", "system"}
PHOTO_LIMIT = 4 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 25_000_000


class Problem(Exception):
    def __init__(self, code, status=400):
        self.code, self.status = code, status


def connect():
    db = sqlite3.connect(DATABASE, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def initialize():
    DATA.mkdir(parents=True, exist_ok=True)
    with closing(connect()) as db, db:
        db.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
        columns = {row["name"] for row in db.execute("PRAGMA table_info(listings)")}
        if "city" not in columns:
            db.execute("ALTER TABLE listings ADD COLUMN city TEXT NOT NULL DEFAULT ''")
        if "closed" not in columns:
            db.execute("ALTER TABLE listings ADD COLUMN closed INTEGER NOT NULL DEFAULT 0")


def string(data, key, limit, required=True):
    val = data.get(key, "")
    if not isinstance(val, str) or len(val) > limit or (required and not val.strip()):
        raise Problem("invalid")
    return val.strip()


def number(data, key, low, high):
    try:
        value = float(data[key])
        if math.isfinite(value) and low <= value <= high:
            return value
    except (ValueError, KeyError, TypeError):
        pass
    raise Problem("invalid")


def instant(val):
    if type(val) is not int or not 0 < val < 32503680000:
        raise Problem("dates")
    return val


def password_digest(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600000)


def image_bytes(raw):
    try:
        if isinstance(raw, bytes):
            binary = raw
        elif isinstance(raw, str) and len(raw) <= (PHOTO_LIMIT + 2) // 3 * 4:
            binary = base64.b64decode(raw, validate=True)
        else:
            raise Problem("pictures")
        if len(binary) > PHOTO_LIMIT:
            raise Problem("pictures")
        with Image.open(io.BytesIO(binary), formats=("JPEG", "PNG", "WEBP")) as img:
            if img.width * img.height > Image.MAX_IMAGE_PIXELS:
                raise Problem("pictures")
            img = ImageOps.exif_transpose(img).convert("RGB")
            img.thumbnail((1600, 1600))
            out = io.BytesIO()
            img.save(out, "JPEG", quality=86)
            return out.getvalue()
    except (ValueError, OSError, Image.DecompressionBombError, UnidentifiedImageError):
        raise Problem("pictures") from None


def cleanup(db, now):
    db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
    db.execute("""DELETE FROM messages WHERE booking IN
                  (SELECT id FROM bookings WHERE cancelled=1 OR end+?<=?)""", (DAY, now))


def all_listings(db, uid):
    rows = db.execute("""SELECT l.*,u.name AS owner_name,
            EXISTS(SELECT 1 FROM favorites f WHERE f.user_id=? AND f.listing=l.id) AS favorite
            FROM listings l JOIN users u ON u.id=l.owner WHERE l.sample IS NULL ORDER BY l.id DESC""", (uid,))
    photos = {}
    for p in db.execute("SELECT id,listing FROM photos ORDER BY id"):
        photos.setdefault(p["listing"], []).append(f'/photo/{p["id"]}')
    entries = []
    for row in rows:
        item = dict(row)
        item["photos"] = photos.get(item["id"], [])
        item.pop("sample")
        entries.append(item)
    return entries


def publish(db, user, d):
    kind = d.get("kind")
    if kind not in ("open", "covered", "underground"):
        raise Problem("invalid")
    try:
        value = Decimal(str(d["price"]))
        if not value.is_finite() or not Decimal("0.01") <= value <= 1000 or value*100 != int(value*100):
            raise Problem("invalid")
    except (KeyError, InvalidOperation):
        raise Problem("invalid") from None
    photos = d.get("photos")
    if not isinstance(photos, list) or not 1 <= len(photos) <= 2:
        raise Problem("pictures")
    images = [image_bytes(p) for p in photos]
    start, end = d.get("available_from"), d.get("available_until")
    if start is not None:
        instant(start)
    if end is not None and instant(end) <= max(start or 0, time.time()):
        raise Problem("dates")
    values = (user, string(d,"title",80), string(d,"street",120), string(d,"area",100),
              kind, int(value*100), None if d.get("height") in (None,"") else number(d,"height",0.5,10),
              number(d,"lat",-90,90), number(d,"lng",-180,180), string(d,"description",1200,False), start, end)
    if any(photo_check.is_ai_generated(image) for image in images):
        raise Problem("aiPhoto")
    listing = db.execute("""INSERT INTO listings(owner,title,street,area,kind,price,height,lat,lng,
                            description,available_from,available_until,city) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""", values + (string(d,"city",100,False),)).lastrowid
    db.executemany("INSERT INTO photos(listing,data) VALUES(?,?)", [(listing,p) for p in images])
    return {"id": listing}


def reserve(db, uid, d, now):
    start, end = instant(d.get("start")), instant(d.get("end"))
    if start < now or end <= start or end-start > 30*DAY:
        raise Problem("dates")
    db.execute("BEGIN IMMEDIATE")
    listing = db.execute("SELECT * FROM listings WHERE id=? AND sample IS NULL", (d.get("listing"),)).fetchone()
    if not listing or listing["owner"] == uid:
        raise Problem("invalid")
    if listing["closed"]:
        raise Problem("unavailable", 409)
    if start < (listing["available_from"] or 0) or end > (listing["available_until"] or 32503680000):
        raise Problem("unavailable", 409)
    taken = db.execute("SELECT 1 FROM bookings WHERE listing=? AND cancelled=0 AND start<? AND end>?",
                       (listing["id"],end,start)).fetchone()
    if taken:
        raise Problem("unavailable",409)
    total = ((end-start)*listing["price"]+3599)//3600
    return {"id": db.execute("INSERT INTO bookings(listing,renter,start,end,total) VALUES(?,?,?,?,?)",
                             (listing["id"],uid,start,end,total)).lastrowid}


def booking_record(db, uid, bid):
    row = db.execute("""SELECT b.*,l.owner FROM bookings b JOIN listings l ON l.id=b.listing
                        WHERE b.id=? AND (b.renter=? OR l.owner=?)""",(bid,uid,uid)).fetchone()
    if not row:
        raise Problem("missing",404)
    return row


app = Flask(__name__, static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024


@app.before_request
def prepare_request():
    if request.endpoint == "static":
        return
    if request.method == "POST":
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            raise Problem("forbidden", 403)
        if request.blueprint == "pages":
            g.data = request.form.to_dict()
        elif not request.is_json:
            raise Problem("invalid", 415)
        else:
            g.data = request.get_json(silent=True)
        if not isinstance(g.data, dict):
            raise Problem("invalid")
    g.db = connect()
    g.now = int(time.time())
    token = request.cookies.get("pv", "")
    g.session_key = hashlib.sha256(token.encode()).hexdigest()
    g.user = g.db.execute(
        """SELECT u.id, u.name, u.email, u.lang, u.theme FROM users u
           JOIN sessions s ON s.user_id = u.id WHERE s.token = ? AND s.expires > ?""",
        (g.session_key, g.now),
    ).fetchone()

    if g.user is None and request.endpoint not in ("pages.auth", "pages.register", "login"):
        if request.path.startswith(("/api/", "/photo/")):
            return {"error": "loginRequired"}, 401
        return redirect("/login", 303)


@app.teardown_appcontext
def close_database(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@app.after_request
def response_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.errorhandler(Problem)
def problem_response(error):
    return {"error": error.code}, error.status


@app.errorhandler(413)
def upload_too_large(_error):
    return {"error": "pictures"}, 413


@app.errorhandler(sqlite3.OperationalError)
def database_busy(_error):
    return {"error": "busy"}, 503


def current_user_id():
    if g.user is None:
        raise Problem("loginRequired", 401)
    return g.user["id"]


def item_id(key):
    value = g.data.get(key)
    if type(value) is not int or not 0 < value < 2**63:
        raise Problem("invalid")
    return value


@app.get("/api/me")
def profile():
    user = g.user
    labels = languages.cached(g.db, user["lang"]) if user and user["lang"] not in LANGUAGES else None
    return {
        "user": dict(user) if user else None,
        "mapsKey": os.getenv("GOOGLE_MAPS_API_KEY", ""),
        "mapId": os.getenv("GOOGLE_MAP_ID", "DEMO_MAP_ID"),
        "extraLanguages": languages.enabled(),
        "labels": labels,
    }


def credentials():
    email = string(g.data, "email", 254).lower()
    password = g.data.get("password")
    if not isinstance(password, str) or len(password) > 256:
        raise Problem("invalid")
    return email, password


def sign_in(uid):
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode()).hexdigest()
    g.db.execute("DELETE FROM sessions WHERE token = ?", (g.session_key,))
    g.db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (digest, uid, g.now + 7 * DAY))
    response = jsonify(ok=True)
    response.set_cookie("pv", token, max_age=7 * DAY, httponly=True, samesite="Lax")
    return response


def create_account(name, email, password):
    name = string({"name": name}, "name", 80)
    email = string({"email": email}, "email", 254).lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or not 8 <= len(password) <= 256:
        raise Problem("invalid")
    salt = os.urandom(16)
    with closing(connect()) as db, db:
        try:
            db.execute("INSERT INTO users(name,email,salt,digest) VALUES(?,?,?,?)",
                       (name, email, salt, password_digest(password, salt)))
        except sqlite3.IntegrityError:
            raise Problem("emailUsed", 409) from None


@app.post("/api/login")
def login():
    email, password = credentials()
    user = g.db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    digest = password_digest(password, user["salt"] if user else bytes(16))
    if not user or not hmac.compare_digest(digest, user["digest"]):
        raise Problem("credentials", 401)
    with g.db:
        return sign_in(user["id"])


@app.post("/api/logout")
def logout():
    current_user_id()
    with g.db:
        g.db.execute("DELETE FROM sessions WHERE token = ?", (g.session_key,))
    response = jsonify(ok=True)
    response.delete_cookie("pv", httponly=True, samesite="Lax")
    return response


@app.get("/api/listings")
def listings():
    uid = g.user["id"] if g.user else None
    occupied = g.db.execute(
        "SELECT b.listing, b.start, b.end FROM bookings b JOIN listings l ON l.id=b.listing WHERE l.sample IS NULL AND b.cancelled=0 AND b.end>?", (g.now,)
    )
    return {"items": all_listings(g.db, uid), "occupied": [dict(row) for row in occupied]}


@app.post("/api/listings")
def create_listing():
    with g.db:
        return publish(g.db, current_user_id(), g.data)


@app.get("/photo/<int:photo_id>")
def photo(photo_id):
    if photo_id >= 2**63:
        raise Problem("missing", 404)
    row = g.db.execute("SELECT data FROM photos WHERE id = ?", (photo_id,)).fetchone()
    if not row:
        raise Problem("missing", 404)
    return Response(row["data"], mimetype="image/jpeg")


@app.post("/api/favorite")
def favorite():
    uid = current_user_id()
    listing = item_id("id")
    if not g.db.execute("SELECT id FROM listings WHERE id = ? AND sample IS NULL", (listing,)).fetchone():
        raise Problem("missing", 404)
    with g.db:
        if g.data.get("value") is True:
            g.db.execute("INSERT OR IGNORE INTO favorites VALUES (?, ?)", (uid, listing))
        else:
            g.db.execute("DELETE FROM favorites WHERE user_id = ? AND listing = ?", (uid, listing))
    return {"ok": True}


@app.get("/api/bookings")
def bookings():
    uid = current_user_id()
    rows = g.db.execute(
        """SELECT b.*, l.owner, l.title, l.area, l.street,
                  o.name AS owner_name, u.name AS renter_name
           FROM bookings b JOIN listings l ON l.id = b.listing
           JOIN users o ON o.id = l.owner JOIN users u ON u.id = b.renter
           WHERE b.renter = ? OR l.owner = ? ORDER BY b.start DESC""", (uid, uid)
    )
    return jsonify([dict(row) for row in rows])


@app.post("/api/bookings")
def create_booking():
    uid = current_user_id()
    item_id("listing")
    with g.db:
        return reserve(g.db, uid, g.data, g.now)


@app.post("/api/cancel")
def cancel_booking():
    uid = current_user_id()
    with g.db:
        g.db.execute("BEGIN IMMEDIATE")
        row = booking_record(g.db, uid, item_id("id"))
        if row["start"] <= g.now or row["cancelled"]:
            raise Problem("cancelLate", 409)
        g.db.execute("UPDATE bookings SET cancelled=1 WHERE id=?", (row["id"],))
        g.db.execute("DELETE FROM messages WHERE booking=?", (row["id"],))
    return {"ok": True}


@app.route("/api/chat/<int:booking_id>", methods=["GET", "POST"])
def chat(booking_id):
    uid = current_user_id()
    if booking_id >= 2**63:
        raise Problem("missing", 404)
    with g.db:
        if request.method == "POST":
            g.db.execute("BEGIN IMMEDIATE")
        row = booking_record(g.db, uid, booking_id)
        if row["cancelled"] or row["end"] + DAY <= g.now:
            raise Problem("chatClosed", 410)
        if request.method == "POST":
            body = string(g.data, "body", 1500)
            g.db.execute("INSERT INTO messages(booking,sender,body,sent) VALUES(?,?,?,?)",
                         (booking_id, uid, body, g.now))
        messages = g.db.execute("SELECT sender,body,sent FROM messages WHERE booking=? ORDER BY id",
                                (booking_id,))
        return jsonify([dict(message) for message in messages])


@app.post("/api/settings")
def settings():
    uid = current_user_id()
    name = string(g.data, "name", 80)
    lang = string(g.data, "lang", 24)
    theme = string(g.data, "theme", 10)
    if theme not in THEMES or (lang not in LANGUAGES and not languages.cached(g.db, lang)):
        raise Problem("invalid")
    with g.db:
        g.db.execute("UPDATE users SET name=?,lang=?,theme=? WHERE id=?", (name, lang, theme, uid))
    return {"ok": True}


@app.get("/api/place")
def find_place():
    street, city = string(request.args, "street", 120), string(request.args, "city", 100)
    result = places.find(street, city, g.user["lang"])
    if not result:
        raise Problem("addressMissing", 404)
    return result


@app.get("/api/address")
def describe_place():
    lat, lng = number(request.args, "lat", -90, 90), number(request.args, "lng", -180, 180)
    return places.describe(lat, lng, int(number(request.args, "zoom", 3, 18)), g.user["lang"])


@app.get("/api/languages")
def language_catalog():
    current_user_id()
    if not languages.enabled():
        raise Problem("invalid")
    try:
        return languages.catalog()
    except (OSError, KeyError, ValueError):
        raise Problem("translationFail", 503) from None


@app.post("/api/language")
def translation():
    current_user_id()
    try:
        return languages.prepare(g.db, string(g.data, "lang", 24))
    except (OSError, KeyError, ValueError):
        raise Problem("translationFail", 503) from None


def expire_temporary_data():
    while True:
        try:
            with closing(connect()) as db, db:
                cleanup(db, int(time.time()))
        except sqlite3.OperationalError:
            app.logger.exception("Temporary data cleanup will retry in one minute")
        time.sleep(60)


initialize()
Thread(target=expire_temporary_data, daemon=True).start()

