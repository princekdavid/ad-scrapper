#!/usr/bin/env python3
"""LinkedIn Ad Library scraper.

Usage:
    .venv/bin/python scraper.py "<linkedin ad-library link>" [--max 50] [--headful] [--out output]

The link can be a search URL (linkedin.com/ad-library/search?...) or a single ad
detail URL (linkedin.com/ad-library/detail/<id>).

Output:
    output/
      ads.json, ads.csv            -> summary of all ads
      <ad_id>/ad.json              -> structured data
      <ad_id>/text.txt             -> full visible text of the page
      <ad_id>/page.html            -> raw HTML
      <ad_id>/screenshot.png       -> screenshot of the ad
      <ad_id>/media/               -> images + videos (all variants)
"""
import argparse
import csv
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import requests
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")
DETAIL_RE = re.compile(r"/ad-library/detail/(\d+)")
SKIP_IMG = ("company-logo", "profile-displayphoto", "static.licdn.com", "/aero-v1/sc/h/")


def log(*a):
    print(*a, flush=True)


# ---------------------------------------------------------------- listing
def collect_links(page, url, max_ads):
    """Scroll the search page and collect every ad detail link."""
    page.goto(url, wait_until="networkidle")
    page.wait_for_timeout(3000)
    m = re.search(r"([\d,]+) ads? match", page.inner_text("body"))
    if m:
        log(f"Total ads according to LinkedIn: {m.group(1)}")

    links, stale = {}, 0
    while True:
        for href in page.eval_on_selector_all(
                "a[href*='/ad-library/detail/']", "els => els.map(e => e.href)"):
            mm = DETAIL_RE.search(href)
            if mm:
                links.setdefault(mm.group(1), f"https://www.linkedin.com/ad-library/detail/{mm.group(1)}")
        log(f"  links found: {len(links)}")
        if max_ads and len(links) >= max_ads:
            break
        before = len(links)
        # Click a "Show more" button if present, otherwise just scroll
        btn = page.locator("button:has-text('Show more'), button:has-text('See more')").first
        try:
            if btn.is_visible(timeout=500):
                btn.click()
        except Exception:
            pass
        page.mouse.wheel(0, 6000)
        page.wait_for_timeout(2000)
        page.keyboard.press("End")
        page.wait_for_timeout(1500)
        now = len({DETAIL_RE.search(h).group(1) for h in page.eval_on_selector_all(
            "a[href*='/ad-library/detail/']", "els => els.map(e => e.href)") if DETAIL_RE.search(h)})
        stale = stale + 1 if now == before else 0
        if stale >= 3:
            break
    ids = list(links)
    return [links[i] for i in (ids[:max_ads] if max_ads else ids)]


# ---------------------------------------------------------------- detail
JS_MEDIA = """() => {
  const out = {images: [], videos: [], posters: []};
  document.querySelectorAll('img').forEach(i => { if (i.src) out.images.push(i.src); });
  document.querySelectorAll('video').forEach(v => {
    const ds = v.getAttribute('data-sources');
    let srcs = [];
    if (ds) { try { srcs = JSON.parse(ds); } catch (e) {} }
    if (v.src) srcs.push({src: v.src, type: 'video/mp4', bitrate: 0});
    if (srcs.length) out.videos.push(srcs);
    if (v.poster) out.posters.push(v.poster);
  });
  document.querySelectorAll('source').forEach(s => { if (s.src) out.videos.push([{src: s.src, bitrate: 0}]); });
  // background-image based creatives
  document.querySelectorAll('[style*="background-image"]').forEach(e => {
    const m = e.style.backgroundImage.match(/url\\(["']?(.*?)["']?\\)/);
    if (m) out.images.push(m[1]);
  });
  return out;
}"""


def variant_counter(page):
    m = re.search(r"\b(\d+)\s*/\s*(\d+)\b", page.inner_text("body")[:600])
    return (int(m.group(1)), int(m.group(2))) if m else (1, 1)


def click_next(page):
    for sel in ("button[aria-label*='Next' i]", "button[aria-label*='next' i]",
                "button:has-text('Next')", "[class*='next' i] button", "button[class*='next' i]"):
        try:
            el = page.locator(sel).first
            if el.is_visible(timeout=300):
                el.click()
                page.wait_for_timeout(800)
                return True
        except Exception:
            continue
    return False


def best_video(sources):
    mp4 = [s for s in sources if s.get("src") and "mpegurl" not in s.get("type", "") and ".m3u8" not in s["src"]]
    pool = mp4 or [s for s in sources if s.get("src")]
    return max(pool, key=lambda s: s.get("bitrate") or 0)["src"] if pool else None


