# Coverbe Articles Stored on Le-Francais - Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Verb pages show Coverbe articles from our own database, and Coverbe pushes every change to it.

**Architecture:** Firestore triggers in CoVerbe rebuild a changed article and POST it to Django, which stores one row per verb and embeds the JSON in the page. A nightly command pulls a full export to correct anything missed. A setting, off by default, switches pages to the stored copy.

**Tech Stack:** Django 1.11 / Python 3.7, PostgreSQL, vanilla JS; TypeScript Firebase Functions v2, Firestore Enterprise.

**Spec:** `docs/superpowers/specs/2026-12-25-coverbe-article-copy-design.md`

## Global Constraints

- Python code must run on 3.7 (local) and 3.9 (production). No walrus, no `match`.
- Run Python only as `tools\bin\micromamba.exe run -p tools\env python ...` with `MAMBA_ROOT_PREFIX` set. Tests need local PostgreSQL on port 5433.
- Le-Francais branch: `feature/coverbe-article-copy` from `origin/render`; PR into `render`. CoVerbe branch: same name from `main`; PR into `main`.
- Stage files by name only, never `git add .` or `-A`. The working tree holds unrelated staged work, so commit by path. Commit only once Anton has authorised commits for this plan.
- `bin/cull_logs.sh` must keep LF line endings.
- Setting names: `COVERBE_LOCAL_ARTICLES` (default off), `COVERBE_SYNC_SECRET`, `COVERBE_EXPORT_URL` (default `https://coverbe.web.app/api/export/articles`).
- Auth header: `Authorization: Bearer <secret>`. Never log or commit the secret. An empty configured secret rejects every request.
- `asOf` is an ISO 8601 UTC string recorded **before** the Firestore reads begin.
- Merging to CoVerbe `main` deploys hosting and functions automatically.

## Findings that settle the spec's open points

- **Node:** `nodejs20` is no longer offered in `europe-west1`; 22, 24 and 26 are. Use 22, the smallest step.
- **Nightly job:** the Render cron `le-francais-cron-clearsessions` runs `bin/cull_logs.sh` at 02:00 UTC. Add the sync there; no new cron. Its auto-deploy is off, so it needs a manual deploy.
- **Firestore client:** push and export read through `firebase-admin`. The browser SDK used by the API can answer from an empty cache when offline, which could look like a deletion.

## Review Focus

1. Article text containing `</script>` or U+2028: the page must not break. (Task 4)
2. The same verb with composed and decomposed accents: one row. (Task 1)
3. Two first pushes for a new verb at the same moment: no error, newest wins. (Task 1)
4. A truncated or malformed export: nothing changes. (Task 3)
5. Homonyms sharing an infinitive: both pages show the same article, as today. (Task 4)

---

## Part A - Le-Francais

### Task 1: Article storage

**Files:** Modify `conjugation/models.py`; create `conjugation/coverbe.py`, `conjugation/migrations/0077_coverbearticle.py`, `conjugation/test_coverbe.py`

**Interfaces - Produces:**
- `CoverbeArticle(verb: CharField(max_length=128, unique), payload: TextField(null), as_of: DateTimeField)`; `payload` is a JSON string, null means deleted.
- `coverbe.normalize_verb(value: str) -> str` (NFC, stripped)
- `coverbe.parse_as_of(value: str) -> datetime` (aware UTC; `ValueError` if invalid or without a timezone)
- `coverbe.store_article(verb: str, article: Optional[dict], as_of: datetime) -> bool` (True if written)

- [ ] **Step 1: Write failing tests** in `StoreArticleTests(TestCase)`, with `T1 < T2`:

