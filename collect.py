#!/usr/bin/env python3
"""Football Hub collector.

Pulls next fixtures, last results and standings (ESPN public API), broadcaster
listings (liveonsat.com) and the IPTV provider's fixtures.json, then writes
data.json and renders index.html from template.html.

Stdlib only (runs on macOS system python 3.9).
Usage: python3 collect.py [--offline SAMPLE_DIR]
"""
import base64, html, json, os, re, sys, time, unicodedata, urllib.request
from datetime import datetime, timezone, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "cache")
LOGO_CACHE = os.path.join(CACHE, "logos")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"

TEAMS = [
    {"key": "juv", "id": "111", "name": "Juventus", "fan": "Kamran", "aliases": ["juventus", "juve"]},
    {"key": "ars", "id": "359", "name": "Arsenal", "fan": "Arsenal friend", "aliases": ["arsenal"]},
    {"key": "mun", "id": "360", "name": "Manchester United", "fan": "Man Utd friend",
     "aliases": ["manchester united", "manchester utd", "man utd", "man united", "man. united", "manchester u"]},
]
LEAGUES = [
    {"key": "eng.1", "lgId": "23", "name": "Premier League", "short": "EPL",
     "los": "https://www.liveonsat.com/uk-england-premier-league.php"},
    {"key": "ita.1", "lgId": "12", "name": "Serie A", "short": "Serie A",
     "los": "https://www.liveonsat.com/europe-italy-serie-a.php"},
    {"key": "uefa.champions", "lgId": "2", "name": "Champions League", "short": "UCL",
     "los": "https://www.liveonsat.com/club-uefa-champions-league.php"},
    {"key": "uefa.europa", "lgId": "2310", "name": "Europa League", "short": "UEL",
     "los": "https://www.liveonsat.com/club-uefa-europa-league.php"},
]
IPTV_URL = "https://oldgold1877.github.io/sports-fixtures/fixtures.json"
ESPN_SCHED = "https://site.api.espn.com/apis/site/v2/sports/soccer/all/teams/{id}/schedule"
ESPN_STAND = "https://site.api.espn.com/apis/v2/sports/soccer/{lg}/standings"
ESPN_LEAGUE_LOGO = "https://a.espncdn.com/combiner/i?img=/i/leaguelogos/soccer/500/{id}.png&h=120&w=120"
ESPN_LOGO = "https://a.espncdn.com/combiner/i?img=/i/teamlogos/soccer/500/{id}.png&h=80&w=80"
FAVICON = "https://t3.gstatic.com/faviconV2?client=SOCIAL&type=FAVICON&fallback_opts=TYPE,SIZE,URL&url=https://{d}&size=256"
N_FIXTURES = 4

OFFLINE = None
if "--offline" in sys.argv:
    OFFLINE = sys.argv[sys.argv.index("--offline") + 1]


