"""Puck Ledger: a dependency-free, local-first espresso journal."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from datetime import datetime, timezone
import csv, io, json, math, os, re, sqlite3, tempfile
import http.client
import threading
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
DB = Path(os.environ.get("DATA_DIR", ROOT / "data")) / "espresso.db"
PORT = int(os.environ.get("PORT", "8080"))
LISTEN_HOST = os.environ.get("LISTEN_HOST", "127.0.0.1")
FIELDS = ("person", "beans", "roast_date", "grind", "inner_grind", "dose", "yield_g", "seconds", "method", "taste", "body", "rating", "notes")
TASTES = ("Balanced", "Sour", "Bitter", "Both sour and bitter", "Not tasted")
BODIES = ("Just right", "Thin", "Too heavy", "Not recorded")
METHODS = ("Auto double", "Manual", "Auto single", "Other")
TARE_FIELDS = ("dose_tare", "yield_tare")


# Restrict accepted HTTP authorities even on loopback (DNS-rebinding defense).
# Custom host names are exact, not patterns, and should represent trusted ingress.
def parse_authority(value):
    if not value or not re.fullmatch(r"(?:[A-Za-z0-9.-]+|\[[A-Fa-f0-9:.]+\])(?::[0-9]{1,5})?", value):
        raise ValueError("Invalid HTTP authority.")
    parsed = urlsplit("//" + value)
    return parsed.hostname, parsed.port


def allowed_hosts(value):
    hosts = {"localhost", "127.0.0.1", "::1"}
    for name in filter(None, (item.strip() for item in value.split(","))):
        host, port = parse_authority(name)
        if port is not None:
            raise ValueError("CREMA_ALLOWED_HOSTS accepts literal host names without ports.")
        hosts.add(host)
    return frozenset(hosts)


ALLOWED_HOSTS = allowed_hosts(os.environ.get("CREMA_ALLOWED_HOSTS", ""))

def connect():
    c = sqlite3.connect(DB, timeout=10)
    c.row_factory = sqlite3.Row
    return c

def init():
    DB.parent.mkdir(parents=True, exist_ok=True)
    with connect() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS shots (
          id INTEGER PRIMARY KEY, created TEXT NOT NULL, person TEXT NOT NULL,
          beans TEXT NOT NULL, roast_date TEXT, grind REAL NOT NULL, inner_grind REAL,
          dose REAL NOT NULL, yield_g REAL NOT NULL, seconds REAL, method TEXT NOT NULL,
          taste TEXT NOT NULL, body TEXT NOT NULL, rating INTEGER, notes TEXT NOT NULL)""")
        # Keep the optional equipment weights separate from individual shots.
        # Adding this table is non-destructive for journals from earlier versions.
        c.execute("""CREATE TABLE IF NOT EXISTS tare_settings (
          id INTEGER PRIMARY KEY CHECK(id=1), dose_tare REAL, yield_tare REAL)""")
        c.execute("INSERT OR IGNORE INTO tare_settings (id) VALUES (1)")


def read_tares():
    with connect() as c:
        return dict(c.execute("SELECT dose_tare, yield_tare FROM tare_settings WHERE id=1").fetchone())


def validate_tares(d):
    if not isinstance(d, dict) or set(d) != set(TARE_FIELDS):
        raise ValueError("Provide both equipment weights, using null for an unset weight.")
    weights = []
    for key in TARE_FIELDS:
        value = d[key]
        if value is not None:
            if isinstance(value, bool):
                raise ValueError("Tare weights must be valid grams.")
            try:
                value = float(value)
            except (TypeError, ValueError, OverflowError):
                raise ValueError("Tare weights must be valid grams.")
            if not math.isfinite(value) or not 0 < value <= 5000:
                raise ValueError("Tare weights must be above 0 and at most 5000 g.")
        weights.append(value)
    return weights