```python
def test_newer_wins_and_older_or_equal_is_ignored(self):
    self.assertTrue(store_article('parler', {'verb': 'parler', 'n': 1}, T1))
    self.assertTrue(store_article('parler', {'verb': 'parler', 'n': 2}, T2))
    self.assertFalse(store_article('parler', {'verb': 'parler', 'n': 3}, T1))
    self.assertFalse(store_article('parler', {'verb': 'parler', 'n': 4}, T2))
    self.assertEqual(json.loads(CoverbeArticle.objects.get().payload)['n'], 2)

def test_late_push_cannot_restore_deleted_article(self):
    store_article('parler', None, T2)
    self.assertFalse(store_article('parler', {'verb': 'parler'}, T1))
    self.assertIsNone(CoverbeArticle.objects.get().payload)

def test_accent_forms_share_one_row(self):
    store_article('e\u0301tudier', {'verb': 'x'}, T1)
    store_article('\u00e9tudier', {'verb': 'x'}, T2)
    self.assertEqual(CoverbeArticle.objects.get().verb, '\u00e9tudier')

def test_insert_race_falls_back_to_update(self):
    # Patch the first conditional update to return 0 although the row exists.
    # Expect no IntegrityError and the newer payload stored.
```

- [ ] **Step 2: Run** `manage.py test conjugation.test_coverbe`. Expected: import error.
- [ ] **Step 3: Implement.** `store_article` runs a conditional `filter(verb=..., as_of__lt=as_of).update(...)`; if no row changed, it inserts inside `transaction.atomic()`; on `IntegrityError` it repeats the conditional update once.
- [ ] **Step 4:** `makemigrations conjugation -n coverbearticle`. The migration must contain only `CreateModel`; remove unrelated detected changes and report them.
- [ ] **Step 5: Run tests.** Expected: PASS. **Commit.**

### Task 2: Push endpoint

**Files:** Modify `conjugation/views.py`, `le_francais/urls.py`, `le_francais/settings/base.py`; test `conjugation/test_coverbe.py`

**Interfaces**
- Consumes: Task 1.
- Produces: `POST /api/coverbe/articles/`, URL name `coverbe_push`, body `{"verb": str, "asOf": str, "article": object|null}`.

- [ ] **Step 1: Write failing tests** in `PushTests`, using `override_settings(COVERBE_SYNC_SECRET='s3cret')`:

| Test | Request | Expected |
|---|---|---|
| `test_stores_article` | valid | 204, row stored |
| `test_deletes_article` | `article: null` | 204, null payload |
| `test_older_push_is_accepted_but_ignored` | older `asOf` | 204, row unchanged |
| `test_rejects_bad_or_missing_secret` | wrong header, no header | 401, no row |
| `test_rejects_everything_when_secret_unset` | setting `''`, header `Bearer ` | 401 |
| `test_rejects_bad_data` | invalid JSON; list body; empty verb; verb over 128 characters; bad `asOf`; `article` a string; `article.verb` differs from `verb` | 400 each, no row |
| `test_get_not_allowed` | GET | 405 |

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** `coverbe_push(request)`: `csrf_exempt`, `require_POST`, `hmac.compare_digest` on bytes. Place the URL above the existing `^api/` includes. Add the three settings; `COVERBE_LOCAL_ARTICLES` is on only for `true`, `1` or `yes`, ignoring case.
- [ ] **Step 4: Run tests.** Expected: PASS. **Commit.**

### Task 3: Sync command and nightly run

**Files:** Create `conjugation/management/commands/sync_coverbe_articles.py`; modify `bin/cull_logs.sh`; test `conjugation/test_coverbe.py`

**Interfaces**
- Consumes: `store_article`, `parse_as_of`; export `{"asOf": str, "count": int, "articles": [article]}` from Task 8, each article having `verb`.
- Produces: `coverbe.apply_export(data: dict) -> dict` with keys `stored`, `deleted`, `unchanged`; `manage.py sync_coverbe_articles`.

- [ ] **Step 1: Write failing tests** in `SyncTests`, mocking `requests.get`:
  - `test_stores_and_marks_missing_deleted`: rows A and B at T1, export at T2 with A only. A updated, B payload null.
  - `test_keeps_article_pushed_after_export`: B at T3, export at T2 without B. B unchanged.
  - `test_bad_export_changes_nothing`: empty `articles`; `count` differs from the list length; an article without `verb`; missing `asOf`; HTTP 500; invalid JSON. Each raises `CommandError` and leaves rows unchanged.
  - `test_sends_secret`: header is `Bearer s3cret`, timeout is 60.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Validate the entire export before writing; apply it in one transaction; print the three counts.