# ---------------------------------------------------------------- fetching
def fetch(url, binary=False, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-GB,en"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    return data if binary else data.decode("utf-8", errors="ignore")


def fetch_json(url, sample=None):
    if OFFLINE and sample:
        return json.load(open(os.path.join(OFFLINE, sample), encoding="utf-8"))
    return json.loads(fetch(url))


def fetch_text(url, sample=None):
    if OFFLINE and sample:
        return open(os.path.join(OFFLINE, sample), encoding="utf-8", errors="ignore").read()
    return fetch(url)


def logo_data_uri(cache_name, url):
    """Download (once) and return a data: URI, or None."""
    os.makedirs(LOGO_CACHE, exist_ok=True)
    path = os.path.join(LOGO_CACHE, cache_name)
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        if OFFLINE:
            return None
        try:
            b = fetch(url, binary=True, timeout=20)
            if len(b) < 120:  # empty / placeholder
                return None
            open(path, "wb").write(b)
        except Exception:
            return None
    b = open(path, "rb").read()
    mime = "image/png"
    if b[:4] == b"\x89PNG":
        mime = "image/png"
    elif b[:3] == b"GIF":
        mime = "image/gif"
    elif b[:2] == b"\xff\xd8":
        mime = "image/jpeg"
    elif b[:4] == b"RIFF":
        mime = "image/webp"
    elif b.lstrip()[:1] == b"<":
        mime = "image/svg+xml"
    elif b[:4] == b"\x00\x00\x01\x00":
        mime = "image/x-icon"
    return "data:%s;base64,%s" % (mime, base64.b64encode(b).decode())


# ---------------------------------------------------------------- text utils
def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


STOP = {"fc", "afc", "cf", "ac", "sc", "as", "ss", "us", "club", "de", "the", "real", "city", "united",
        "utd", "sporting", "athletic", "calcio", "football", "1907", "1909", "bk", "fk", "sk", "sv",
        "vs", "v", "at", "st", "town", "albion", "rovers", "hotspur", "and", "cp", "rc"}


def tokens(name):
    return [t for t in norm(name).split() if t not in STOP and len(t) >= 3]


def has_alias(text, aliases):
    n = " " + norm(text) + " "
    return any((" " + norm(a) + " ") in n for a in aliases)


def name_matches(text, team_name):
    n = " " + norm(text) + " "
    return any((" " + t + " ") in n for t in tokens(team_name))


# ---------------------------------------------------------------- channels
NON_EN = r"espa|deportes|mexico|m[eé]xico|argentina|brasil|brazil|chile|colombia|latam|latin|italia|deutsch|germany|austria|france|french|arabic|t[uü]rkiye|turkey|polska|portugal|alba\b|m[aá]ximo|hindi|tamil|universo|telemundo"
EN_RULES = [
    r"\bsky sports\b", r"\bsky go uk\b", r"\bsky uk\b", r"\btnt sports\b", r"\bdazn (great britain|uk|ireland|canada)\b",
    r"\bpeacock\b", r"\bparamount\+?", r"\bnbc\b", r"\busa network\b", r"\bcbs\b", r"\bbein .*english\b",
    r"\bbein sports australia\b", r"\bbein sports \d+ hd \(astro\)", r"\bsky sport \d+ nz\b", r"\bsky sport select nz\b",
    r"\bsky sport nz\b", r"\bpremier sports \d+ ireland\b", r"\bvirgin media\b", r"\brt[eé]\b", r"\bbbc\b",
    r"\bprime video uk\b", r"\bhbo max \(uk", r"\bmutv\b", r"\bcity\+", r"\bspursplay\b", r"\bsony sports ten [12]\b",
    r"\bsupersport\b", r"\boptus\b", r"\bstan\b", r"\btsn\b(?! malta)", r"\bsportsnet\b", r"\bfubo\b", r"\bkayo\b",
    r"\bespn\b", r"\bfox sports\b", r"\bitv\b", r"\bchannel (4|5)\b", r"\bviaplay uk\b", r"\blaliga ?tv\b(?! bar)",
    r"\bhub premier\b", r"\bstarhub\b", r"\bastro\b", r"\bsportsmax\b", r"\bshowmax\b", r"\bpremier league\+",
    r"\benglish\b", r"\bsports scene\b", r"\buk\b",
]


def likely_english(name):
    n = name.lower()
    if re.search(NON_EN, n):
        return False
    return any(re.search(p, n) for p in EN_RULES)


# channel name keyword -> website domain (used for the logo)
LOGO_DOMAINS = [
    (r"sky sport.* nz|sky sport select", "sky.com"), (r"sky sport.*italia|sky sport (uno|calcio|max|arena|top|2[0-9]{2})", "sport.sky.it"),
    (r"sky sport.*(austria|deutsch|mix)", "sky.com"), (r"sky sports|sky go|sky uk", "sky.com"),
    (r"tnt sports", "tntsports.co.uk"), (r"dazn", "dazn.com"), (r"bein", "beinsports.com"),
    (r"paramount", "paramountplus.com"), (r"peacock", "peacocktv.com"), (r"telemundo", "telemundo.com"),
    (r"nbc", "nbcsports.com"), (r"usa network", "usanetwork.com"), (r"cbs", "cbssports.com"),
    (r"prime video|amazon", "primevideo.com"), (r"hbo max", "hbomax.com"), (r"disney\+", "disneyplus.com"),
    (r"bbc", "bbc.co.uk/sport"), (r"\bitv\b", "itv.com"), (r"rt[eé]", "rte.ie"), (r"virgin media", "virginmedia.ie"),
    (r"premier sports", "premiersports.com"), (r"viaplay", "viaplay.com"), (r"v sport", "viaplay.com"),
    (r"canal\+", "canalplus.com"), (r"m\+ |movistar", "movistarplus.es"), (r"supersport", "supersport.com"),
    (r"sony sports ten", "sonyliv.com"), (r"ziggo", "ziggosport.nl"), (r"eleven sports", "elevensports.com"),
    (r"polsat", "polsatsport.pl"), (r"arena (sport|premium|m\d)", "tvarenasport.com"), (r"sport ?tv\d? portugal|sport tv\d", "sporttv.pt"),
    (r"cytavision", "cytavision.com.cy"), (r"nova sport", "novasports.gr"), (r"magenta", "magentatv.gr"),
    (r"digi sport", "digisport.ro"), (r"prima sport", "primasport.ro"), (r"megogo", "megogo.net"),
    (r"setanta", "setantasports.com"), (r"tabii", "tabii.com"), (r"s sport", "ssport.tv"), (r"trt", "trt.net.tr"),
    (r"blue sport", "blue.ch"), (r"play sports", "playsports.be"), (r"mtv (urheilu|katsomo)", "mtv.fi"),
    (r"tv2 play danmark|tv2 sport.*dansk", "tv2.dk"), (r"tv2 play norge|tv2 sport", "tv2.no"), (r"tv4", "tv4play.se"),
    (r"tv3", "tv3.dk"), (r"go3", "go3.lt"), (r"voyo", "voyo.sk"), (r"match", "matchtv.ru"), (r"okko", "okko.tv"),
    (r"stan\b", "stan.com.au"), (r"optus", "optus.com.au"), (r"tsn\b(?! malta)", "tsn.ca"),
    (r"sportsnet", "sportsnet.ca"), (r"fubo", "fubo.tv"), (r"espn", "espn.com"), (r"fox sports", "foxsports.com"),
    (r"mutv", "manutd.com"), (r"city\+", "mancity.com"), (r"spursplay", "tottenhamhotspur.com"),
    (r"premier league\+", "premierleague.com"), (r"servus", "servustv.com"), (r"rtl", "rtl.de"),
    (r"q sport", "qsport.kz"), (r"tring", "tring.al"), (r"art motion", "artmotion.tv"), (r"sport ?klub", "sportklub.com"),
    (r"max sport", "maxsport.bg"), (r"ring bulgaria", "ring.bg"), (r"persiana", "persiana.tv"), (r"5 (plus|sport) israel", "sport5.co.il"),
    (r"uefa", "uefa.com"), (r"sports scene", ""), (r"stan ", "stan.com.au"),
]


def channel_domain(name, href=""):
    n = name.lower()
    for pat, dom in LOGO_DOMAINS:
        if re.search(pat, n):
            return dom
    m = re.match(r"https?://(?:www\.|play\.)?([^/]+)", href or "")
    return m.group(1) if m else ""


def clean_channel(name):
    name = re.sub(r"\s*📺\s*", " ", name)
    name = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", name)  # drop ($/geo/R), [online] ...
    return re.sub(r"\s+", " ", name).strip()


# ---------------------------------------------------------------- liveonsat
def parse_liveonsat(page, comp):
    out = []
    blocks = re.split(r"<!-- block 1-->", page)
    for b in blocks[1:]:
        m = re.search(r"<div class = fLeft style=\"[^\"]*\">([^<]+)</div>", b)
        ts = re.search(r'data-timestamp="(\d+)"', b)
        if not m or not ts:
            continue
        title = html.unescape(m.group(1)).strip()
        chans, seen = [], set()
        for cm in re.finditer(r"class\s*=\s*chan_col>(.*?)</a>", b, re.S):
            seg = cm.group(1)
            raw = html.unescape(seg[seg.rfind(">") + 1:]).strip()
            raw = re.sub(r"\s+", " ", raw)
            href = re.search(r'<a href="([^"#][^"]*)"', seg)
            href = href.group(1) if href else ""
            name = clean_channel(raw)
            if not name or name.lower() in seen:
                continue
            seen.add(name.lower())
            chans.append({"name": name, "raw": raw, "streaming": "📺" in raw or "[online]" in raw.lower() or "[app]" in raw.lower(),
                          "en": likely_english(raw), "dom": channel_domain(name, href)})
        out.append({"title": title, "ts": int(ts.group(1)), "comp": comp, "channels": chans})
    return out


# ---------------------------------------------------------------- IPTV
MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
CAT_LABELS = {"SKY SPORTS PLUS": "Sky Sports+", "UHD EVENTS": "UHD Events", "INT EVENTS": "Int Events",
              "PARAMOUNT": "Paramount+", "STAN SPORTS": "Stan Sport", "PEACOCK EVENTS": "Peacock",
              "SKY SPORT NZ": "Sky Sport NZ", "TSN PLUS": "TSN+", "SPORTSNET PLUS": "Sportsnet+"}


def text_date(text, year):
    t = text.lower()
    m = re.search(r"\b(\d{1,2})[- ](jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", t)
    if m:
        return (year, MONTHS[m.group(2)], int(m.group(1)))
    m = re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b", t)
    if m and 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(1)) <= 31:
        return (int(m.group(3) or year), int(m.group(2)), int(m.group(1)))
    m = re.search(r"\b(\d{1,2}) (january|february|march|april|may|june|july|august|september|october|november|december) (\d{4})", t)
    if m:
        return (int(m.group(3)), MONTHS[m.group(2)[:3]], int(m.group(1)))
    return None


