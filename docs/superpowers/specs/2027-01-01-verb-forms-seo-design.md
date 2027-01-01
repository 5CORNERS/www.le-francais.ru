# Verb forms in search: design

## Why

People searching for a form of a verb (for example "parler passive") should be able to land on the page for that form.
Google has little to go on today:

- All forms of a verb share one title, description and heading.
- The form switches are an HTML form, so there are no plain links between the forms.
- The conjugation sitemap lists wrong addresses. In `Verb.get_all_urls`, `'active' in switch` is false for `question`
  and `negation`, so they come out as passive. Verbs without a passive then redirect, other verbs get duplicates, and
  the real question and negation pages are missing. `se_` links of verbs starting with a vowel redirect to `s_`.
- The conjugation sitemap has no `lastmod`.

## Goals

1. Each form says which form it is in its title, description and heading.
2. Each verb page links to the verb's other single forms in a «Другие формы» block.
3. The sitemap lists only those single forms, without redirects or duplicates.
4. `lastmod` appears in the conjugation sitemap and only changes when the page content does. The forum, topic and
   Wagtail sitemaps already have it.

Non-goals: changing the conjugation tables or the switches, removing any page, `noindex`, `lastmod` in the sitemap index
(Django 1.11 has no support for it). Google decides what it shows; none of this guarantees a position.

## Single forms

At most six per verb, in this order, using the redirect rules of `verb_page`:

| Key | Label | Listed when |
|---|---|---|
| `active` | активный залог | not `reflexive_only` |
| `reflexive` | возвратный залог | `can_reflexive` or `reflexive_only`, and the verb has a `ReflexiveVerb` row |
| `pronoun` | возвратный залог с «s'en» | `can_be_pronoun` |
| `passive` | пассивный залог | `can_passive` and not `reflexive_only` |
| `negation` | отрицательная форма | always; reflexive address for `reflexive_only` verbs |
| `question` | вопросительная форма | always; reflexive address for `reflexive_only` verbs |

Combinations and feminine pages keep working and get accurate titles, but are not in the sitemap or the block.

## Wording

Suffix parts, joined with a comma, in this order:

- passive: `в пассивном залоге (voix passive)`
- reflexive or s'en, unless the verb is `reflexive_only`: `в возвратном залоге (voix pronominale)`
- negation: `в отрицательной форме (négation)`
- question: `в вопросительной форме (question)`
- feminine: `в женском роде (féminin)`

Title: `Спряжение глагола parler в пассивном залоге (voix passive)`. Pages without a suffix keep today's title and
description. `VerbSEO` texts apply only to pages without a suffix. The heading shows the suffix after the verb.

## «Другие формы» block

- Desktop: in the sidebar, after «Новичкам» and before the feedback text (requested by the owner).
- Below 992px the whole sidebar is hidden, «Новичкам» included. There the block goes below all the conjugation
  tables (requested by the owner).
- It lists every single form except the current page.

## `lastmod`

`CoverbeArticle.as_of` cannot be used: the nightly sync renews it for every article. A new nullable
`CoverbeArticle.changed_at` is set to `as_of` only when the article's parsed content differs from the stored one.
Existing rows start empty, and verbs without a date get no `lastmod`.

## `priority`

Requested by the owner. Verbs are ranked by visits (`Verb.count`). The main form gets 1.0 for the top 100 verbs, 0.9 up
to 500, 0.8 up to 1,500, 0.7 up to 3,500 and 0.6 for the rest. Other forms get 0.5 less, so they stay below every main
form. Google says it ignores `priority`; other search engines may use it.

## Structured data

Requested by the owner. Each verb page carries JSON-LD beside the site-wide block: a `WebPage` + `LearningResource` with
the page's own title, description and canonical address, the verb as `about`, and a breadcrumb trail (home, conjugation,
verb, form). No `dateModified`: it would make verb pages depend on the new column, which previews don't have.

## Share tags

Requested by the owner. `og:title` and `og:description` of verb pages and of the conjugation index repeat the page's own
title and description. The image stays the site icon.

## Approaches considered

1. **Base pages only.** Smallest sitemap, but hides the forms people should find. Rejected.
2. **Single forms with their own wording and links.** Chosen.
3. **Every valid combination.** Covers rare searches, at the cost of tens of thousands of near-identical pages.