- [ ] **Step 4:** Append to `bin/cull_logs.sh`, first adding the missing newline after its last line: `/app/.heroku/python/bin/python3 /app/manage.py sync_coverbe_articles`. Check with `git ls-files --eol bin/cull_logs.sh` that it is still LF.
- [ ] **Step 5: Run tests.** Expected: PASS. **Commit.**

### Task 4: Article in the verb page

**Files:** Modify `conjugation/coverbe.py`, `conjugation/views.py` (`verb_page`), `conjugation/templates/conjugation/table.html`; test `conjugation/test_coverbe.py`

**Interfaces**
- Consumes: Task 1.
- Produces: `coverbe.article_for_page(infinitive: str) -> dict`; `coverbe.json_for_script(data: dict) -> SafeText`; the page element `<script type="application/json" id="coverbe-article">`, placed before both translation blocks.

- [ ] **Step 1: Write failing tests**
  - `test_missing_or_deleted_article_payload`: returns `verb`, `moderationStatus: 'none'`, empty `groups`, `phrases` and `idioms`, and a `comment` equal to the text Coverbe returns today. Take the expected text from `GET https://coverbe.web.app/api/enp6enp6` and save it as a fixture; the link must be `https://coverbe.web.app/` plus the unpadded base64url infinitive.
  - `test_json_is_safe_in_script`: for `{'a': '</script><!--&\u2028'}` the output contains none of `<`, `>`, `&`, U+2028, and `json.loads` returns the original.
  - `test_page_embeds_article_once_when_on`: exactly one `id="coverbe-article"`, with the stored JSON.
  - `test_page_has_no_article_when_off`: the element is absent.
  - `test_homonyms_share_article`: both pages embed the same payload.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Pass `coverbe_article_json` in the `table.html` context only when the setting is on. The courses table response (`?get-table`) is unchanged.
- [ ] **Step 4: Run tests.** Expected: PASS. **Commit.**

### Task 5: `dictionary.js` reads the page

**Files:** Modify `conjugation/static/conjugation/js/dictionary.js`, `dictionary.min.js`, `dictionary.min.js.map`; create a test next to the existing Vitest tests in `forum_editor_src`, named `conjugation-dictionary.test.js`

**Interfaces - Consumes:** `#coverbe-article` from Task 4.

- [ ] **Step 1: Write failing tests** (jsdom, load the script source, stub `fetch`):
  - `renders both containers without fetching`: two `.dictionnaire[data-verb="parler"]` plus the element. Both contain `Перевод глагола PARLER`; `fetch` is not called.
  - `fetches when the element is absent`: `fetch` is called with `https://coverbe.web.app/api/cGFybGVy`.
  - `fetches when the JSON is invalid or for another verb`: same result.
- [ ] **Step 2: Run** `npm test` in `forum_editor_src`. Expected: the first test FAILS.
- [ ] **Step 3: Implement** `readEmbeddedArticle(verbId)`, returning the parsed object or `null`, and call it in `init` before the loading state.
- [ ] **Step 4: Rebuild**, from the `js` folder: `npx uglify-js@3 dictionary.js -o dictionary.min.js --source-map "url=dictionary.min.js.map"`. Run the same tests against the minified file.
- [ ] **Step 5: Run** `npm test` and the full `manage.py test conjugation`. Expected: PASS. Check a verb page in the browser at desktop and mobile widths. **Commit.**

---

## Part B - CoVerbe

### Task 6: Shared article builder and Node 22

**Files:** Create `functions/src/article.ts`, `functions/src/article.test.ts`; modify `functions/src/index.ts`, `functions/package.json`, `.github/workflows/firebase-hosting-merge.yml`

**Interfaces - Produces:**
- `buildArticle(verbId: string, verbData: any | null, blocks: any[], examples: any[]): VerbArticle` (pure; does its own sorting)
- `articleExists(verbData: any | null, blocks: any[]): boolean` (true if either is present)

- [ ] **Step 1:** Save current API responses for `parler`, `etre`, `savoir`, `prendre` and `zzzzzz`, for comparison after deployment.
- [ ] **Step 2: Write failing tests** (`node:test`): a single Roman group is flattened; two groups are numbered I and II; phrases with and without senses; each of the five `comment` cases; the link uses unpadded base64url; `articleExists` for all four combinations.
- [ ] **Step 3: Implement** by moving the code from the `/api/:encodedVerbId` handler unchanged. The handler keeps its reads and status codes.
- [ ] **Step 4:** Set `engines.node` to `"22"` and the workflow's `node-version` to `22`. Add the script `"test": "tsc && node --test lib/"`.
- [ ] **Step 5: Run** `npm test`. Expected: PASS. **Commit.**