def iptv_label(text, cat):
    m = re.match(r"^\s*(.{2,40}?)\s+(?:-|:)\s+", text)
    if m and not re.search(r"\bvs?\b|\bat\b", m.group(1).lower()):
        return m.group(1).strip()
    return CAT_LABELS.get(cat, cat.title())


def parse_iptv(d):
    year = int(d.get("scraped_at", "2026")[:4])
    out = []
    for cat in d.get("categories", []):
        name = cat.get("name", "")
        if cat.get("type") == "live":
            for sec in cat.get("sections", []):
                cur = None
                for e in sec.get("entries", []):
                    if e.get("type") == "date":
                        cur = text_date(e.get("text", ""), year)
                        continue
                    tx = e.get("text", "")
                    out.append({"cat": sec.get("section") or name, "label": iptv_label(tx, name), "text": tx,
                                "date": text_date(tx, year) or cur})
        elif cat.get("type") == "events":
            for e in cat.get("events", []):
                if (e.get("sport") or "").upper() != "FOOTBALL":
                    continue
                dt = e.get("datetime", "")[:10]
                dd = tuple(int(x) for x in dt.split("-")) if dt else None
                for ch in e.get("channels", []):
                    out.append({"cat": name, "label": ch.get("name", ""), "text": e.get("name", "") + " (" + ch.get("category", "") + ")",
                                "date": dd})
        else:
            for tx in cat.get("fixtures", []) or []:
                if not isinstance(tx, str):
                    tx = json.dumps(tx)
                out.append({"cat": name, "label": iptv_label(tx, name), "text": tx, "date": text_date(tx, year)})
    return out


