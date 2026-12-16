# LinkedIn Ad Library Scraper

Downloads every ad from a [LinkedIn Ad Library](https://www.linkedin.com/ad-library) search link and saves
the text, images, videos, screenshot and raw HTML of each ad into an `output/` folder.

> **Note:** LinkedIn's terms of use restrict automated scraping. Use this only on the public Ad Library,
> keep the request rate low (see `--delay`), and use the data responsibly.

## Setup (one time)

Requires Python 3.9+.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install playwright requests
playwright install chromium
```

## Usage

```bash
source .venv/bin/activate

# Scrape every ad for an advertiser
python scraper.py "https://www.linkedin.com/ad-library/search?accountOwner=Eptura" --out output/Eptura

# Quick test with only 5 ads
python scraper.py "https://www.linkedin.com/ad-library/search?accountOwner=Eptura" --max 5

# A single ad
python scraper.py "https://www.linkedin.com/ad-library/detail/1687054086"
```

| Option | Meaning | Default |
|---|---|---|
| `url` | Ad Library search link or a single ad detail link | required |
| `--max N` | Maximum number of ads to scrape (0 = all) | 0 |
| `--out DIR` | Output folder | `output` |
| `--delay SEC` | Wait between ads | 1.0 |
| `--headful` | Show the browser window (useful for debugging) | off |

### Scraping several companies at once

Edit `run_all.sh` (one `run <FolderName> <accountOwner value>` line per company) and run:

```bash
./run_all.sh > output/run.log 2>&1 &
tail -f output/run.log        # watch progress
```

### Getting the search link

1. Open the [Ad Library](https://www.linkedin.com/ad-library), search for a company or advertiser, and apply any filters (country, date).
2. Copy the URL from the browser address bar and pass it in quotes.

## Output structure

```
output/<Company>/
  ads.csv              summary of all ads (one row per ad)
  ads.json             the same data with full detail
  <ad_id>/
    ad.json            advertiser, paid by, format, ad copy, variants, media URLs, full text
    text.txt           full visible text of the ad page
    page.html          raw HTML
    screenshot.png     full-page screenshot
    media/             image_1.jpg, video_1.mp4, ... (all variants)
```

## Good to know

- **Resume:** ads already saved (an `ad.json` exists) are skipped, so you can safely re-run after an
  interruption or to fill in ads that failed.
- **Size:** big advertisers produce many GB (screenshots and HTML are large). To shrink, delete
  `page.html` and `screenshot.png` from each ad folder, or remove those lines in `save_ad()`.
- **Ads without media:** text-only ads (or formats the scraper does not recognize) have an empty
  `media/` folder; their text is still saved in `ad.json` and `text.txt`.
- **Disk space:** make sure there is enough free space before large runs; a full disk causes failed ads
  (just re-run to retry them).
- If LinkedIn changes its page layout, selectors in `scraper.py` (`JS_MEDIA`, `click_next`, the ad-copy
  regex) may need updating.
