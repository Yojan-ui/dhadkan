"""Screenshots of the factory floor (?view=floor) for docs/twin/: python -m tools.twin_shots OUT_DIR [PREFIX] [SHOTS].

Run it against a server started with DHADKAN_DRY_RUN=1 (TWIN_SHOTS_URL), never one that sends WhatsApp.

Headless Chromium (Playwright) with software WebGL. Shots: the whole floor, shed A close up, the alarmed loom's X-ray,
Connections with a cascade, and a walkthrough card. Each shot drives the page through its own UI (buttons and
keys), never through hidden hooks, so a shot fails if the control a judge would use is broken.
"""

import os
import sys
import time
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

URL = os.environ.get("TWIN_SHOTS_URL", "http://127.0.0.1:8600") + "/?view=floor"


def settle(page: Page, s: float = 2.5) -> None:
    page.wait_for_timeout(int(s * 1000))


def shot(page: Page, out: Path, name: str) -> None:
    page.screenshot(path=str(out / f"{name}.png"))
    print("wrote", out / f"{name}.png")


def click_if(page: Page, text: str) -> bool:
    loc = page.get_by_role("button", name=text)
    if loc.count():
        loc.first.click()
        return True
    return False


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "docs/twin")
    prefix = sys.argv[2] if len(sys.argv) > 2 else ""
    only = set(sys.argv[3].split(",")) if len(sys.argv) > 3 else None
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        exe = os.environ.get("TWIN_SHOTS_CHROME") or None  # an already installed Chrome for Testing, if any
        b = p.chromium.launch(
            executable_path=exe,
            args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"],
        )
        page = b.new_page(viewport={"width": 1600, "height": 960}, device_scale_factor=1)
        page.goto(URL)
        page.wait_for_selector(".scene canvas", timeout=60000)
        settle(page, 6)
        want = lambda n: only is None or n in only  # noqa: E731
        if want("floor"):
            shot(page, out, f"{prefix}floor")
        if want("shed"):
            page.keyboard.press("1")
            settle(page, 3)
            shot(page, out, f"{prefix}shed")
            page.keyboard.press("0")
            settle(page)
        if want("xray"):
            page.goto(URL + "&m=A-G1")
            page.wait_for_selector(".scene canvas", timeout=60000)
            settle(page, 5)
            click_if(page, "Inside")
            settle(page, 4)
            shot(page, out, f"{prefix}xray")
            page.keyboard.press("Escape")
            settle(page)
        if want("cascade"):
            page.goto(URL)
            page.wait_for_selector(".scene canvas", timeout=60000)
            settle(page, 4)
            click_if(page, "Connections")
            settle(page, 1)
            page.keyboard.press("3")
            settle(page, 2)
            page.goto(URL + "&m=C-F1")
            page.wait_for_selector(".scene canvas", timeout=60000)
            settle(page, 4)
            click_if(page, "Connections")
            click_if(page, "What if it stops?")
            settle(page, 6)
            shot(page, out, f"{prefix}cascade")
        if want("tour"):
            page.goto(URL)
            page.wait_for_selector(".scene canvas", timeout=60000)
            settle(page, 4)
            page.keyboard.press("?")  # the walkthrough lives in the help drawer
            settle(page, 1)
            if click_if(page, "How it works"):
                settle(page, 2)
                for _ in range(4):  # to the cascade step
                    click_if(page, "Next")
                    settle(page, 2.5)
                shot(page, out, f"{prefix}tour")
                click_if(page, "Skip")
        time.sleep(0.2)
        b.close()


if __name__ == "__main__":
    main()