def validate(d):
    if not isinstance(d, dict): raise ValueError("Expected a shot object.")
    def label(k, limit, required=False):
        v = d.get(k, "")
        if not isinstance(v, str): raise ValueError(f"{k} must be text.")
        v = v.strip()
        if len(v) > limit or (required and not v): raise ValueError(f"Check {k}.")
        return v
    def num(k, lo, hi, optional=False, integer=False):
        v = d.get(k)
        if v is None or v == "":
            if optional: return None
            raise ValueError(f"Enter {k.replace('_g','')}.")
        if isinstance(v, bool): raise ValueError(f"Check {k}.")
        try: v = float(v)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"Enter a valid {k}.")
        if not math.isfinite(v) or not lo <= v <= hi or (integer and not v.is_integer()):
            raise ValueError(f"{k} must be between {lo} and {hi}.")
        return int(v) if integer else v
    roast = label("roast_date", 10)
    if roast:
        try: datetime.strptime(roast, "%Y-%m-%d")
        except ValueError: raise ValueError("Use a valid roast date.")
    method, taste, body = label("method", 30), label("taste", 30), label("body", 30)
    if method not in METHODS or taste not in TASTES or body not in BODIES:
        raise ValueError("Choose a valid method, taste and body.")
    return (label("person", 60, True), label("beans", 120, True), roast or None,
            num("grind", 0, 100), num("inner_grind", 1, 100, True),
            num("dose", 1, 50), num("yield_g", 1, 300), num("seconds", 1, 180, True),
            method, taste, body, num("rating", 1, 5, True, True), label("notes", 1500))

def list_shots():
    with connect() as c: return [dict(row) for row in c.execute("SELECT * FROM shots ORDER BY id DESC")]

def csv_export(rows):
    s = io.StringIO()
    w = csv.DictWriter(s, fieldnames=["id", "created", *FIELDS, "ratio"])
    w.writeheader()
    for row in rows:
        row = dict(row)
        row["ratio"] = round(row["yield_g"] / row["dose"], 3)
        # Prevent spreadsheet formula interpretation of user-entered text.
        for key,v in row.items():
            if isinstance(v, str) and v.startswith(("=", "+", "-", "@", "\t", "\r")): row[key] = "'" + v
        w.writerow(row)
    return s.getvalue().encode("utf-8-sig")

# Optional AI advice is an operator-configured, explicit network action.
# No shot identities, free-text notes, timestamps or journal exports are sent.
AI_FIELDS = ("grind", "inner_grind", "dose", "yield_g", "seconds", "method", "taste", "body", "rating")
AI_MAX_BYTES = 32768
AI_TIMEOUT = 45
AI_SLOT = threading.BoundedSemaphore(1)
AI_NEXT_ALLOWED = 0.0
AI_COOLDOWN = 3
AI_PROMPT = (
    "You are an espresso dial-in assistant. Give a brief second opinion about "
    "the next normal shot, using ONLY the provided measurements and taste labels. "
    "Explain or supplement the built-in rule suggestion; disagree only with an "
    "explicit reason grounded in the evidence. Suggest one small recipe change "
    "at most, or repeat the recipe if evidence is insufficient. Higher outer "
    "grind settings mean coarser on the reference machine, but machines vary. "
    "Basket capacity is unknown: do not suggest increasing dose; a rule-suggested "
    "decrease is okay. Do not invent inner burr changes, equipment, calibration, "
    "or unrecorded flavors. "
    "For near-chokes, do not prolong extraction. Explain why, "
    "acknowledge uncertainty, and what to observe next. Keep it under 120 words; "
    "use plain text, no Markdown or links. This is advice, not an automatic setting."
)


def ai_config(env):
    """Return a validated operator-only endpoint; fail closed when incomplete."""
    if env.get("PUCK_AI_ENABLED", "").strip().lower() != "true":
        return None
    url = env.get("PUCK_AI_BASE_URL", "").strip()
    model = env.get("PUCK_AI_MODEL", "").strip()
    key = env.get("PUCK_AI_API_KEY", "")
    try:
        parsed = urlsplit(url)
        port = parsed.port
        if (parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment or any(ord(c) <= 32 for c in url)
                or not model or len(model) > 200 or any(ord(c) < 32 for c in model)
                or len(key) > 4096 or any(ord(c) < 32 or ord(c) > 126 for c in key)):
            return None
        return (parsed.scheme, parsed.hostname, port,
                parsed.path.rstrip("/") + "/chat/completions", model, key,
                env.get("PUCK_AI_NO_THINK", "").strip().lower() == "true")
    except ValueError:
        return None


