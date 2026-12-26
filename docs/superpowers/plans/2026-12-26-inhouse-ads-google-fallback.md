# In-house Ads First, Google as Fallback — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Visitors who get Google ads see in-house ads first, never AdFinity or Yandex, and Google fills the place when there is no in-house ad.

**Architecture:** A checkbox on `LineItem` keeps network campaigns out of the ad server's choice when Google ads are on. The two affected places pass a Google unit to the ad script, which requests it only when the ad server returns nothing.

**Tech Stack:** Python 3.7, Django 1.11, Wagtail 2.1, jQuery, Google Publisher Tag.

**Spec:** `docs/superpowers/specs/2026-12-26-inhouse-ads-google-fallback-design.md`

## Global Constraints

- Python 3.7 syntax only.
- No change where Google ads are off (blocked countries, `GPT_DISABLED`).
- Verb page unit: `/22823653324/conjugations_sidebar_top`, size `[336, 280]`.
- Home page unit: `/22823653324/lf_fr_main_rsb_01`, sizes `[[300, 250], [300, 600], [336, 280], [160, 600], [120, 600]]`.
- Run tests without `--keepdb`: `tools\bin\micromamba.exe run -p tools\env python manage.py test <labels> --noinput`.

## Review Focus

1. The ad server fails or times out: Google fills the place (Task 2, browser check).
2. The page is opened with `?test_gpt_disabled=1`: AdFinity still works (Task 1 test, Task 2 forwards the parameter).
3. A campaign mixes AdFinity and in-house creatives: the migration leaves it alone (Task 1 test).
4. A logged-in user who has not paid gets the fallback; a paying user does not (Task 2 test).
5. The sidebar is hidden on phones: neither our ad server nor Google is asked (Task 2, browser check).

---

### Task 1: Keep network campaigns out when Google ads are on

**Files:**
- Modify: `ads/models.py`, `ads/admin.py`, `ads/views.py` (`get_creative_dict`)
- Create: `ads/migrations/0033_lineitem_only_when_google_disabled.py`
- Test: `ads/test_google_fallback.py`

**Interfaces:**
- Consumes: `home.utils.is_gpt_disabled(request) -> bool`
- Produces: `LineItem.only_when_google_disabled: bool`; migration function `mark_network_line_items(apps, schema_editor)`

- [ ] **Step 1: Write failing tests** for `get_creative_dict`: a flagged campaign is empty for `FR`, served for `RU`, served for `FR` with `GPT_DISABLED=1`, served for `FR` with `test_gpt_disabled=1`; an in-house campaign is served for `FR`. For the migration: AdFinity-only and Yandex-only campaigns are marked, in-house, mixed and empty ones are not.
- [ ] **Step 2: Run them.** Expected: FAIL, unknown field.
- [ ] **Step 3: Implement** the field, admin entry, migration and filter.
- [ ] **Step 4: Run** `ads`. Expected: PASS. `makemigrations ads --check --dry-run` shows no new changes from this field.
- [ ] **Step 5: Commit.**

### Task 2: Google fallback in the two places

**Files:**
- Modify: `ads/templatetags/ads.py` (`include_ad`), `ads/templates/ads/include_ad.html`, `ads/static/random.js`, `ads/static/random.min.js`
- Modify: `conjugation/templatetags/conjugation_tags.py`, `home/templatetags/site_tags.py`, `home/templates/tags/conjugation_advert_body.html`, `home/templates/tags/advert_body.html`
- Modify: `conjugation/templates/conjugation/table.html`, `home/templates/home/index_page.html`
- Test: `ads/test_google_fallback.py`

**Interfaces:**
- Produces: `include_ad(..., google_unit=None, google_sizes=None)`, rendered as `data-google-unit` and `data-google-sizes`; `conjugation_advertisement_body(context, code, google_unit=None, google_sizes=None)` and `page_advert_body(context, placement, page_type, google_unit=None, google_sizes=None)`, where a given `google_unit` means "in-house first"; JS `showGoogleFallback($div)`.

- [ ] **Step 1: Write failing tests:** both tags render our container with the Google attributes for `FR`, without them for `RU`; the verb page tag leaves them out for a paying user and keeps them for a logged-in user who has not paid; calls without `google_unit` still render the Google body for `FR`; the page templates no longer define the three slots in the head; `random.min.js` contains `showGoogleFallback`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Rebuild `random.min.js` with esbuild, whitespace and syntax only, so global function names stay.
- [ ] **Step 4: Run** `ads`, `conjugation` and `home.tests`. Expected: PASS.
- [ ] **Step 5: Check in a browser** on the local site: in-house ad shown, no Google request; ad server empty or failing, Google slot requested once; phone width, neither requested.
- [ ] **Step 6: Commit.**
