# Daily Performance V2

Personal, mobile-first PWA. No build step.

## Run locally
Open `index.html` in a browser, or use `python -m http.server 8000` in this folder and visit http://localhost:8000. For iPhone installation and offline cache, deploy the entire folder over HTTPS, e.g. GitHub Pages. In Safari open the deployed URL, Share → Add to Home Screen → Open as Web App (if shown). No Apple developer account needed for this web version.

## Nutrition
Use Find food & build meal. Search calls USDA FoodData Central with DEMO_KEY by default (30/hr, 50/day per IP). A personal key can be typed into the session-only field; don't commit it. For production use a server-side API proxy and rate limiting. Search results use per-100 g nutrient data and scale to a gram-based serving if available; products with missing calories/protein/carbs/fat are excluded. Liquid or non-gram servings fall back to 100 g. Generic starter entries are estimates, branded entries link to manufacturer SmartLabel. Local search and recent foods work without network.

## Data
Same `daily-performance-v1` storage key for backward compatibility on same origin. Moving to a new URL/device needs V1 JSON export and V2 restore. Recent foods and saved meals are part of backups. No cloud sync, push notifications, barcode scanner, or native HealthKit yet. Live search depends on browser networking and USDA availability. Only food queries go to USDA, not the rest of the log.

## Development
Use GitHub as the shared source, not chat attachments. Start Claude Code inside this folder (`claude`) and review changes before committing. See AGENTS.md. Run `node test_nutrition.cjs` for offline nutrition unit tests. `python test_tracker.py` is a browser smoke test using a mocked USDA response; it requires Playwright and Chromium and was blocked by the build environment browser policy. Live API, browser interactions, PWA installation and iPhone Safari require manual testing.

## V2.1 data protection
Unreadable or newer-format data is never overwritten without confirmation; editing pauses and the original can be exported. Restore validates the whole file and keeps the replaced data as a copy. On each release, bump `CACHE` in `sw.js` and keep the `app` meta tag in `index.html`. Run `python test_data_protection.py` (Playwright, Chromium and git history) as well as the other two tests.

## V2.2 tracking accuracy
Unknown nutrients are stored as 0 plus an `unknown` list, shown as `?` or `≥`, and never counted as in range. Estimated calories carry `estimated`. Personal foods are in `library` and are included in backups. Add synonyms or misspellings in `FOOD_SYNONYMS` and `SPELLING` in `index.html`. Open Food Facts (ODbL) is queried only when its button is tapped. Run `python test_tracking_v22.py` with the other tests.

## V2.3 fast logging
Barcodes are decoded on the device with `vendor/zxing-0.23.0.min.js` (`@zxing/library` 0.23.0, Apache-2.0, license alongside). A remembered USDA key lives in its own `dp-usda-key` storage entry and is never exported. Ingredients carry a `base` snapshot so quantities can be edited without consulting the library. Run `python test_fast_logging.py` with the other tests.