AI_CONFIG = ai_config(os.environ)


# The local rule's action is intentionally a closed vocabulary. Never forward
# arbitrary browser text (including the generated explanation or user notes).
AI_RULE_ACTIONS = frozenset((
    "Recheck grinder range and puck prep.",
    "Repeat your last good recipe.",
    "Check puck prep, then repeat.",
    "Repeat with careful puck prep.",
    "Save this as your baseline.",
    "Repeat the recipe once.",
    "Keep this setup for your next drink.",
))


def validate_rule_action(action):
    if not isinstance(action, str) or len(action) > 80:
        raise ValueError("Invalid rule suggestion.")
    if action in AI_RULE_ACTIONS:
        return action
    for pattern, lo, hi in (
        (r"Grind (\d{1,3}(?:\.\d)?) \(one step (?:coarser|finer)\)\.", 0, 100),
        (r"Aim for (\d{1,3}(?:\.\d)?) g out\.", 1, 300),
        (r"Reduce dose to (\d{1,3}(?:\.\d)?) g\.", 1, 50),
    ):
        match = re.fullmatch(pattern, action, flags=re.ASCII)
        if match and lo <= float(match[1]) <= hi:
            return action
    raise ValueError("Invalid rule suggestion.")


def ai_context(shot_id):
    """Only the selected shot and three recent same-bean/barista/bag recipes."""
    fields = ",".join(AI_FIELDS)
    with connect() as c:
        shot = c.execute(
            f"SELECT {fields},person,beans,roast_date FROM shots WHERE id=?", (shot_id,)
        ).fetchone()
        if shot is None:
            return None
        prior = c.execute(
            f"""SELECT {fields} FROM shots WHERE id < ? AND lower(trim(person))=lower(trim(?))
              AND lower(trim(beans))=lower(trim(?))
              AND coalesce(roast_date,'')=coalesce(?,'') ORDER BY id DESC LIMIT 3""",
            (shot_id, shot["person"], shot["beans"], shot["roast_date"]),
        ).fetchall()

    def measurements(row):
        # SQLite restored/manual data might not have passed current API validation.
        # Recheck every outbound field so arbitrary text never leaves the journal.
        def number(key, lo, hi, required=False, integer=False):
            value = row[key]
            if (type(value) not in (int, float) or not math.isfinite(value)
                    or not lo <= value <= hi or (integer and int(value) != value)):
                if required:
                    raise ValueError("Shot measurements must be valid numbers.")
                return None
            return value

        def label(key, allowed, fallback):
            return row[key] if row[key] in allowed else fallback

        dose = number("dose", 1, 50, required=True)
        yield_g = number("yield_g", 1, 300, required=True)
        return {
            "grind": number("grind", 0, 100, required=True),
            "inner_grind": number("inner_grind", 1, 100),
            "dose": dose, "yield_g": yield_g,
            "seconds": number("seconds", 1, 180),
            "method": label("method", METHODS, "Other"),
            "taste": label("taste", TASTES, "Not tasted"),
            "body": label("body", BODIES, "Not recorded"),
            "rating": number("rating", 1, 5, integer=True),
            "ratio": round(yield_g / dose, 3),
        }

    history = []
    for row in prior:
        try:
            history.append(measurements(row))
        except ValueError:
            continue  # Never include a malformed restored recipe.
    return {"shot": measurements(shot), "prior_shots_most_recent_first": history}

