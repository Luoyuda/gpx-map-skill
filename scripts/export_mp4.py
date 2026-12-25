# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.50,<2"]
# ///
"""Explicitly export one city from a trusted GPX Map HTML using desktop Chrome."""

import argparse
import os
import shutil
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright


def export(args):
    source = args.html.resolve(strict=True)
    if source.suffix.lower() != ".html" or args.output.suffix.lower() != ".mp4":
        raise ValueError("Expected a generated .html input and an .mp4 output.")
    chrome = (
        os.environ.get("CHROME_PATH")
        or shutil.which("google-chrome")
        or shutil.which("chromium")
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True,
            **({"executable_path": chrome} if chrome else {"channel": "chrome"}),
        )
        try:
            page = browser.new_page(offline=True, accept_downloads=True)
            page.set_default_timeout(10000)
            page.goto(source.as_uri())
            if not page.locator("#exportMP4").count():
                raise ValueError("Rebuild the HTML with the latest GPX Map template.")
            selector = page.locator("#city")
            if selector.is_visible():
                choices = selector.locator("option").all_text_contents()
                if args.city not in choices:
                    raise ValueError("Choose --city from " + ", ".join(choices))
                selector.select_option(label=args.city)
            elif args.city and args.city != page.evaluate("cities[0].name"):
                raise ValueError("The requested city is not present in this file.")
            page.locator(f'[data-key="{args.theme}"]').click()
            page.locator("#exportMP4").click()
            if args.portrait:
                page.locator("#aspect").select_option("portrait")
            page.locator("#startExport").click()
            page.wait_for_function("!rendering", timeout=180000)
            if not page.locator("#saveVideo").is_visible():
                raise RuntimeError(page.locator("#videoStatus").inner_text())
            with page.expect_download() as result:
                page.locator("#saveVideo").click()
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
                video = Path(tmp) / "video.mp4"
                result.value.save_as(video)
                with video.open("rb") as f:
                    if f.read(8)[4:] != b"ftyp":
                        raise ValueError("Invalid MP4 file")
                os.replace(video, args.output)
        finally:
            browser.close()
    print(args.output.resolve())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("html", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--city", help="Required for maps containing multiple cities")
    parser.add_argument(
        "--theme", choices=["mint", "amber", "violet", "paper", "blue"], default="mint"
    )
    parser.add_argument("--portrait", action="store_true", help="Export at 1080 x 1920")
    os.umask(0o077)
    export(parser.parse_args())
