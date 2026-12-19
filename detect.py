"""Clipwise detection engine: clipboard text -> the one obvious next action.

Everything here is local and must stay fast (<50ms warm): the card has to appear
before the user's hand leaves Ctrl+C. Only fuzzy cases are handed to the AI, and
only when the user presses the key.
"""
import ast
import operator
import os
import re
import tomllib
import threading
import json
import urllib.request
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.parse import quote


@dataclass
class Action:
    label: str
    kind: str      # "open" (payload = url) | "copy" (payload = text) | "ai" (payload = task)
    payload: str


@dataclass
class Suggestion:
    kind: str      # short tag shown on the card, e.g. "Address"
    icon: str
    preview: str   # what we understood, in human words
    actions: list = field(default_factory=list)


# ---------- guards: never touch secrets ----------

SECRET_RE = re.compile(r"^(sk-|ghp_|xox[bp]-|AKIA|eyJ)[\w\-\.]{10,}$")


def looks_secret(t: str) -> bool:
    if SECRET_RE.match(t):
        return True
    # single token, password-shaped: mixes 3+ character classes, no spaces
    if " " not in t and 8 <= len(t) <= 64 and not t.isdigit():
        classes = sum(bool(re.search(p, t)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^\w]"))
        if classes >= 3 and not re.match(r"^(https?://|www\.)", t) and "@" not in t:
            return True
    return False


# ---------- tracking numbers ----------

TRACKING_RES = [
    re.compile(r"^1Z[0-9A-Z]{16}$"),            # UPS
    re.compile(r"^[A-Z]{2}\d{9}[A-Z]{2}$"),     # UPU S10: India Post, Royal Mail, USPS intl...
    re.compile(r"^TBA\d{12}$"),                 # Amazon Logistics
    re.compile(r"^9[234]\d{20}$"),              # USPS
]


def detect_tracking(t):
    s = t.replace(" ", "").upper()
    if any(r.match(s) for r in TRACKING_RES):
        return Suggestion("Parcel", "📦", f"Tracking number {s}", [
            Action("Track parcel", "open", f"https://t.17track.net/en#nums={s}"),
        ])


# ---------- phone / email ----------

def detect_phone(t):
    s = re.sub(r"[\s\-().]", "", t)
    if not re.fullmatch(r"\+?\d{10,15}", s):
        return None
    # shortcut: bare 10-digit numbers assume India (+91); make the default country a setting if shipped abroad
    if re.fullmatch(r"[6-9]\d{9}", s):
        s = "+91" + s
    elif re.fullmatch(r"0[6-9]\d{9}", s):
        s = "+91" + s[1:]
    elif not s.startswith("+"):
        return None
    digits = s[1:]
    return Suggestion("Phone", "📞", f"Phone number {s}", [
        Action("WhatsApp", "open", f"https://wa.me/{digits}"),
        Action("Call", "open", f"tel:{s}"),
    ])


EMAIL_RE = re.compile(r"^[\w.+-]+@[\w-]+\.[\w.-]+$")


def detect_email(t):
    if EMAIL_RE.match(t):
        return Suggestion("Email", "✉️", t, [Action("Write email", "open", f"mailto:{t}")])


# ---------- math ----------

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv, ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}