def scrape_detail(page, url):
    page.goto(url, wait_until="load")
    page.wait_for_timeout(3000)
    ad_id = DETAIL_RE.search(url).group(1)

    cur, total = variant_counter(page)
    images, videos, posters, variant_texts = [], [], [], []
    for _ in range(max(total, 1)):
        media = page.evaluate(JS_MEDIA)
        images += media["images"]
        posters += media["posters"]
        for v in media["videos"]:
            b = best_video(v)
            if b:
                videos.append(b)
        variant_texts.append(page.inner_text("body"))
        if total <= 1 or not click_next(page):
            break

    uniq = lambda xs: list(dict.fromkeys(xs))
    images = [u for u in uniq(images + posters) if not any(s in u for s in SKIP_IMG)]
    videos = uniq(videos)
    body = page.inner_text("body")

    def grab(pattern):
        m = re.search(pattern, body)
        return m.group(1).strip() if m else None

    # Ad copy: the text block that follows "Promoted"
    copy_m = re.search(r"Promoted\s*\n+(.*?)(?:\n(?:Play Video|Learn more|Sign up|Download|Apply|Register|"
                       r"Visit|Get quote|Subscribe|Join|Watch|Install)\b|\nPlease note that this ad)", body, re.S)
    data = {
        "ad_id": ad_id,
        "url": url,
        "advertiser": grab(r"Advertiser\s+(.+)"),
        "paid_by": grab(r"Paid for by\s+(.+)"),
        "ad_format": grab(r"About the ad\s*\n+\s*(.+)"),
        "ad_copy": copy_m.group(1).strip() if copy_m else None,
        "variants": total,
        "image_urls": images,
        "video_urls": videos,
        "all_variant_texts": uniq(variant_texts) if total > 1 else None,
        "full_text": body,
        "scraped_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    # Extra "About the ad" fields (impressions, dates, targeting, etc.), whatever the page shows
    about = body.split("About the ad", 1)[-1].split("About\nCookie")[0]
    data["about_the_ad_raw"] = about.strip()
    html = page.content()
    return data, html


# ---------------------------------------------------------------- saving
def download(url, dest, session):
    try:
        r = session.get(url, timeout=60, stream=True)
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)
        return True
    except Exception as e:
        log(f"    download failed {url[:80]}: {e}")
        return False


def ext_for(url, default):
    path = urlparse(url).path
    m = re.search(r"\.(jpe?g|png|gif|webp|mp4|mov|webm)$", path, re.I)
    return m.group(1).lower() if m else default


def save_ad(out_dir, data, html, page, session):
    d = out_dir / data["ad_id"]
    (d / "media").mkdir(parents=True, exist_ok=True)
    (d / "page.html").write_text(html, encoding="utf-8")
    (d / "text.txt").write_text(data["full_text"], encoding="utf-8")
    try:
        page.screenshot(path=str(d / "screenshot.png"), full_page=True)
    except Exception:
        pass
    saved = {"images": [], "videos": []}
    for i, u in enumerate(data["image_urls"], 1):
        p = d / "media" / f"image_{i}.{ext_for(u, 'jpg')}"
        if download(u, p, session):
            saved["images"].append(p.name)
    for i, u in enumerate(data["video_urls"], 1):
        p = d / "media" / f"video_{i}.{ext_for(u, 'mp4')}"
        if download(u, p, session):
            saved["videos"].append(p.name)
    data["saved_media"] = saved
    (d / "ad.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def write_summary(out_dir):
    ads = []
    for f in sorted(out_dir.glob("*/ad.json")):
        ads.append(json.loads(f.read_text(encoding="utf-8")))
    (out_dir / "ads.json").write_text(json.dumps(ads, indent=2, ensure_ascii=False), encoding="utf-8")
    cols = ["ad_id", "url", "advertiser", "paid_by", "ad_format", "ad_copy", "variants",
            "image_files", "video_files", "scraped_at"]
    with open(out_dir / "ads.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for a in ads:
            sm = a.get("saved_media", {})
            w.writerow([a["ad_id"], a["url"], a.get("advertiser"), a.get("paid_by"), a.get("ad_format"),
                        a.get("ad_copy"), a.get("variants"),
                        "; ".join(f"{a['ad_id']}/media/{x}" for x in sm.get("images", [])),
                        "; ".join(f"{a['ad_id']}/media/{x}" for x in sm.get("videos", [])),
                        a.get("scraped_at")])
    return len(ads)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--max", type=int, default=0, help="max ads to scrape (0 = all)")
    ap.add_argument("--out", default="output")
    ap.add_argument("--headful", action="store_true", help="show the browser window")
    ap.add_argument("--delay", type=float, default=1.0, help="wait between ads (seconds)")
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = UA

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not args.headful)
        ctx = browser.new_context(user_agent=UA, viewport={"width": 1400, "height": 1600})
        page = ctx.new_page()

        if DETAIL_RE.search(args.url) and "/detail/" in args.url:
            urls = [args.url]
        else:
            log("Collecting ad links...")
            urls = collect_links(page, args.url, args.max)
        log(f"Ads to scrape: {len(urls)}")

        for n, u in enumerate(urls, 1):
            ad_id = DETAIL_RE.search(u).group(1)
            if (out_dir / ad_id / "ad.json").exists():
                log(f"[{n}/{len(urls)}] {ad_id} already saved, skipping")
                continue
            log(f"[{n}/{len(urls)}] {ad_id}")
            for attempt in (1, 2, 3):
                try:
                    data, html = scrape_detail(page, u)
                    save_ad(out_dir, data, html, page, session)
                    log(f"    {data['advertiser']} | {data['ad_format']} | "
                        f"{len(data['image_urls'])} img, {len(data['video_urls'])} video")
                    break
                except (PWTimeout, Exception) as e:
                    log(f"    attempt {attempt} failed: {e}")
                    time.sleep(3)
            time.sleep(args.delay)
        browser.close()

    log(f"Done. {write_summary(out_dir)} ads -> {out_dir.resolve()}")


if __name__ == "__main__":
    sys.exit(main())
