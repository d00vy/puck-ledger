"""Load only fictional demo rows into a fresh, local Puck Ledger journal."""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8088")
    args = parser.parse_args()
    base = args.url.rstrip("/")
    target = urlsplit(base)
    if (
        target.scheme != "http"
        or target.hostname not in ("127.0.0.1", "localhost", "::1")
        or target.username or target.password or target.path
        or target.query or target.fragment
    ):
        parser.error("Use a local HTTP journal, such as http://127.0.0.1:8088.")

    # No redirects to another service; do not use proxy configuration.
    from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

    class NoRedirects(HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    opener = build_opener(ProxyHandler({}), NoRedirects())
    endpoint = base + "/api/shots"
    with opener.open(endpoint, timeout=3) as response:
        previous = json.load(response)
    if previous != []:
        parser.error("The demo loader only runs against an empty journal.")

    fixture = Path(__file__).with_name("shots.json")
    for shot in json.loads(fixture.read_text()):
        req = Request(endpoint, json.dumps(shot).encode(), {"Content-Type": "application/json"})
        with opener.open(req, timeout=3) as response:
            assert response.status == 201
    print("Fictional demo shots loaded.")


if __name__ == "__main__":
    main()
