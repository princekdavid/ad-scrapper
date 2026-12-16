#!/bin/bash
# Scrape all competitor ad libraries into output/<Company>/
cd "$(dirname "$0")"
PY=.venv/bin/python
run() { $PY scraper.py "https://www.linkedin.com/ad-library/search?accountOwner=$2" --out "output/$1" "${@:3}"; }
run Eptura Eptura
run VergeSense VergeSense
run OfficeSpace OfficeSpace
run Tango Tango
run Kadence Kadence
run Cushman_and_Wakefield Cushman+and+Wakefield
run JLL JLL
run CBRE CBRE