def opp_match(text, opp_names):
    n = " " + norm(text) + " "
    for nm in opp_names:
        toks = tokens(nm)
        if not toks and nm and len(norm(nm)) >= 2:
            toks = [norm(nm)]
        if any((" " + t + " ") in n for t in toks):
            return True
    return False


WOMEN = re.compile(r"\b(wsl|women|womens|ladies|frauen|femminile|feminin|u1[5-9]|u2[0-3])\b|\(w\)", re.I)


def smart_title(s):
    if s.isupper() and len(s) > 4:
        s = " ".join(w if w in ("UEFA", "UHD", "NZ", "TSN", "UK") else w.capitalize() for w in s.split())
    return s


def iptv_matches(entries, team, opp_names, kick_utc):
    hits, seen = [], set()
    for e in entries:
        if not has_alias(e["text"], team["aliases"]) or WOMEN.search(e["text"]):
            continue
        if not opp_match(e["text"], opp_names):
            continue
        if e["date"]:
            try:
                ed = datetime(*e["date"], tzinfo=timezone.utc)
            except ValueError:
                continue
            if abs((ed.date() - kick_utc.date()).days) > 1:
                continue
        key = (e["label"].lower(), norm(e["text"]))
        if key in seen:
            continue
        seen.add(key)
        lab = e["label"] + " " + e["cat"]
        q = re.search(r"\b(2160p|1080p|720p|540p|4k|uhd|fhd)\b", e["text"], re.I)
        m = re.match(r"^(.*?)[\s|:#-]*(\d{1,3})$", e["label"].strip())
        group, num = (m.group(1).strip(" |-"), m.group(2)) if m else (e["label"].strip(), "")
        if not group:
            group = CAT_LABELS.get(e["cat"], e["cat"].title())
        hits.append({"label": e["label"], "group": smart_title(group), "num": num,
                     "quality": q.group(1).upper().replace("P", "p") if q else "",
                     "en": likely_english(lab), "dom": channel_domain(lab)})
    return hits


# ---------------------------------------------------------------- ESPN
def stat(entry, name):
    for s in entry.get("stats", []):
        if s.get("name") == name:
            return s.get("displayValue") if s.get("displayValue") not in (None, "") else s.get("value")
    return None