### Task 7: Push triggers

**Files:** Create `functions/src/push.ts`, `functions/src/push.test.ts`; modify `functions/src/index.ts`

**Interfaces**
- Consumes: Task 6.
- Produces: `verbIdsFromChange(kind: "verbs"|"blocks"|"examples", docId: string, before: any|undefined, after: any|undefined): string[]`; `isRetryable(status: number): boolean`; `isExpired(eventTime: string, now: number): boolean`; `pushVerb(verbId: string): Promise<void>`; exported functions `pushOnVerb`, `pushOnBlock`, `pushOnExample`.

- [ ] **Step 1: Write failing tests**
  - Verb IDs: `verbs` uses the document ID; `blocks` create, edit and delete give one ID; a move from `a` to `b` gives both; a missing `verbId` gives none.
  - `isRetryable`: true for 429, 500, 503; false for 400, 401, 404.
  - `isExpired`: false at 59 minutes, true at 61.
- [ ] **Step 2: Implement.** Options: database `production`, region `europe-west1`, `retry: true`, `maxInstances: 5`, secret `COVERBE_SYNC_SECRET` through `defineSecret`. `pushVerb` records `asOf`, reads through `firebase-admin`, and posts to `https://www.le-francais.online/api/coverbe/articles/` with a 20-second timeout. Network errors and retryable statuses throw; others are logged with verb and status only.
- [ ] **Step 3: Run** `npm test`. Expected: PASS. **Commit.**

### Task 8: Export and index definitions

**Files:** Create `functions/src/export.ts`, `functions/src/export.test.ts`, `firestore.indexes.json`; modify `functions/src/index.ts`, `firebase.json`

**Interfaces - Produces:** `buildExport(asOf: string, verbs: any[], blocks: any[], examples: any[]): {asOf, count, articles}`; `GET /api/export/articles`.

- [ ] **Step 1: Write failing tests:** articles are grouped by verb; a verb with blocks but no verb document is included; a verb document without blocks is included; `count` equals the list length; `isAuthorized(header, secret)` is false for a wrong, missing or empty secret.
- [ ] **Step 2: Implement.** Read each collection once through `firebase-admin`. Return 401 without the secret and `Cache-Control: no-store`. Add the secret to the `api` function's options.
- [ ] **Step 3:** Generate `firestore.indexes.json` with `firebase firestore:indexes --database production`. It must hold exactly the two `verbId` indexes. Reference it from the `production` entry in `firebase.json`.
- [ ] **Step 4: Run** `npm test`. Expected: PASS. **Commit.**

---

## Part C - Rollout

Each step changes a live system and needs Anton's go-ahead.

- [ ] **1.** Generate the secret. Anton adds it to Render (web service and the `clearsessions` cron) and to Firebase Secret Manager.
- [ ] **2.** Merge the Le-Francais PR with the switch off. Check the migration ran, a verb page is unchanged, and an unsigned POST to the endpoint returns 401.
- [ ] **3.** Merge the CoVerbe PR. Check that CI could access the secret, all five functions (`api`, `onUserDeleted` and the three triggers) are active on Node 22, and the responses saved in Task 6 are unchanged.
- [ ] **4.** Run `sync_coverbe_articles` in production. Compare 20 stored articles with the API, including accented verbs and one homonym pair. List articles whose verb matches no `Verb.infinitive`.
- [ ] **5.** Anton edits a test verb in Coverbe. Check that it is stored within a minute.
- [ ] **6.** Set `COVERBE_LOCAL_ARTICLES=true`. Check that verb pages make no request to `coverbe.web.app`.
- [ ] **7.** Deploy the `clearsessions` cron, run it once and check the sync counts.
- [ ] **8.** The next day, check that API calls and Firestore reads have fallen.

**Rollback:** set `COVERBE_LOCAL_ARTICLES` to off. Pages return to calling Coverbe directly.
