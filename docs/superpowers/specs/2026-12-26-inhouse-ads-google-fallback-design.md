# In-house ads first, Google as fallback — Design

**Date:** 2026-12-26
**Status:** Approved

## Why

AdSense income dropped. For visitors who should get Google ads, our own ad server takes two Google places:

- the top of the verb page sidebar (`conjugations_sidebar_top`);
- the home page sidebar (`lf_fr_main_rsb_01`).

Since commit `ef86e4fb` (2025-10-25) both places always use our ad server. When it picks AdFinity, the visitor sees a blank box, because the AdFinity script is only loaded where Google ads are off. The page still asks Google for ads for these places, and those ads have no container to appear in.

## Goals

For visitors who get Google ads:

1. In-house ads keep both places, with their existing priorities and display limits.
2. Our ad server never offers AdFinity or Yandex, on any page.
3. When there is no in-house ad to show in these two places, Google fills them. Google is asked only at that point.

Paying users see only in-house ads at the top of verb pages, never a Google ad there.

## Non-goals

- No change for visitors in blocked countries or when `GPT_DISABLED` is on.
- No change to the forum, lesson and article sidebars, which do not use our ad server for these visitors.
- Auto ads are an AdSense account setting and are not part of this change.

## Approaches

| Approach | Trade-off |
|---|---|
| **Checkbox on the ad campaign plus a Google fallback in the ad script (chosen)** | Works for any future network and follows `GPT_DISABLED`; needs a small migration |
| Limit AdFinity to blocked countries in the admin | No code, but the place stays empty instead of going to Google, and AdFinity stops working elsewhere when `GPT_DISABLED` is on |
| Give both places back to Google | Two-line change, but the in-house ads are lost; rejected by the owner |

## How it works

- **Campaign checkbox.** `LineItem.only_when_google_disabled`, off by default. The migration turns it on for campaigns whose creatives are all AdFinity or Yandex blocks. A campaign that mixes them with in-house creatives is left alone, so no in-house ad disappears.
- **Ad server.** When Google ads are on for the visitor, campaigns with the checkbox are left out. The page's `test_gpt_disabled` parameter is passed on, so test pages and the ad server agree.
- **Fallback.** The two places carry the Google unit path and sizes. If the ad server has nothing to show or fails, the ad script defines and displays the Google slot in the same container. If the container is too narrow for the place's sizes, nothing is requested.
- **No early requests.** The page head no longer defines the Google slots for these two places, nor `lf_fr_main_rsb_02`, which has no container.

## Left to the builder

Names, test layout and the exact markup.