def get_standings(lg):
    d = fetch_json(ESPN_STAND.format(lg=lg), "st_%s.json" % lg if lg != "eng.1" else "espn.json")
    groups = []
    for ch in d.get("children", []):
        rows = []
        for e in ch.get("standings", {}).get("entries", []):
            t = e["team"]
            rows.append({"id": t["id"], "name": t.get("displayName"), "short": t.get("shortDisplayName"),
                         "abbr": t.get("abbreviation"), "rank": int(stat(e, "rank") or 0),
                         "p": stat(e, "gamesPlayed"), "w": stat(e, "wins"), "d": stat(e, "ties"), "l": stat(e, "losses"),
                         "gd": stat(e, "pointDifferential"), "pts": stat(e, "points"),
                         "note": (e.get("note") or {}).get("description"), "noteColor": (e.get("note") or {}).get("color")})
        rows.sort(key=lambda r: r["rank"])
        groups.append({"name": ch.get("name"), "rows": rows})
    return {"season": (d.get("children") or [{}])[0].get("standings", {}).get("seasonDisplayName") or d.get("name"),
            "groups": groups}


def team_side(c, tid):
    me = [x for x in c["competitors"] if x["team"]["id"] == tid][0]
    op = [x for x in c["competitors"] if x["team"]["id"] != tid][0]
    return me, op


def score_of(x):
    s = x.get("score")
    if isinstance(s, dict):
        return s.get("displayValue")
    return s


def get_team(team):
    fx = fetch_json(ESPN_SCHED.format(id=team["id"]) + "?fixture=true", "sched_%s.json" % team["id"])
    rs = fetch_json(ESPN_SCHED.format(id=team["id"]), "res_%s.json" % team["id"])
    fixtures, last = [], None
    for e in fx.get("events", []):
        c = e["competitions"][0]
        st = c["status"]["type"]
        if st.get("completed"):
            continue
        me, op = team_side(c, team["id"])
        lg = e.get("league") or {}
        fixtures.append({"id": e["id"], "utc": e["date"], "comp": lg.get("slug"), "compId": lg.get("alternateId") or lg.get("id"), "compName": lg.get("shortName") or lg.get("name"),
                         "round": (e.get("seasonType") or {}).get("name"), "state": st.get("state"),
                         "status": st.get("shortDetail") if st.get("state") == "in" else None,
                         "home": me["homeAway"] == "home", "venue": (c.get("venue") or {}).get("fullName"),
                         "opp": {"id": op["team"]["id"], "name": op["team"]["displayName"], "short": op["team"].get("shortDisplayName"),
                                 "abbr": op["team"].get("abbreviation")},
                         "score": [score_of(me), score_of(op)] if st.get("state") == "in" else None,
                         "espnTv": [b.get("media", {}).get("shortName") for b in c.get("broadcasts", []) if b.get("media")]})
    fixtures.sort(key=lambda f: f["utc"])
    done = []
    for e in rs.get("events", []) + fx.get("events", []):
        c = e["competitions"][0]
        if c["status"]["type"].get("completed"):
            done.append(e)
    if done:
        e = max(done, key=lambda e: e["date"])
        c = e["competitions"][0]
        me, op = team_side(c, team["id"])
        lg = e.get("league") or {}
        last = {"utc": e["date"], "compName": lg.get("shortName") or lg.get("name"), "home": me["homeAway"] == "home",
                "opp": {"id": op["team"]["id"], "name": op["team"]["displayName"]},
                "score": [score_of(me), score_of(op)],
                "res": "W" if me.get("winner") else ("L" if op.get("winner") else "D")}
    return fixtures[:N_FIXTURES], last


def parse_utc(s):
    s = s.replace("Z", "+00:00")
    if re.search(r"T\d\d:\d\d\+", s):
        s = s.replace("+", ":00+", 1)
    return datetime.fromisoformat(s)


def find_los(los_list, team, f):
    k = parse_utc(f["utc"]).timestamp()
    best = None
    for x in los_list:
        if abs(x["ts"] - k) > 4 * 3600:
            continue
        if not has_alias(x["title"], team["aliases"]):
            continue
        if not opp_match(x["title"], [f["opp"]["name"], f["opp"]["short"], f["opp"]["abbr"]]):
            continue
        best = x
        break
    return best


# ---------------------------------------------------------------- page shell (the template is body content)
PAGE_HEAD = """<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Maekinest">
<meta name="theme-color" content="#0f1411">
<style>:root{color-scheme:light dark;padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)}body{margin:0;font:14px system-ui,-apple-system,sans-serif}img{max-width:100%}[hidden]{display:none!important}</style>
</head>
<body>
"""


