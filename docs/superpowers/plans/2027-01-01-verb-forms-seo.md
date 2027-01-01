# Verb Forms in Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let search engines find and tell apart the passive, reflexive, negative and question pages of each verb.

**Architecture:** `Verb.single_forms()` is the one list of indexable forms; the sitemap and the «Другие формы» block both use it. A small module builds the form wording for title, description and heading. `CoverbeArticle.changed_at` supplies `lastmod`.

**Tech Stack:** Django 1.11, Wagtail 2.1, PostgreSQL, Django templates.

**Spec:** `docs/superpowers/specs/2027-01-01-verb-forms-seo-design.md`

## Global Constraints

- Python 3.7 syntax; `conjugation/models.py` and `views.py` are indented with tabs.
- Labels and wording: exactly as in the spec's tables.
- Branch `feature/verb-forms-seo`, based on `render`. Stage files by name.
- The Docker test setup is only on `chore/docker-tests`. Copy `bin/test_docker.ps1`, `docker/test/` and `le_francais/settings/docker_test.py` into the worktree for test runs; never stage them, and delete the copies at the end.
- Test command: `.\bin\test_docker.ps1 conjugation`

## Review Focus

- A verb marked `can_reflexive` without a `ReflexiveVerb` row: no reflexive link, and the page still opens (Task 1).
- Two verbs sharing one address (accents only): one sitemap entry (Task 4).
- Homonyms: links and sitemap keep `_2` (Tasks 1 and 4).
- Nightly sync with the same content in another key order: `changed_at` stays (Task 3).
- `VerbSEO` title on a passive page: the passive wording wins (Task 2).

---

### Task 1: Single forms of a verb

**Files:**
- Modify: `conjugation/models.py` (`Verb`)
- Test: `conjugation/test_verb_forms.py` (create)

**Interfaces:**
- Produces: `VerbForm = namedtuple('VerbForm', 'key label url')`; `Verb.single_forms() -> List[VerbForm]`.
- Changes: `Verb.get_url(voice=VOICE_REFLEXIVE)` uses `s_` when `infnitive_first_letter_is_vowel()`, else `se_`.

- [ ] **Step 1: Write failing tests.** Create a `make_verb(infinitive, **flags)` helper, modelled on `VerbPageTests.setUp` in `test_coverbe.py` (same `Site` setup, `template_aimer.json`), adding a `ReflexiveVerb` row when asked.
  - `test_keys`: plain verb → `['active', 'negation', 'question']`; `can_passive` adds `passive`; `can_reflexive` with row adds `reflexive`; `can_be_pronoun` adds `pronoun`; all flags → the spec's order; `reflexive_only` + `can_passive` → `['reflexive', 'negation', 'question']`.
  - `test_urls`: progresser question is `/conjugaison/progresser_question/`; habiller reflexive is `/conjugaison/s_habiller/`; laver is `/conjugaison/se_laver/`; `reflexive_only` evanouir negation is `/conjugaison/s_evanouir_negation/`; `homonym=2` ressortir negation is `/conjugaison/ressortir_negation_2/`.
  - `test_missing_reflexive_row`: `can_reflexive=True` without a row → no `reflexive` key.
  - `test_every_form_opens`: for each verb above, every `form.url` returns 200 with `self.client.get(url, secure=True)`.
- [ ] **Step 2: Run.** Expected: FAIL, `single_forms` missing.
- [ ] **Step 3: Implement** `VerbForm`, `single_forms()` and the `get_url` change.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(conjugation): list the single forms of a verb`.

### Task 2: Wording and the «Другие формы» block

**Files:**
- Create: `conjugation/form_text.py`, `conjugation/templates/conjugation/other_forms.html`
- Modify: `conjugation/views.py` (`verb_page` context), `conjugation_title.html`, `conjugation_descritpion.html`, `verb_title.html`, `table.html`, all in `conjugation/templates/conjugation/`
- Test: `conjugation/test_verb_forms.py`

**Interfaces:**
- Consumes: `Verb.single_forms()`.
- Produces: `form_suffix(reflexive_only=False, passive=False, reflexive=False, pronoun=False, negative=False, question=False, feminine=False) -> str`, empty for the base page. Context: `form_suffix: str`, `other_forms: List[VerbForm]` without the entry whose `url == request.path`.

- [ ] **Step 1: Write failing tests.**
  - `test_suffix`: passive → `в пассивном залоге (voix passive)`; negative + question → `в отрицательной форме (négation), в вопросительной форме (question)`; `reflexive_only` + reflexive → `''`.
  - `test_title_description_heading`: on `parler_voix-passive`, the `<title>`, the description and the `<h1>` contain the passive suffix; `/conjugaison/parler/` keeps `Спряжение глагола parler во французском языке.`
  - `test_seo_text_only_on_base_page`: a `VerbSEO` title shows on the base page; the passive page has the passive title.
  - `test_s_en_description`: the description of `s-en_aller` contains `s'en aller` (after HTML unescaping).
  - `test_block_position`: in the sidebar, `class="other-forms"` comes after `class="dictionnaire"` and before `class="novichkam"`; on phones it is inside `other-forms-mobile`, after the conjugation tables and before `feedback_mobile`.
  - `test_block_links`: the block on `parler_negation` links to the base and question pages, and not to itself.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** The block is an `<h2>Другие формы</h2>` and a list of `<a href="{{ form.url }}">{{ v.infinitive }} — {{ form.label }}</a>`. Give the phone copy the existing Bootstrap class `d-lg-none`; no new CSS file. In the heading, put the suffix after the play button in `<small class="text-muted">`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Look at it.** Screenshot `parler_voix-passive` at 1280px and 375px; the block must sit where the spec says and the heading must not overflow.
