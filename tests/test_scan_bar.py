"""Exercise the real top bar with a browser clock and TestClient, without opening a port."""

import shutil

import pytest


def test_scan_bar_offline_completion_and_timeout(client, device):
    pw = pytest.importorskip("playwright.sync_api")
    online, token = device
    headers = {"Authorization": "Bearer " + token}
    client.get("/api/v1/device/config", headers=headers).raise_for_status()
    client.post("/api/v1/devices", json={"name": "Studio Mac"}).raise_for_status()
    client.post("/api/v1/scans/request", json={}).raise_for_status()

    with pw.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except pw.Error as error:
            if "Executable doesn't exist" not in str(error):
                raise
            system_browser = shutil.which("chromium") or shutil.which("brave-browser")
            if not system_browser:
                pytest.skip("Install Playwright Chromium to run the scan bar test")
            browser = playwright.chromium.launch(executable_path=system_browser)
        with browser:
            page = browser.new_page(viewport={"width": 390, "height": 844})

            def serve(route):
                path = route.request.url.split("http://my-server:8941", 1)[1]
                if path == "/":
                    route.fulfill(content_type="text/html", body="""
                        <link rel="stylesheet" href="/app/style.css"><div id="toasts"></div>
                        <script type="module">
                          import {buildShell, refreshScan} from "/app/js/components.js";
                          await refreshScan();
                          const {top, strip} = buildShell();
                          document.body.append(top, strip);
                          window.refreshScan = refreshScan;
                        </script>""")
                else:
                    response = client.get(path)
                    route.fulfill(status=response.status_code, content_type=response.headers["content-type"],
                                  body=response.content)

            page.route("**/*", serve)
            page.clock.install()
            page.goto("http://my-server:8941")
            strip = page.locator("#scan-strip")
            pw.expect(strip).to_contain_text(online["name"])
            pw.expect(strip).not_to_contain_text("Studio Mac")
            page.evaluate("refreshScan()")
            pw.expect(page.get_by_text("Studio Mac — offline, will scan when it's back")).to_have_count(1)
            page.reload()
            pw.expect(strip).to_contain_text(online["name"])
            pw.expect(page.get_by_text("Studio Mac — offline, will scan when it's back")).to_have_count(0)
            sid = client.post("/api/v1/device/scans", headers=headers, json={"trigger": "button"}).json()["scan_id"]
            page.evaluate("refreshScan()")
            pw.expect(strip).to_contain_text("Live scan")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            client.post(f"/api/v1/device/scans/{sid}/finish", headers=headers, json={}).raise_for_status()
            page.evaluate("refreshScan()")
            pw.expect(strip).to_be_hidden()

            client.post("/api/v1/scans/request", json={"device_ids": [online["id"]]}).raise_for_status()
            page.evaluate("refreshScan()")
            pw.expect(strip).to_be_visible()
            page.clock.fast_forward(120_000)
            pw.expect(strip).to_be_hidden()
            pw.expect(page.locator("#toasts")).to_contain_text("scan timed out")
            pw.expect(page.locator("#scan-btn")).to_be_enabled()
