"""Run release smoke checks only on a disposable standard GitHub-hosted Linux runner."""
from pathlib import Path
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, ProxyHandler, build_opener

from playwright.sync_api import sync_playwright, expect


ROOT = Path(__file__).resolve().parents[1]
OPENER = build_opener(ProxyHandler({}))
PORT = "18088"
RESTORE_PORT = "18089"


def verify_runner():
    # The test destroys only its own unique projects and their test volumes.
    # Do not even start outside a disposable GitHub-hosted runner.
    expected = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted", "RUNNER_OS": "Linux"}
    if any(os.environ.get(k) != v for k, v in expected.items()):
        raise RuntimeError("This test is restricted to a GitHub-hosted Linux runner.")
    run, attempt = (os.environ.get(k, "") for k in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"))
    if not (re.fullmatch(r"[0-9]+", run) and re.fullmatch(r"[0-9]+", attempt)):
        raise RuntimeError("Expected numeric GitHub run ID and attempt.")
    context = subprocess.check_output(["docker", "context", "show"], text=True, timeout=10).strip()
    if context != "default" or os.environ.get("DOCKER_HOST"):
        raise RuntimeError("Unexpected Docker context; refusing to start.")
    return f"puck-ledger-ci-{run}-{attempt}"


def compose(project, port, *args, check=True, data=None, capture=False, timeout=120):
    env = dict(os.environ, BIND_IP="127.0.0.1", CREMA_PORT=port, CREMA_ALLOWED_HOSTS="")
    result = subprocess.run(
        ["docker", "compose", "-f", str(ROOT / "compose.yaml"), "-p", project, *args],
        cwd=ROOT, env=env, check=check, input=data,
        stdout=subprocess.PIPE if capture else None, timeout=timeout,
    )
    return result.stdout.decode().strip() if capture else None


def fetch(base, route, *, method="GET", payload=None, headers=None, expected=200):
    h = dict(headers or {})
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        h["Content-Type"] = "application/json"
    req = Request(base + route, data=data, headers=h, method=method)
    try:
        with OPENER.open(req, timeout=8) as r:
            status, body, reply_headers = r.status, r.read(), r.headers
    except HTTPError as err:
        status, body, reply_headers = err.code, err.read(), err.headers
    assert status == expected, (method, route, status, expected)
    return body, reply_headers


def get_rows(base):
    return json.loads(fetch(base, "/api/shots")[0])


def verify_container(project, port):
    container = compose(project, port, "ps", "-q", "crema", capture=True)
    assert container and "\n" not in container
    metadata = json.loads(subprocess.check_output(
        ["docker", "inspect", container], timeout=15
    ))[0]
    assert metadata["State"]["Health"]["Status"] == "healthy"
    assert metadata["Config"]["User"] == "10001:10001"
    host = metadata["HostConfig"]
    assert host["ReadonlyRootfs"] is True
    assert "ALL" in host["CapDrop"]
    assert any(s.startswith("no-new-privileges") for s in host["SecurityOpt"])
    assert host["PortBindings"]["8080/tcp"] == [{"HostIp": "127.0.0.1", "HostPort": port}]
    assert any(m["Type"] == "volume" and m["RW"] and m["Destination"] == "/data" for m in metadata["Mounts"])
    assert subprocess.check_output(["docker", "exec", container, "id", "-u"], text=True, timeout=10).strip() == "10001"
    print("PASS: running container healthy, non-root, read-only, reduced capabilities, loopback port, writable data volume")


def browser_smoke(base):
    """Only the explicitly loaded synthetic example records are captured in screenshots."""
    output = ROOT / ".ci-artifacts"
    output.mkdir(exist_ok=True)
    with sync_playwright() as play:
        browser = play.chromium.launch(headless=True, executable_path=os.environ.get("CHROMIUM_PATH") or None)
        context = browser.new_context(viewport={"width": 1440, "height": 1000})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(base, wait_until="domcontentloaded")
        expect(page.locator("#count")).to_have_text("3")
        expect(page).to_have_title("Puck Ledger • Espresso journal")
        expect(page.locator(".brand h1")).to_have_text("Puck Ledger.")
        expect(page.locator("#advice")).to_contain_text("Grind 7")
        expect(page.locator("#ai-status")).to_contain_text("not configured")
        expect(page.locator("#ask-ai")).to_be_disabled()
        expect(page.locator("input[name=person]")).to_have_value("")
        expect(page.locator("#history article")).to_have_count(3)
        page.screenshot(path=output / "puck-ledger-desktop.png", full_page=True)

        mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        mobile.on("pageerror", lambda error: errors.append(str(error)))
        mobile.goto(base, wait_until="domcontentloaded")
        expect(mobile.locator("#count")).to_have_text("3")
        assert mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        mobile.screenshot(path=output / "puck-ledger-mobile.png", full_page=True)
        mobile.locator("#tare-helper summary").click()
        expect(mobile.locator("#dose-tare")).to_be_enabled()
        mobile.locator("#dose-tare").fill("520.4")
        mobile.locator("#yield-tare").fill("150.1")
        mobile.locator("#save-tares").click()
        expect(mobile.locator("#tare-settings-status")).to_contain_text("saved")
        mobile.reload()
        mobile.locator("#tare-helper summary").click()
        expect(mobile.locator("#dose-tare")).to_have_value("520.4")
        expect(mobile.locator("#yield-tare")).to_have_value("150.1")
        mobile.locator("#dose-gross").fill("539.2")
        mobile.locator("#yield-gross").fill("188.5")
        mobile.locator("#use-dose").click()
        mobile.locator("#use-yield").click()
        expect(mobile.locator("[name=dose]")).to_have_value("18.8")
        expect(mobile.locator("[name=yield_g]")).to_have_value("38.4")
        expect(mobile.locator("#ratio")).to_have_text("1:2.04")
        mobile.locator("#yield-gross").fill("140")
        mobile.locator("#use-yield").click()
        expect(mobile.locator("#tare-calc-status")).to_contain_text("outside")
        expect(mobile.locator("[name=yield_g]")).to_have_value("38.4")
        mobile.locator("#yield-gross").fill("188.5")
        mobile.locator("#use-yield").click()
        mobile.screenshot(path=output / "puck-ledger-mobile-tare.png", full_page=True)
        mobile.locator("[name=person]").fill("Test barista")
        mobile.locator("[name=beans]").fill("Synthetic tare check")
        mobile.locator("#save").click()
        expect(mobile.locator("#count")).to_have_text("4")
        expect(mobile.locator("#history article").first).to_contain_text("18.8g → 38.4g")
        mobile.once("dialog", lambda dialog: dialog.accept())
        mobile.locator("#history article").first.get_by_role("button", name="Delete", exact=True).click()
        expect(mobile.locator("#count")).to_have_text("3")
        mobile.close()
        for width in (360, 430):
            narrow = browser.new_page(viewport={"width": width, "height": 844}, is_mobile=True, has_touch=True)
            narrow.on("pageerror", lambda error: errors.append(str(error)))
            narrow.goto(base, wait_until="domcontentloaded")
            expect(narrow.locator("#count")).to_have_text("3")
            assert narrow.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert narrow.locator(".columns").evaluate("(e)=>getComputedStyle(e).gridTemplateColumns.split(' ').length") == 1
            narrow.locator("#tare-helper summary").click()
            expect(narrow.locator("#dose-tare")).to_be_enabled()
            assert narrow.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert narrow.locator("#save-tares").evaluate("(e)=>e.getBoundingClientRect().height") >= 44
            narrow.close()

        # Exercise the enabled UI with fake responses; native tests exercise the
        # real app-to-local-provider HTTP boundary and minimized request context.
        ai_page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        ai_page.on("pageerror", lambda error: errors.append(str(error)))
        ai_requests = []
        ai_probe = '<img src=x onerror="window.__ai_pwned=1">'
        ai_page.route("**/api/ai/status", lambda route: route.fulfill(json={"enabled": True, "provider": "local", "providers": [{"id":"local","label":"Local","unlock_required":False},{"id":"openai","label":"OpenAI (paid)","unlock_required":True}]} ))
        def fake_advice(route):
            ai_requests.append(route.request.post_data_json)
            route.fulfill(json={"advice": ai_probe})
        ai_page.route("**/api/ai/advice", fake_advice)
        ai_page.goto(base, wait_until="domcontentloaded")
        expect(ai_page.locator("#count")).to_have_text("3")
        expect(ai_page.locator("#ask-ai")).to_be_enabled()
        assert not ai_requests
        expect(ai_page.locator("#advice")).to_contain_text("Grind 7")
        ai_page.locator("#ask-ai").click()
        expect(ai_page.locator("#ai-result")).to_have_text(ai_probe)
        expect(ai_page.locator("#ai-result img")).to_have_count(0)
        assert ai_page.evaluate("window.__ai_pwned === undefined")
        assert ai_requests == [{"shot_id": get_rows(base)[0]["id"], "rule_action": "Grind 7 (one step finer).", "provider":"local", "include_comments":False}]
        assert ai_page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        assert ai_page.locator("#ask-ai").evaluate("(e)=>e.getBoundingClientRect().height") >= 44
        ai_page.locator("#refresh").click()
        expect(ai_page.locator("#ai-result")).to_be_hidden()
        assert len(ai_requests) == 1
        ai_page.locator("#ai-settings summary").click()
        ai_page.locator("#ai-provider").select_option("openai")
        expect(ai_page.locator("#ai-cloud-warning")).to_be_visible()
        ai_page.locator("#ai-unlock").fill("synthetic-code")
        ai_page.locator("#ai-comments").check()
        ai_page.locator("#ask-ai").click()
        expect(ai_page.locator("#ai-result")).to_have_text(ai_probe)
        assert ai_requests[-1]["provider"] == "openai"
        assert ai_requests[-1]["include_comments"] is True
        assert ai_requests[-1]["unlock_code"] == "synthetic-code"
        expect(ai_page.locator("#ai-comments")).not_to_be_checked()
        ai_page.close()

        # Filter, repeat a recipe, submit data, edit it and delete the test record.
        page.locator("#filter-beans").fill("unmatched")
        expect(page.locator("#history article")).to_have_count(0)
        page.locator("#filter-beans").fill("")
        page.locator("#repeat").click()
        expect(page.locator("[name=beans]")).to_have_value("Example medium roast")
        expect(page.locator("[name=yield_g]")).to_have_value("")
        page.locator("[name=person]").fill("Test barista")
        page.locator("[name=beans]").fill("Synthetic browser check")
        page.locator("[name=yield_g]").fill("36")
        # This is a synthetic XSS-shaped string, not an actual secret or payload.
        probe = '<img src=x onerror="window.__pwned=1">'
        page.locator("[name=notes]").fill(probe)
        page.locator("#save").click()
        expect(page.locator("#count")).to_have_text("4")
        expect(page.locator("#history")).to_contain_text(probe)
        expect(page.locator("#history img")).to_have_count(0)
        assert page.evaluate("window.__pwned === undefined")

        first = page.locator("#history article").first
        first.get_by_role("button", name="Edit", exact=True).click()
        page.locator("[name=yield_g]").fill("35")
        page.locator("#save").click()
        expect(page.locator("#history article").first).to_contain_text("35g")
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("#history article").first.get_by_role("button", name="Delete", exact=True).click()
        expect(page.locator("#count")).to_have_text("3")
        assert not errors, errors
        browser.close()
    print("PASS: desktop/mobile rendering, reusable tare weights, net calculation, advice, filters, repeat, save, text-safe history, edit and delete")


def main():
    project = verify_runner()
    restored = project + "-restore"
    base = f"http://127.0.0.1:{PORT}"
    restore_base = f"http://127.0.0.1:{RESTORE_PORT}"

    try:
        compose(project, PORT, "config", "--quiet")
        compose(project, PORT, "build", "--pull", timeout=180)
        compose(project, PORT, "up", "-d", "--wait", "--wait-timeout", "90")
        verify_container(project, PORT)
        assert json.loads(fetch(base, "/health")[0]) == {"status": "ok"}
        assert get_rows(base) == []
        fetch(base, "/")
        fetch(base, "/app.js")
        fetch(base, "/style.css")
        fetch(base, "/api/backup", headers={"Host": "not-allowed.example"}, expected=403)
        subprocess.run([sys.executable, str(ROOT / "examples/load_demo.py"), "--url", base], check=True, timeout=20)
        repeated = subprocess.run([sys.executable, str(ROOT / "examples/load_demo.py"), "--url", base], capture_output=True, timeout=20)
        assert repeated.returncode and b"empty journal" in repeated.stderr
        original = get_rows(base)
        assert len(original) == 3

        browser_smoke(base)
        assert get_rows(base) == original
        assert json.loads(fetch(base, "/api/tares")[0]) == {"dose_tare": 520.4, "yield_tare": 150.1}
        csv, headers = fetch(base, "/api/export.csv")
        assert "attachment" in headers.get("Content-Disposition", "") and b"Demo barista" in csv
        backup, headers = fetch(base, "/api/backup")
        assert "espresso.db" in headers.get("Content-Disposition", "")
        assert backup.startswith(b"SQLite format 3")
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "espresso.db"
            file.write_bytes(backup)
            with sqlite3.connect(file) as conn:
                assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
                assert conn.execute("SELECT count(*) FROM shots").fetchone() == (3,)
        print("PASS: CSV export and SQLite online backup integrity")

        compose(project, PORT, "up", "-d", "--force-recreate", "--wait", "--wait-timeout", "90")
        verify_container(project, PORT)
        assert get_rows(base) == original
        assert json.loads(fetch(base, "/api/tares")[0]) == {"dose_tare": 520.4, "yield_tare": 150.1}
        print("PASS: identical rows after Docker container recreation")

        # Use a distinctly named new project and volume, no bind mounts or published
        # port during restore. Feed only the synthetic DB bytes into the new volume.
        compose(restored, RESTORE_PORT, "run", "--rm", "-T", "--no-deps",
                "--entrypoint", "python", "crema", "-c",
                "import sys; from pathlib import Path; Path('/data/espresso.db').write_bytes(sys.stdin.buffer.read())",
                data=backup)
        compose(restored, RESTORE_PORT, "up", "-d", "--wait", "--wait-timeout", "90")
        verify_container(restored, RESTORE_PORT)
        assert get_rows(restore_base) == original
        assert json.loads(fetch(restore_base, "/api/tares")[0]) == {"dose_tare": 520.4, "yield_tare": 150.1}
        print("PASS: independent Docker volume restored with identical synthetic rows")
    except BaseException:
        # Logs contain only this run's disposable synthetic traffic.
        for p, port in [(project, PORT), (restored, RESTORE_PORT)]:
            try:
                compose(p, port, "logs", "--no-color", check=False, timeout=20)
            except Exception as error:
                print(f"Log retrieval failed: {error}", file=sys.stderr)
        raise
    finally:
        # Always clean only these unique CI-owned projects. No blanket pruning.
        failed = []
        for p, port in [(restored, RESTORE_PORT), (project, PORT)]:
            try:
                compose(p, port, "down", "--volumes", "--remove-orphans", "--timeout", "10", timeout=60)
            except Exception as error:
                failed.append(str(error))
        if failed:
            raise RuntimeError("Isolated test cleanup failed: " + "; ".join(failed))


if __name__ == "__main__":
    main()