def ask_ai(config, context):
    scheme, host, port, path, model, key, no_think = config
    # Direct connection only: no environment proxies, redirect-following or
    # request-controlled destinations. Use normal TLS verification for HTTPS.
    client = (http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection)(
        host, port, timeout=AI_TIMEOUT)
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    payload = json.dumps({
        "model": model,
        "messages": [{"role": "system", "content": AI_PROMPT},
                     {"role": "user", "content": json.dumps(context, allow_nan=False) + ("\n/no_think" if no_think else "")}],
        "max_tokens": 300,
        "stream": False,
    }, allow_nan=False).encode()
    deadline = time.monotonic() + AI_TIMEOUT
    try:
        client.request("POST", path, body=payload, headers=headers)
        response = client.getresponse()
        if response.status != 200:
            raise ValueError("AI provider request failed.")
        chunks = bytearray()
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("AI request timed out.")
            if client.sock is not None:
                client.sock.settimeout(remaining)
            chunk = response.read1(min(4096, AI_MAX_BYTES + 1 - len(chunks)))
            if not chunk:
                break
            chunks.extend(chunk)
            if len(chunks) > AI_MAX_BYTES:
                raise ValueError("AI response too large.")
        answer = json.loads(chunks)["choices"][0]["message"]["content"]
        if not isinstance(answer, str) or not answer.strip() or len(answer) > 2400:
            raise ValueError("Invalid AI advice.")
        return answer.strip()
    finally:
        client.close()


