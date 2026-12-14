"""Capture the demo with Playwright. Start daytrail demo --port 8941 first."""

from pathlib import Path

from playwright.sync_api import Page, sync_playwright

BASE = "http://localhost:8941"
SHOTS = Path(__file__).resolve().parents[1] / ".shots"


def capture(page: Page, width: int, height: int) -> None:
    def shoot(name: str, *, full: bool = False) -> None:
        page.evaluate("""async () => {
            for (const image of document.images) image.loading = "eager";
            await Promise.all(Array.from(document.images, i => i.decode().catch(() => {})));
        }""")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"Horizontal overflow on {name}"
        page.screenshot(path=SHOTS / f"{name}-{width}x{height}.png", full_page=full, animations="disabled")

    def visit(route: str, ready: str) -> None:
        page.goto(f"{BASE}/app/#/{route}")
        page.locator(ready).first.wait_for()
        page.evaluate("scrollTo(0, 0)")

    page.goto(BASE)
    shoot("01-landing")
    visit("today", ".auth-card input")
    shoot("02-login")
    page.locator('input[type="email"]').fill("demo@example.com")
    page.locator('input[type="password"]').fill("demo-password-1")
    page.get_by_role("button", name="Sign in").click()
    page.locator(".story-card").wait_for()
    page.locator("#scan-btn").click()
    page.locator("#scan-strip .scan-bar-track").first.wait_for()
    shoot("03-today-scanning")
    page.locator("#scan-strip").wait_for(state="hidden")
    page.locator("#toasts > *").first.wait_for(state="hidden")
    shoot("04-today")
    shoot("04b-today-full", full=True)
    if width > 780:
        visit("library?kind=video", ".tilecard.has-strip")
        page.locator(".tilecard.has-strip").first.hover()
        shoot("05-video-hover-strip")
        page.keyboard.press("Control+k")
        page.get_by_label("Command palette").fill("Lanternly")
        page.locator(".palette-it").filter(has_text="Lanternly").first.wait_for()
        shoot("06-palette")
        page.keyboard.press("Escape")
    else:
        page.get_by_label("Go to section").select_option("calendar")
    visit("calendar", ".heat svg")
    shoot("07-calendar")
    visit("projects", ".table tbody tr")
    shoot("08-projects")
    page.locator(".table tbody tr").filter(has_text="Lanternly").click()
    page.get_by_role("heading", name="Lanternly", exact=True).wait_for()
    shoot("09-project-detail")
    visit("library", ".tilecard")
    shoot("10-library")
    page.locator(".tilecard:has(img)").first.click()
    page.locator(".drawer").wait_for()
    shoot("11-library-drawer")
    for name, route, ready in [
        ("12-agents", "agents", ".list-rows"),
        ("13-computers", "computers", ".dev-name"),
        ("14-settings-account", "settings/account", 'input[type="password"]'),
        ("15-settings-access", "settings/access", ".cmd"),
        ("16-settings-ai", "settings/ai", "form .switch"),
        ("17-settings-activity", "settings/activity", ".act-row"),
    ]:
        visit(route, ready)
        shoot(name, full=name[:2] in {"13", "14", "15", "16", "17"})


if __name__ == "__main__":
    SHOTS.mkdir(exist_ok=True)
    with sync_playwright() as playwright:
        with playwright.chromium.launch() as browser:
            for width, height, scale in [(1440, 900, 1), (390, 844, 2)]:
                with browser.new_context(viewport={"width": width, "height": height},
                                         device_scale_factor=scale, has_touch=scale == 2,
                                         is_mobile=scale == 2, reduced_motion="reduce") as context:
                    page = context.new_page()
                    page.set_default_timeout(10000)
                    capture(page, width, height)