- [ ] **Step 6: Commit** `feat(conjugation): name each verb form and link to the others`.

### Task 3: When an article really changed

**Files:**
- Modify: `conjugation/models.py` (`CoverbeArticle`), `conjugation/coverbe.py` (`store_article`, `apply_export`)
- Create: `conjugation/migrations/0078_coverbearticle_changed_at.py`
- Test: `conjugation/test_coverbe.py`

**Interfaces:**
- Produces: `CoverbeArticle.changed_at = DateTimeField(null=True, blank=True)`.

- [ ] **Step 1: Write failing tests.**
  - New article at T1 → `changed_at == T1`; same content at T2, keys in another order → `as_of == T2`, `changed_at == T1`; new content at T3 → `changed_at == T3`.
  - A row with `changed_at=None` and the same content stays `None` after a sync.
  - A deletion, by push or by the nightly sync → `changed_at` is the deletion's `as_of`; a repeated deletion push leaves it. A deletion for a verb never stored → `None`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Compare `json.loads` of the stored and new payloads, not their text. Keep the `as_of__lt` condition on every update, so that older pushes still lose.
- [ ] **Step 4: Run** the tests, and `manage.py makemigrations conjugation --check --dry-run`. Expected: PASS, and no changes for `CoverbeArticle`.
- [ ] **Step 5: Commit** `feat(conjugation): record when a Coverbe article changes`.

### Task 4: The sitemap

**Files:**
- Modify: `conjugation/sitemap.py`, `le_francais/urls.py`, `conjugation/models.py`
- Test: `conjugation/test_sitemap.py` (create)

**Interfaces:**
- Consumes: `Verb.single_forms()`, `CoverbeArticle.changed_at`, `coverbe.normalize_verb`.
- Produces: one class, `ConjugationSitemap`, used for the `conjugation` section.

- [ ] **Step 1: Write failing tests** against `/sitemap-conjugation.xml`.
  - `test_lists_single_forms_once`: the `<loc>` paths equal the `single_forms()` URLs of all verbs, with no repeats, including two verbs with the same `infinitive_no_accents` and a `_2` homonym.
  - `test_listed_pages_do_not_redirect`: every path returns 200.
  - `test_priority_follows_visits_and_puts_main_forms_first`: values as in the spec's `priority` section.
  - `test_lastmod`: every form of a verb with `changed_at` has that date; a verb without one has no `<lastmod>`.
  - `test_pages`: with `limit` patched to 1, the index lists `?p=2` and no address appears on both pages.
  - `test_queries`: the number of queries is the same for 2 and 5 verbs.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Order by `pk`, because `count` grows with every visit and moves verbs between pages. Use `select_related('reflexiveverb')`, skip a verb whose `get_absolute_url()` was already seen, and set `limit = 2000` verbs (at most 12,000 links). Load `changed_at` for the page's verbs in one query. Set `latest_lastmod` only when every item has a date, as Django does.
- [ ] **Step 4: Delete** the old sitemap classes, `Verb.get_all_urls` and `Verb.get_available_switches_configuration`. A search for these names outside `docs/` finds nothing else.
- [ ] **Step 5: Run everything:** `.\bin\test_docker.ps1`. Expected: PASS.
- [ ] **Step 6: Commit** `fix(seo): list real verb forms with lastmod in the conjugation sitemap`.

## After the deploy

Check that the migration ran, that the live sitemap has no redirects in a sample of 60 links, and resubmit `sitemap.xml` in Search Console (owner).
