"""Server-rendered pages, form submissions and HTML fragments for live updates."""
import math
import os
import unicodedata
from datetime import datetime
from urllib.parse import urlencode

from flask import Blueprint, g, make_response, redirect, render_template, request, url_for

import cities
import languages
import server

pages = Blueprint("pages", __name__)
LANG_NAMES = {"el": "Ελληνικά", "en": "English", "de": "Deutsch", "fr": "Français"}


def local_epoch(value):
    if not value:
        return None
    try:
        return int(datetime.fromisoformat(value).timestamp())
    except (ValueError, OverflowError, OSError):
        raise server.Problem("dates") from None


def local_input(epoch):
    return datetime.fromtimestamp(epoch).strftime("%Y-%m-%dT%H:%M") if epoch else ""


def formatted_time(epoch):
    return datetime.fromtimestamp(epoch).strftime("%d/%m/%Y · %H:%M") if epoch else ""


def period(start, end):
    a, b = datetime.fromtimestamp(start), datetime.fromtimestamp(end)
    return a.strftime("%d/%m/%Y, %H:%M") + b.strftime(" – %H:%M" if a.date() == b.date() else " – %d/%m, %H:%M")


def normalized(value):
    return "".join(ch for ch in unicodedata.normalize("NFD", value.casefold()) if not unicodedata.combining(ch))


@pages.context_processor
def common():
    user = getattr(g, "user", None)
    lang = user["lang"] if user else request.cookies.get("pt_language", "el")
    theme = user["theme"] if user else request.cookies.get("pt_theme", "light")
    extra = {}
    if lang not in LANG_NAMES:
        extra = (languages.cached(g.db, lang) or {}) if user else {}
        if not extra:
            lang = "el"
    def t(key):
        return extra.get(key) or languages.LABELS.get(key, {}).get(lang) or languages.LABELS.get(key, {}).get("en",key)
    def money(cents):
        amount = f"{cents/100:.2f}"
        return ("€"+amount) if lang=="en" else amount.replace(".",",")+" €"
    return dict(t=t, money=money, when=formatted_time, period=period, local_input=local_input, lang=lang,
                theme=theme if theme in server.THEMES else "light", user=user, now=getattr(g,"now",0),
                map_key=os.getenv("GOOGLE_MAPS_API_KEY",""), map_id=os.getenv("GOOGLE_MAP_ID","DEMO_MAP_ID"))


def listings():
    return server.all_listings(g.db, g.user["id"] if g.user else None)


def geo_pair(lat, lng):
    try:
        a,b=float(lat),float(lng)
        if -90 <= a <= 90 and -180 <= b <= 180:
            return (a,b)
    except (TypeError, ValueError):
        pass
    return None


def km(item, point):
    a,b=map(math.radians,point)
    c,d=math.radians(item["lat"]),math.radians(item["lng"])
    chord=math.sin((c-a)/2)**2+math.cos(a)*math.cos(c)*math.sin((d-b)/2)**2
    return 12742*math.asin(math.sqrt(min(1,chord)))


def map_context():
    args=request.args
    start,end=local_epoch(args.get("start")),local_epoch(args.get("end"))
    if start is not None or end is not None:
        if not start or not end or end<=start or end<=g.now or end-start>30*server.DAY:
            raise server.Problem("dates")
    since,until=(start,end) if start else (g.now,g.now+1)
    available={row[0] for row in g.db.execute("""
        SELECT l.id FROM listings AS l
        WHERE l.sample IS NULL AND l.closed=0 AND (l.available_from IS NULL OR l.available_from <= ?)
        AND (l.available_until IS NULL OR l.available_until >= ?) AND NOT EXISTS (
            SELECT 1 FROM bookings AS b WHERE b.listing=l.id AND b.cancelled=0 AND b.start<? AND b.end>?
        )""",(since,until,until,since))}
    items=listings()
    collection=args.get("collection","") if request.endpoint=="pages.results" else ""
    scope=items
    if collection in ("mine","saved"):
        uid=server.current_user_id()
        scope=[l for l in items if (l["owner"]==uid if collection=="mine" else l["favorite"])]
    q=normalized(args.get("q","").strip())
    kind=args.get("kind")
    point=geo_pair(args.get("lat"),args.get("lng"))
    city_search = request.endpoint in ("pages.home", "pages.positions")
    center = cities.locate(q) if city_search and q else None
    if not center:
        center = geo_pair(args.get("glat"), args.get("glng"))
    found=[]
    for l in scope:
        l["available"]=l["id"] in available
        if not l["available"] and not collection:continue
        if kind and l["kind"]!=kind:continue
        if q:
            if city_search:
                name = normalized(l["city"] or l["area"])
                if l["city"]:
                    matches = name == q or (center is not None and cities.locate(name) == center)
                else:
                    # Older listings store a district and coordinates, without a separate city.
                    matches = name == q or (center is not None and km(l, center) <= 12)
                if not matches:
                    continue
            elif q not in normalized(" ".join((l["title"],l["street"],l["area"],l["city"]))):
                continue
        l["distance"]=round(km(l,point),1) if point else None
        found.append(l)
    if args.get("sort")=="cheap":found.sort(key=lambda l:l["price"])
    if args.get("sort")=="near" and point:found.sort(key=lambda l:l["distance"])
    if city_search and q and not center and found:
        center = (found[0]["lat"], found[0]["lng"])
    return dict(center=center, items=found, total_published=len(items), period=bool(start), collection=collection,
                requested_start=args.get("start",""),requested_end=args.get("end",""), filters=args,
                selected=args.get("selected",type=int), querystring=urlencode(args.to_dict()))


