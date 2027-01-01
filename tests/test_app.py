import importlib.util, json, os, pathlib, sqlite3, tempfile, threading, unittest, urllib.request, urllib.error
spec=importlib.util.spec_from_file_location("puck_ledger",pathlib.Path(__file__).resolve().parents[1]/"app.py")
app=importlib.util.module_from_spec(spec);spec.loader.exec_module(app)

class TestApp(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        app.DB=pathlib.Path(self.tmp.name)/"espresso.db";app.init()
        self.s=app.ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
        self.thread=threading.Thread(target=self.s.serve_forever,daemon=True);self.thread.start()
        self.base=f"http://127.0.0.1:{self.s.server_port}"
        self.shot=dict(person="Demo barista",beans="Test blend",grind=8,inner_grind=None,dose=16.5,yield_g=41.5,seconds=30,method="Auto double",taste="Balanced",body="Thin",rating=4,roast_date="",notes="test")
    def tearDown(self):
        self.s.shutdown();self.s.server_close();self.thread.join();self.tmp.cleanup()
    def req(self,path,method="GET",body=None,headers=None):
        h=headers or {}
        if body is not None: h={"Content-Type":"application/json",**h}
        req=urllib.request.Request(self.base+path,data=json.dumps(body).encode() if body is not None else None,headers=h,method=method)
        try:
            with urllib.request.urlopen(req,timeout=3) as resp: return resp.status,resp.read()
        except urllib.error.HTTPError as e: return e.code,e.read()
    def test_full_workflow(self):
        self.assertEqual(self.req("/health")[0],200)
        self.assertIn(b"Log a shot",self.req("/")[1])
        self.assertIn(b"<title>Puck Ledger ",self.req("/")[1])
        self.assertEqual(json.loads(self.req("/api/shots")[1]),[])
        code,data=self.req("/api/shots","POST",self.shot);self.assertEqual(code,201)
        shot=json.loads(data);i=shot["id"];self.assertEqual(shot["yield_g"],41.5)
        self.assertEqual(len(json.loads(self.req("/api/shots")[1])),1)
        self.assertIn(b"2.515",self.req("/api/export.csv")[1])
        backup=self.req("/api/backup")[1]
        file=pathlib.Path(self.tmp.name)/"backup.db";file.write_bytes(backup)
        with sqlite3.connect(file) as c:self.assertEqual(c.execute("SELECT dose FROM shots").fetchone()[0],16.5)
        self.shot["yield_g"]=34
        self.assertEqual(self.req(f"/api/shots/{i}","PUT",self.shot)[0],200)
        self.assertEqual(json.loads(self.req("/api/shots")[1])[0]["yield_g"],34)
        app.init()
        self.assertEqual(len(json.loads(self.req("/api/shots")[1])),1)
        self.assertEqual(self.req(f"/api/shots/{i}","DELETE",{})[0],200)
        self.assertEqual(json.loads(self.req("/api/shots")[1]),[])
    def test_equipment_weights_and_previous_database(self):
        # Create a pre-0.1.2 database (the old app never had tare_settings).
        self.assertEqual(self.req("/api/shots", "POST", self.shot)[0], 201)
        original = json.loads(self.req("/api/shots")[1])
        with app.connect() as conn:
            conn.execute("DROP TABLE tare_settings")
        app.init()
        self.assertEqual(json.loads(self.req("/api/tares")[1]), {"dose_tare": None, "yield_tare": None})
        self.assertEqual(json.loads(self.req("/api/shots")[1]), original)
        weights = {"dose_tare": 520.4, "yield_tare": 150.1}
        self.assertEqual(self.req("/api/tares", "PUT", weights)[0], 200)
        self.assertEqual(json.loads(self.req("/api/tares")[1]), weights)
        app.init()
        self.assertEqual(json.loads(self.req("/api/tares")[1]), weights)
        self.assertEqual(json.loads(self.req("/api/shots")[1]), original)
        self.assertNotIn(b"dose_tare", self.req("/api/export.csv")[1])
        restored = pathlib.Path(self.tmp.name) / "restored.db"
        restored.write_bytes(self.req("/api/backup")[1])
        with sqlite3.connect(restored) as conn:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(conn.execute("SELECT dose_tare, yield_tare FROM tare_settings").fetchone(), (520.4, 150.1))
            self.assertEqual(conn.execute("SELECT dose, yield_g FROM shots").fetchone(), (16.5, 41.5))
        self.assertEqual(self.req("/api/tares", "PUT", {"dose_tare": None, "yield_tare": 150.1})[0], 200)
        self.assertEqual(json.loads(self.req("/api/tares")[1]), {"dose_tare": None, "yield_tare": 150.1})

    def test_equipment_weights_validation_and_origin(self):
        initial = json.loads(self.req("/api/tares")[1])
        for invalid in ([], {}, {"dose_tare": 12}, {"dose_tare": 12, "yield_tare": 15, "extra": 1},
                        {"dose_tare": True, "yield_tare": None}, {"dose_tare": -1, "yield_tare": None},
                        {"dose_tare": "NaN", "yield_tare": None}, {"dose_tare": 5001, "yield_tare": None},
                        {"dose_tare": None, "yield_tare": "abc"}):
            self.assertEqual(self.req("/api/tares", "PUT", invalid)[0], 400)
        self.assertEqual(self.req("/api/tares", "PUT", initial, {"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.req("/api/tares", "GET", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(json.loads(self.req("/api/tares")[1]), initial)

    def test_bad_data(self):
        for field,value in [("dose",0),("yield_g",-2),("grind","NaN"),("taste","bad"),("rating",1.5),("beans",""),("roast_date","2026-13-02")]:
            self.assertEqual(self.req("/api/shots","POST",dict(self.shot,**{field:value}))[0],400)
        self.assertEqual(self.req("/api/shots","POST",self.shot,{"Origin":"https://evil.example"})[0],403)
        self.assertEqual(self.req("/api/shots","POST",self.shot,{"Content-Type":"text/plain"})[0],415)
        self.assertEqual(self.req("/api/shots/999","PUT",self.shot)[0],404)
        self.assertEqual(self.req("/not-a-file")[0],404)
    def test_invalid_and_cross_origin_requests(self):
        # Huge numeric input should be rejected rather than crash a request thread.
        self.assertEqual(self.req("/api/shots", "POST", dict(self.shot, dose=10**400))[0], 400)
        self.assertEqual(self.req("/api/shots", "POST", dict(self.shot, dose=True))[0], 400)
        self.assertEqual(self.req("/api/shots", "POST", [self.shot])[0], 400)
        self.assertEqual(self.req("/api/shots", "POST", self.shot, {"Origin": "https://["})[0], 403)
        self.assertEqual(self.req("/api/shots", "POST", self.shot, {"Origin": self.base})[0], 201)
        self.assertEqual(self.req("/api/shots/1", "DELETE", {}, {"Origin": "null"})[0], 403)

    def test_fixed_asset_and_backup_paths(self):
        self.assertEqual(self.req("/app.js")[0], 200)
        self.assertEqual(self.req("/style.css")[0], 200)
        self.assertEqual(self.req("/app.py")[0], 404)
        self.assertEqual(self.req("/data/espresso.db")[0], 404)
        self.assertEqual(self.req("/api/backup/../../app.py")[0], 404)
        status, backup = self.req("/api/backup?path=app.py")
        self.assertEqual(status, 200)
        self.assertTrue(backup.startswith(b"SQLite format 3"))
        # The query string cannot select a path; backup is always the journal DB.
    def test_host_allowlist(self):
        self.assertEqual(self.req("/health", headers={"Host": "localhost:8080"})[0], 200)
        for hostile in ("evil.example", "127.0.0.1.evil.example", "localhost@localhost",
                        "localhost:65536", "localhost/", "localhost:8080:9"):
            self.assertEqual(self.req("/api/shots", headers={"Host": hostile})[0], 403)
            self.assertEqual(self.req("/api/backup", headers={"Host": hostile})[0], 403)
            self.assertEqual(self.req("/api/shots", "POST", self.shot,
                                      {"Host": hostile, "Origin": "http://" + hostile})[0], 403)
        initial = app.ALLOWED_HOSTS
        try:
            app.ALLOWED_HOSTS = app.allowed_hosts("journal.example,198.51.100.2")
            self.assertEqual(self.req("/health")[0], 200)  # Docker health probe stays allowed
            self.assertEqual(self.req("/health", headers={"Host": "journal.example:8443"})[0], 200)
            self.assertEqual(self.req("/api/shots", "POST", self.shot,
                                      {"Host": "journal.example:8443", "Origin": "https://journal.example:8443"})[0], 201)
            self.assertEqual(self.req("/api/shots", "POST", self.shot,
                                      {"Host": "journal.example:8443", "Origin": "https://other.example:8443"})[0], 403)
            self.assertEqual(self.req("/health", headers={"Host": "198.51.100.2"})[0], 200)
        finally:
            app.ALLOWED_HOSTS = initial
        with self.assertRaises(ValueError):
            app.allowed_hosts("https://journal.example")
        with self.assertRaises(ValueError):
            app.allowed_hosts("journal.example:8080")

    def test_csv_formula(self):
        self.req("/api/shots","POST",dict(self.shot,notes="=1+1"))
        self.assertIn(b"'=1+1",self.req("/api/export.csv")[1])
if __name__=="__main__":unittest.main()
