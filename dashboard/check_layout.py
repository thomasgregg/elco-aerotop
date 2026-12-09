"""Run the responsive dashboard fixture in the system Chrome browser."""

import json
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright


def main():
    root = Path(__file__).resolve().parents[1]
    handler = partial(SimpleHTTPRequestHandler, directory=root)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as playwright:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            browser = playwright.chromium.launch(channel="chrome")
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/dashboard/resizing.test.html")
            page.wait_for_function(
                """() => document.querySelector('#result').textContent.trimStart().startsWith('{')""",
                timeout=120000,
            )
            report = json.loads(page.locator("#result").inner_text())
            print(report)
            assert report["cases"] > 0 and not report["errors"]
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