# ---------------------------------------------------------------- main
def main():
    errors = []
    now = datetime.now(timezone.utc)

    los = {}
    for lg in LEAGUES:
        try:
            page = fetch_text(lg["los"], lg["los"].rsplit("/", 1)[1].replace(".php", ".html"))
            los[lg["key"]] = parse_liveonsat(page, lg["key"])
        except Exception as ex:
            errors.append("liveonsat %s: %s" % (lg["short"], ex))
            los[lg["key"]] = []
    all_los = [x for v in los.values() for x in v]

    try:
        iptv_raw = fetch_json(IPTV_URL, "fixtures.json")
        iptv = parse_iptv(iptv_raw)
        iptv_at = iptv_raw.get("scraped_at")
    except Exception as ex:
        errors.append("IPTV list: %s" % ex)
        iptv, iptv_at = [], None

    teams_out, logo_ids, domains = [], set(), set()
    league_ids = set(lg["lgId"] for lg in LEAGUES)
    for t in TEAMS:
        logo_ids.add(t["id"])
        try:
            fixtures, last = get_team(t)
        except Exception as ex:
            errors.append("ESPN %s: %s" % (t["name"], ex))
            fixtures, last = [], None
        for f in fixtures:
            logo_ids.add(f["opp"]["id"])
            if f.get("compId"):
                league_ids.add(f["compId"])
            m = find_los(all_los, t, f)
            f["tv"] = m["channels"] if m else []
            f["tvListed"] = bool(m)
            f["iptv"] = iptv_matches(iptv, t, [f["opp"]["name"], f["opp"]["short"], f["opp"]["abbr"]], parse_utc(f["utc"]))
            for ch in f["tv"] + f["iptv"]:
                if ch.get("dom"):
                    domains.add(ch["dom"])
        if last:
            logo_ids.add(last["opp"]["id"])
        teams_out.append({"key": t["key"], "id": t["id"], "name": t["name"], "fixtures": fixtures, "last": last})

    standings = []
    for lg in LEAGUES:
        try:
            s = get_standings(lg["key"])
            for g in s["groups"]:
                for r in g["rows"]:
                    logo_ids.add(r["id"])
            standings.append({"key": lg["key"], "lgId": lg["lgId"], "name": lg["name"], "short": lg["short"], **s})
        except Exception as ex:
            errors.append("Standings %s: %s" % (lg["short"], ex))

    # logos (cached on disk after first run)
    from concurrent.futures import ThreadPoolExecutor
    logos = {}

    def club(i):
        return "t:" + i, logo_data_uri("team_%s.png" % i, ESPN_LOGO.format(id=i))

    def chan(d):
        host = d if (d.count(".") > 1 or "/" in d) else "www." + d
        return "d:" + d, logo_data_uri("fav2_%s.png" % re.sub(r"[^a-z0-9.]", "_", d), FAVICON.format(d=host))

    def league(i):
        return "l:" + i, logo_data_uri("league_%s.png" % i, ESPN_LEAGUE_LOGO.format(id=i))

    with ThreadPoolExecutor(8) as ex:
        for k, v in list(ex.map(club, sorted(logo_ids))) + list(ex.map(chan, sorted(domains))) + list(ex.map(league, sorted(league_ids))):
            if v:
                logos[k] = v

    data = {"generated": now.isoformat(timespec="seconds"), "iptvScraped": iptv_at, "teams": teams_out,
            "standings": standings, "logos": logos, "errors": errors,
            "sources": {"iptv": "https://oldgold1877.github.io/sports-fixtures/",
                        "tv": {lg["short"]: lg["los"] for lg in LEAGUES}}}
    out = HERE
    if "--out" in sys.argv:
        out = os.path.abspath(sys.argv[sys.argv.index("--out") + 1])
    os.makedirs(out, exist_ok=True)
    json.dump(data, open(os.path.join(out, "data.json"), "w"), separators=(",", ":"))
    tpl_path = os.path.join(HERE, "template.html")
    if os.path.exists(tpl_path):
        tpl = open(tpl_path, encoding="utf-8").read()
        blob = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
        page = tpl.replace("/*__DATA__*/null", blob)
        if not page.lstrip().lower().startswith("<!doctype"):
            page = PAGE_HEAD + page + "\n</body>\n</html>\n"
        open(os.path.join(out, "index.html"), "w", encoding="utf-8").write(page)
    print("ok: %d teams, %d logos, %d errors %s" % (len(teams_out), len(logos), len(errors), errors))


if __name__ == "__main__":
    main()
