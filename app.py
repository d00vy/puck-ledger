"""Puck Ledger: a dependency-free, local-first espresso journal."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from datetime import datetime, timezone
import csv, io, json, math, os, re, sqlite3, tempfile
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
        if path != "/api/shots": return self.reply(404,{"error":"Not found."})
        try: values = validate(self.body())
        except (ValueError, UnicodeError, TypeError) as e: return self.reply(400,{"error":str(e)})
        with connect() as c:
            rowid = c.execute(f"INSERT INTO shots (created,{','.join(FIELDS)}) VALUES ({','.join('?' for _ in range(len(FIELDS)+1))})", (datetime.now(timezone.utc).isoformat(),*values)).lastrowid
            row = dict(c.execute("SELECT * FROM shots WHERE id=?",(rowid,)).fetchone())
        return self.reply(201,row)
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