class Handler(BaseHTTPRequestHandler):
    def parse_request(self):
        if not super().parse_request():
            return False
        authorities = self.headers.get_all("Host", [])
        try:
            allowed = len(authorities) == 1 and parse_authority(authorities[0])[0] in ALLOWED_HOSTS
        except ValueError:
            allowed = False
        if not allowed:
            self.reply(403, {"error": "Host not allowed."})
            return False
        return True

    def reply(self, status, data, mime="application/json; charset=utf-8", attachment=None):
        if not isinstance(data, bytes): data = json.dumps(data, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if attachment: self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        path = urlsplit(self.path).path
        files = {"/": ("index.html","text/html; charset=utf-8"), "/app.js": ("app.js","text/javascript; charset=utf-8"), "/style.css": ("style.css","text/css; charset=utf-8")}
        if path in files:
            f,m = files[path]
            return self.reply(200,(ROOT/"static"/f).read_bytes(),m)
        if path == "/health":
            try:
                with connect() as c: c.execute("SELECT 1 FROM shots LIMIT 1").fetchall()
                return self.reply(200, {"status":"ok"})
            except sqlite3.Error: return self.reply(503, {"status":"database unavailable"})
        if path == "/api/ai/status": return self.reply(200, {"enabled": AI_CONFIG is not None})
        if path == "/api/shots": return self.reply(200,list_shots())
        if path == "/api/tares": return self.reply(200,read_tares())
        if path == "/api/export.csv": return self.reply(200,csv_export(list_shots()),"text/csv; charset=utf-8","crema-shots.csv")
        if path == "/api/backup":
            # SQLite online backup, consistent even during a write.
            with tempfile.TemporaryDirectory() as d:
                copy = Path(d)/"espresso.db"
                with connect() as src, sqlite3.connect(copy) as dst: src.backup(dst)
                return self.reply(200,copy.read_bytes(),"application/octet-stream","espresso.db")
        return self.reply(404,{"error":"Not found."})
    def same_origin_json(self):
        if self.headers.get_content_type() != "application/json":
            self.reply(415,{"error":"JSON required."}); return False
        origin = self.headers.get("Origin")
        if origin:
            try:
                parsed = urlsplit(origin)
                # A reverse proxy may terminate HTTPS. Compare the incoming
                # authority rather than trusting spoofable forwarding headers.
                allowed = (
                    parsed.scheme in ("http", "https")
                    and not parsed.path and not parsed.query and not parsed.fragment
                    and parse_authority(parsed.netloc) == parse_authority(self.headers.get("Host"))
                )
            except ValueError:
                allowed = False
            if not allowed:
                self.reply(403, {"error": "Cross-origin request blocked."})
                return False
        return True
    def body(self):
        n = int(self.headers.get("Content-Length","0"))
        if not 0 < n <= 16000: raise ValueError("Invalid request size.")
        return json.loads(self.rfile.read(n).decode())
    def do_POST(self):
        path = urlsplit(self.path).path
        if not self.same_origin_json(): return
        if path == "/api/ai/advice": return self.ai_advice()
        if path != "/api/shots": return self.reply(404,{"error":"Not found."})
        try: values = validate(self.body())
        except (ValueError, UnicodeError, TypeError) as e: return self.reply(400,{"error":str(e)})
        with connect() as c:
            rowid = c.execute(f"INSERT INTO shots (created,{','.join(FIELDS)}) VALUES ({','.join('?' for _ in range(len(FIELDS)+1))})", (datetime.now(timezone.utc).isoformat(),*values)).lastrowid
            row = dict(c.execute("SELECT * FROM shots WHERE id=?",(rowid,)).fetchone())
        return self.reply(201,row)
    def ai_advice(self):
        global AI_NEXT_ALLOWED
        if AI_CONFIG is None:
            return self.reply(503, {"error": "AI advice is disabled or not configured."})
        try:
            data = self.body()
            if (not isinstance(data, dict) or set(data) != {"shot_id", "rule_action"}
                    or type(data["shot_id"]) is not int or not 0 < data["shot_id"] < 2**63):
                raise ValueError("Expected a saved shot ID.")
            rule_action = validate_rule_action(data["rule_action"])
            context = ai_context(data["shot_id"])
        except (ValueError, UnicodeError, TypeError):
            return self.reply(400, {"error": "Expected a valid saved shot ID and rule suggestion."})
        if context is None:
            return self.reply(404, {"error": "Shot not found."})
        context["built_in_rule_suggestion"] = rule_action
        if not AI_SLOT.acquire(blocking=False):
            return self.reply(429, {"error": "AI advice is busy. Try again later."})
        if time.monotonic() < AI_NEXT_ALLOWED:
            AI_SLOT.release()
            return self.reply(429, {"error": "Wait a few seconds before asking again."})
        try:
            answer = ask_ai(AI_CONFIG, context)
        except (OSError, ValueError, KeyError, TypeError, IndexError, http.client.HTTPException):
            # Never disclose provider URL, key, response body or exception details.
            return self.reply(502, {"error": "AI advice is unavailable. Your regular advice still works."})
        finally:
            AI_NEXT_ALLOWED = time.monotonic() + AI_COOLDOWN
            AI_SLOT.release()
        return self.reply(200, {"advice": answer})

    def shot_id(self):
        p = urlsplit(self.path).path.split("/")
        if len(p)==4 and p[1:3]==["api","shots"] and p[3].isdigit() and len(p[3])<19: return int(p[3])
        return None
    def do_PUT(self):
        if not self.same_origin_json(): return
        if urlsplit(self.path).path == "/api/tares":
            try: weights = validate_tares(self.body())
            except (ValueError, UnicodeError, TypeError) as e: return self.reply(400, {"error": str(e)})
            with connect() as c:
                c.execute("UPDATE tare_settings SET dose_tare=?, yield_tare=? WHERE id=1", weights)
            return self.reply(200, dict(zip(TARE_FIELDS, weights)))
        i=self.shot_id()
        if i is None: return self.reply(404,{"error":"Not found."})
        try: values=validate(self.body())
        except (ValueError,UnicodeError,TypeError) as e: return self.reply(400,{"error":str(e)})
        with connect() as c:
            if not c.execute(f"UPDATE shots SET {','.join(f+'=?' for f in FIELDS)} WHERE id=?",(*values,i)).rowcount:
                return self.reply(404,{"error":"Shot not found."})
            row=dict(c.execute("SELECT * FROM shots WHERE id=?",(i,)).fetchone())
        return self.reply(200,row)
    def do_DELETE(self):
        if not self.same_origin_json(): return
        i=self.shot_id()
        if i is None: return self.reply(404,{"error":"Not found."})
        with connect() as c: n=c.execute("DELETE FROM shots WHERE id=?",(i,)).rowcount
        return self.reply(200 if n else 404,{"deleted":bool(n)})

if __name__ == "__main__":
    init()
    print(f"Puck Ledger listening on port {PORT}",flush=True)
    ThreadingHTTPServer((LISTEN_HOST, PORT), Handler).serve_forever()