def _eval(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in OPS:
        if isinstance(node.op, ast.Pow) and abs(_eval(node.right)) > 100:
            raise ValueError("exponent too large")
        return OPS[type(node.op)](_eval(node.left), _eval(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in OPS:
        return OPS[type(node.op)](_eval(node.operand))
    raise ValueError("unsupported")


def fmt_num(x):
    if abs(x - round(x)) < 1e-9:
        return f"{int(round(x)):,}"
    return f"{x:,.2f}".rstrip("0").rstrip(".")


def detect_math(t):
    if not re.fullmatch(r"[\d\s.,+\-*/x×÷%^()]+", t) or not re.search(r"\d\s*[+\-*/x×÷^%]\s*\d|\d\s*%", t):
        return None
    if re.fullmatch(r"[\d\s\-]+", t):   # dates/ids like 2026-12-19 or 98-765 are not sums
        return None
    expr = (t.replace(",", "").replace("×", "*").replace("x", "*").replace("÷", "/").replace("^", "**"))
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", expr)
    try:
        val = _eval(ast.parse(expr, mode="eval").body)
    except Exception:
        return None
    res = fmt_num(val)
    return Suggestion("Math", "🧮", f"{t.strip()} = {res}", [Action(f"Copy {res}", "copy", res.replace(",", ""))])


# ---------- currency ----------

# shortcut: offline fallback rates (INR per unit, Dec 2026 approx); refreshed live at startup when online
RATES_INR = {"USD": 88.0, "EUR": 96.0, "GBP": 112.0, "AED": 24.0, "JPY": 0.58, "SGD": 66.0,
             "AUD": 57.0, "CAD": 63.0, "INR": 1.0}
SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY", "₹": "INR", "rs": "INR", "rs.": "INR"}
_CODES = "|".join(RATES_INR)
AMT = r"(\d[\d,]*(?:\.\d+)?)\s*(k|m|mn|lakh|cr)?"
CUR_RE = re.compile(rf"^(?:([$€£¥₹]|rs\.?|{_CODES})\s*{AMT}|{AMT}\s*([$€£¥₹]|{_CODES}|dollars?|euros?|rupees?))$", re.I)
MULT = {"k": 1e3, "m": 1e6, "mn": 1e6, "lakh": 1e5, "cr": 1e7}
WORDS = {"dollar": "USD", "dollars": "USD", "euro": "EUR", "euros": "EUR", "rupee": "INR", "rupees": "INR"}


def refresh_rates():
    def run():
        try:
            with urllib.request.urlopen("https://open.er-api.com/v6/latest/INR", timeout=4) as r:
                data = json.load(r)["rates"]
            for c in RATES_INR:
                if data.get(c):
                    RATES_INR[c] = 1 / data[c]
        except Exception:
            pass  # offline: keep fallback table
    threading.Thread(target=run, daemon=True).start()


def detect_currency(t):
    m = CUR_RE.match(t.strip())
    if not m:
        return None
    sym, amt, mult = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(6), m.group(4), m.group(5))
    sym = sym.lower()
    code = SYMBOLS.get(sym) or WORDS.get(sym) or sym.upper()
    if code not in RATES_INR:
        return None
    value = float(amt.replace(",", "")) * MULT.get((mult or "").lower(), 1)
    target = "USD" if code == "INR" else "INR"
    out = value * RATES_INR[code] / RATES_INR[target]
    sign = "₹" if target == "INR" else "$"
    res = f"{sign}{fmt_num(round(out, 2))}"
    return Suggestion("Money", "💱", f"{fmt_num(value)} {code} ≈ {res}", [Action(f"Copy {res}", "copy", res)])


# ---------- units ----------

UNITS = {  # unit -> (target unit, factor)
    "kg": ("lb", 2.20462), "kgs": ("lb", 2.20462), "lb": ("kg", 0.453592), "lbs": ("kg", 0.453592),
    "km": ("mi", 0.621371), "mi": ("km", 1.60934), "miles": ("km", 1.60934), "mile": ("km", 1.60934),
    "cm": ("in", 0.393701), "in": ("cm", 2.54), "inch": ("cm", 2.54), "inches": ("cm", 2.54),
    "ft": ("m", 0.3048), "feet": ("m", 0.3048), "m": ("ft", 3.28084), "oz": ("g", 28.3495),
    "g": ("oz", 0.035274), "l": ("gal", 0.264172), "gal": ("L", 3.78541), "ml": ("fl oz", 0.033814),
}
UNIT_RE = re.compile(r"^(-?\d+(?:\.\d+)?)\s*(°?\s?[cf]|" + "|".join(sorted(UNITS, key=len, reverse=True)) + r")\.?$", re.I)
FTIN_RE = re.compile(r"^(\d+)\s*(?:ft|feet|')\s*(\d+(?:\.\d+)?)\s*(?:in|inches|\"|'')?$", re.I)


def detect_units(t):
    s = t.strip()
    m = FTIN_RE.match(s)
    if m:
        cm = int(m.group(1)) * 30.48 + float(m.group(2)) * 2.54
        res = f"{fmt_num(round(cm))} cm"
        return Suggestion("Units", "📏", f"{s} = {res}", [Action(f"Copy {res}", "copy", res)])
    m = UNIT_RE.match(s)
    if not m:
        return None
    v, u = float(m.group(1)), m.group(2).lower().replace("°", "").replace(" ", "")
    if u == "f":
        res = f"{fmt_num(round((v - 32) * 5 / 9, 1))} °C"
    elif u == "c":
        res = f"{fmt_num(round(v * 9 / 5 + 32, 1))} °F"
    else:
        tgt, f = UNITS[u]
        res = f"{fmt_num(round(v * f, 2))} {tgt}"
    return Suggestion("Units", "📏", f"{s} = {res}", [Action(f"Copy {res}", "copy", res)])


# ---------- dates -> calendar ----------

DATE_HINT = re.compile(
    r"\b(mon|tues?|wed(nes)?|thu(rs)?|fri|sat(ur)?|sun)(day)?\b|\b(today|tomorrow|tonight|next week)\b|"
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2}\b|\b\d{1,2}(st|nd|rd|th)?\s+"
    r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)|\b\d{1,2}(:\d{2})?\s?(am|pm)\b", re.I)
TIME_HINT = re.compile(r"\b\d{1,2}(:\d{2})?\s?(am|pm)\b|\b\d{1,2}:\d{2}\b|\b(noon|tonight|evening|morning)\b", re.I)

_search_dates = None


def warm_dates():
    """dateparser takes ~1s to import; do it off the hot path at startup."""
    global _search_dates
    from dateparser.search import search_dates
    search_dates("meeting tomorrow at 5pm", languages=["en"])
    _search_dates = search_dates


def detect_date(t):
    if len(t) > 160 or not DATE_HINT.search(t):
        return None
    if _search_dates is None:
        warm_dates()
    found = _search_dates(t, languages=["en"], settings={"PREFER_DATES_FROM": "future"})
    if not found:
        return None
    phrase, when = max(found, key=lambda p: len(p[0]))
    title = re.sub(r"\s{2,}", " ", t.replace(phrase, " ")).strip(" ,.-:@") or "Event"
    title = re.sub(r"(\s+\b(on|at|by|next|this|coming)\b)+$", "", title, flags=re.I).strip(" ,.-:@") or "Event"
    if TIME_HINT.search(t):
        dates = f"{when:%Y%m%dT%H%M%S}/{when + timedelta(hours=1):%Y%m%dT%H%M%S}"
        pretty = f"{when:%a %d %b, %I:%M %p}".replace(" 0", " ")
    else:
        dates = f"{when:%Y%m%d}/{when + timedelta(days=1):%Y%m%d}"
        pretty = f"{when:%a %d %b} (all day)"
    url = f"https://calendar.google.com/calendar/render?action=TEMPLATE&text={quote(title)}&dates={dates}"
    return Suggestion("Event", "📅", f"{title} · {pretty}", [Action("Add to calendar", "open", url)])


# ---------- addresses ----------

STREET = re.compile(r"\b(road|rd|street|st|avenue|ave|lane|ln|marg|nagar|sector|block|floor|flat|apartments?|"
                    r"colony|layout|cross|main|blvd|boulevard|drive|dr|way|chowk|society|tower|phase)\b\.?", re.I)
PIN = re.compile(r"\b[1-9]\d{5}\b|\b\d{5}(-\d{4})?\b")


def detect_address(t):
    if len(t) > 250 or t.count("\n") > 5 or "http" in t:
        return None
    score = bool(STREET.search(t)) + bool(PIN.search(t)) + (t.count(",") >= 2) + bool(re.search(r"\d", t))
    if score >= 3:
        one_line = re.sub(r"\s*\n\s*", ", ", t.strip())
        q = quote(one_line)
        return Suggestion("Address", "📍", one_line, [
            Action("Directions", "open", f"https://www.google.com/maps/dir/?api=1&destination={q}"),
            Action("Show on map", "open", f"https://www.google.com/maps/search/?api=1&query={q}"),
        ])


# ---------- fuzzy: handed to AI on keypress ----------

ERR_RE = re.compile(r"Traceback \(most recent call last\)|\b\w*(Error|Exception)\b:|npm ERR!|error TS\d+|"
                    r"^fatal:|Segmentation fault|command not found|is not recognized as", re.M)


def detect_fuzzy(t):
    if ERR_RE.search(t):
        first = next((l for l in reversed(t.strip().splitlines()) if l.strip()), t)[:90]
        return Suggestion("Error", "🛠️", first, [Action("Explain & fix", "ai", "fix")])
    letters = [c for c in t if c.isalpha()]
    if len(letters) >= 4 and sum(ord(c) > 0x24F for c in letters) / len(letters) > 0.3:
        return Suggestion("Foreign text", "🌐", t[:90], [Action("Translate", "ai", "translate")])
    if len(t) > 700:
        return Suggestion("Long read", "📄", f"{len(t.split()):,} words", [Action("TL;DR", "ai", "tldr")])


# ---------- custom actions: rules the user writes once in ~/.clipwise-actions.toml ----------

CUSTOM_PATH = os.path.expanduser("~/.clipwise-actions.toml")
CUSTOM = {"mtime": None, "rules": [], "error": None}  # error: human message for the tray, None when the file is fine
SAFE_SCHEMES = ("https://", "http://", "mailto:", "tel:")  # never file: or programs; a rules file must not launch code


def load_custom(path):
    """Parse a rules file into (name, icon, regex, preview, actions). Raises ValueError with a human message."""
    with open(path, "rb") as f:
        data = tomllib.load(f)  # TOMLDecodeError is a ValueError
    rules = []
    for i, r in enumerate(data.get("rule", []), 1):
        where = f"Rule {i} ({r.get('name', 'unnamed')})"
        if "match" not in r:
            raise ValueError(f"{where}: missing 'match'")
        try:
            rx = re.compile(r["match"])
        except re.error as e:
            raise ValueError(f"{where}: bad pattern: {e}")
        acts = r.get("actions") or []
        if not acts:
            raise ValueError(f"{where}: needs at least one action")
        for a in acts:
            if "label" not in a or ("open" in a) == ("copy" in a):
                raise ValueError(f"{where}: each action needs a label and exactly one of 'open' or 'copy'")
            if "open" in a and not a["open"].lower().startswith(SAFE_SCHEMES):
                raise ValueError(f"{where}: 'open' must start with https://, http://, mailto: or tel:")
        rules.append((r.get("name", "Custom"), r.get("icon", "⚡"), rx, r.get("preview", "{0}"), acts[:3]))
    return rules


def custom_rules():
    """Rules from CUSTOM_PATH, reloaded whenever the file is saved (one stat per copy, ~µs)."""
    try:
        mtime = os.stat(CUSTOM_PATH).st_mtime
    except OSError:
        mtime = None
    if mtime != CUSTOM["mtime"]:
        CUSTOM["mtime"] = mtime
        try:
            CUSTOM["rules"], CUSTOM["error"] = (load_custom(CUSTOM_PATH) if mtime else []), None
        except (OSError, ValueError) as e:
            CUSTOM["rules"], CUSTOM["error"] = [], str(e)
    return CUSTOM["rules"]


def _fill(template, m, url):
    """'{1}' / '{name}' / '{0}' -> the match's groups; URL-encoded inside links so a clip can't change the link's target."""
    def sub(k):
        key = k.group(1)
        try:
            v = m.group(int(key) if key.isdigit() else key) or ""
        except IndexError:
            return k.group(0)
        return quote(v, safe="/") if url else v  # '/' kept for owner/repo paths; it can't change scheme or host
    return re.sub(r"\{(\w+)\}", sub, template)


def detect_custom(t):
    for name, icon, rx, preview, acts in custom_rules():
        m = rx.fullmatch(t)  # whole clip only: a loose user pattern can't fire on passwords inside other text
        if m:
            return Suggestion(name, icon, _fill(preview, m, False), [
                Action(a["label"], "open", _fill(a["open"], m, True)) if "open" in a
                else Action(a["label"], "copy", _fill(a["copy"], m, False)) for a in acts])


# order matters: most specific first
DETECTORS = [detect_tracking, detect_phone, detect_email, detect_currency, detect_units,
             detect_math, detect_date, detect_address, detect_fuzzy]


def detect(text: str):
    t = (text or "").strip()
    if not t or len(t) > 20000:
        return None
    # user rules go before the secret guard: ids like owner/repo#12 look password-shaped, and a rule is an explicit opt-in
    s = detect_custom(t)
    if s:
        return s
    if looks_secret(t):
        return None
    for d in DETECTORS:
        s = d(t)
        if s:
            return s
    return None