def render(name, **context):
    return render_template(name+".html", screen=name, **context)


@pages.get("/")
def home():
    return render("index", **map_context())


@pages.get("/map/positions")
def positions():
    return render("positions", **map_context())


@pages.get("/spaces")
def results():
    return render("results", **map_context())


@pages.get("/spaces/<int:listing_id>")
def detail(listing_id):
    listing=next((l for l in listings() if l["id"]==listing_id),None)
    if not listing:raise server.Problem("missing",404)
    start=local_epoch(request.args.get("start")) or max(((g.now+959)//900)*900,listing["available_from"] or 0)
    end=local_epoch(request.args.get("end")) or start+3600
    return render("detail", l=listing,start=start,end=end,quote=math.ceil(max(0,end-start)*listing["price"]/3600))


def back_with_cookies(response, target):
    result=redirect(target,303)
    for value in make_response(response).headers.getlist("Set-Cookie"):
        result.headers.add("Set-Cookie",value)
    return result


@pages.route("/login",methods=["GET","POST"])
def auth():
    if g.user:
        return redirect(url_for("pages.home"), 303)
    if request.method == "POST":
        try:
            result = server.login()
        except server.Problem as error:
            return render("auth", error=error.code, email=g.data.get("email", "")), error.status
        return back_with_cookies(result, url_for("pages.home"))
    return render("auth")


@pages.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("pages.home"), 303)
    if request.method == "POST":
        try:
            server.create_account(g.data.get("name", ""), g.data.get("email", ""), g.data.get("password", ""))
            result = server.login()
        except server.Problem as error:
            return render("auth", joining=True, error=error.code, email=g.data.get("email", ""),
                          full_name=g.data.get("name", "")), error.status
        return back_with_cookies(result, url_for("pages.home"))
    return render("auth", joining=True)


@pages.post("/logout")
def logout():return back_with_cookies(server.logout(),url_for("pages.home"))


@pages.route("/publish",methods=["GET","POST"])
def publish():
    server.current_user_id()
    if request.method=="POST":
        if not g.data.get("title", "").strip():
            g.data["title"] = f'{g.data.get("area", "")} – {g.data.get("street", "")}'[:80]
        uploads=[f for f in request.files.getlist("files") if f.filename]
        g.data.update(photos=[f.read(server.PHOTO_LIMIT+1) for f in uploads],
                      available_from=local_epoch(g.data.get("available_from")),available_until=local_epoch(g.data.get("available_until")))
        result=server.create_listing()
        return redirect(url_for("pages.home",selected=result["id"],notice="published"),303)
    return redirect(url_for("pages.home", publish=1), 303)  # the form is a sheet in base.html


@pages.post("/spaces/<int:listing_id>/reserve")
def reserve(listing_id):
    g.data.update(listing=listing_id,start=local_epoch(g.data.get("start")),end=local_epoch(g.data.get("end")))
    server.create_booking()
    return redirect(url_for("pages.trips",notice="booked"),303)


@pages.post("/spaces/<int:listing_id>/favorite")
def favorite(listing_id):
    g.data.update(id=listing_id,value=g.data.get("save")=="1")
    server.favorite()
    return redirect(url_for("pages.detail",listing_id=listing_id),303)


@pages.post("/spaces/<int:listing_id>/closed")
def set_closed(listing_id):
    """The owner switches a listing off or on. Existing bookings stay valid."""
    with g.db:
        changed = g.db.execute("UPDATE listings SET closed=? WHERE id=? AND owner=?",
                               (g.data.get("closed") == "1", listing_id, server.current_user_id())).rowcount
    if not changed:
        raise server.Problem("missing", 404)
    if g.data.get("list"):
        return redirect(url_for("pages.results", collection="mine"), 303)
    return redirect(url_for("pages.detail", listing_id=listing_id), 303)


def booking_rows():
    rows=server.bookings().get_json()
    photos={l["id"]:l["photos"] for l in listings()}
    for b in rows:
        b["state"]="cancelled" if b["cancelled"] else "completed" if b["end"]<=g.now else "active"
        b["photos"]=photos.get(b["listing"],[])
    return rows


@pages.get("/bookings")
def trips():
    rows=booking_rows();tab=request.args.get("tab","active")
    return render("bookings", bookings=[b for b in rows if b["state"]==tab],tab=tab,
                  counts={k:sum(b["state"]==k for b in rows) for k in ("active","completed","cancelled")})


@pages.post("/bookings/<int:bid>/cancel")
def cancel(bid):
    g.data["id"]=bid;server.cancel_booking()
    return redirect(url_for("pages.trips",tab="cancelled"),303)


@pages.route("/bookings/<int:bid>/chat",methods=["GET","POST"])
def chat(bid):
    messages=server.chat(bid).get_json()
    if request.method=="POST":return redirect(url_for("pages.chat",bid=bid),303)
    b=next(b for b in booking_rows() if b["id"]==bid)
    return render("chat",messages=messages,b=b)


@pages.get("/bookings/<int:bid>/messages")
def messages(bid):
    return render("messages",messages=server.chat(bid).get_json())


@pages.get("/costs")
def costs():
    uid=server.current_user_id()
    records = [b for b in booking_rows() if not b["cancelled"]]
    for b in records:
        b["income"] = b["owner"] == uid
        start = datetime.fromtimestamp(b["start"])
        b["month"] = start.year * 12 + start.month - 1
    spending = [b for b in records if not b["income"]]
    today = datetime.fromtimestamp(g.now)
    last = max([today.year * 12 + today.month - 1] + [b["month"] for b in spending])
    months = [(f"{m // 12}-{m % 12 + 1:02}", sum(b["total"] for b in spending if b["month"] == m))
              for m in range(last - 5, last + 1)]
    return render("costs", records=records, months=months, spent=sum(b["total"] for b in spending),
                  earned=sum(b["total"] for b in records if b["income"]))


@pages.route("/profile",methods=["GET","POST"])
def profile():
    names=LANG_NAMES.copy()
    if g.user and g.user["lang"] not in names:names[g.user["lang"]]=g.user["lang"]
    if request.method=="POST":
        lang,theme=g.data.get("lang"),g.data.get("theme")
        if theme not in server.THEMES:raise server.Problem("invalid")
        if g.user:
            if lang not in names and not languages.cached(g.db,lang):
                try:languages.prepare(g.db,lang)
                except (OSError,ValueError,KeyError):raise server.Problem("translationFail",503) from None
            server.settings()
        elif lang not in names:raise server.Problem("invalid")
        result=redirect(url_for("pages.profile",notice="saved"),303)
        result.set_cookie("pt_language",lang,samesite="Lax",max_age=365*server.DAY)
        result.set_cookie("pt_theme",theme,samesite="Lax",max_age=365*server.DAY)
        return result
    if request.args.get("more") and g.user and languages.enabled():
        names.update(server.language_catalog())
    items=listings() if g.user else []
    return render("profile",names=names, more=languages.enabled(), mine=sum(l["owner"]==g.user["id"] for l in items),
                  saved=sum(l["favorite"] for l in items),trips=len(booking_rows()) if g.user else 0)


@pages.errorhandler(server.Problem)
def page_problem(error):
    if error.code=="loginRequired":return redirect("/login",303)
    if request.accept_mimetypes.best == "application/json":
        return {"error": error.code}, error.status
    return render("problem",error=error.code),error.status

