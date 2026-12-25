# Coverbe Articles Stored on Le-Francais - Design

**Date:** 2026-12-25
**Status:** Awaiting approval
**Repositories:** `le-francais` (base `render`), `5CORNERS/CoVerbe`

## 1. Why

Every verb page calls the Coverbe API twice, and most callers are crawlers. The last bill showed 390,872 calls and 101,003,885 Firestore read units (EUR 9.08 of EUR 9.49). Indexes on `blocks.verbId` and `examples.verbId` were added on 2026-12-25 to make each call cheaper. This change removes the calls.

**Goals**
- Viewing a verb page makes no request to Coverbe.
- New verbs, edits and deletions in Coverbe normally appear on Le-Francais within seconds.
- A missed update is corrected within a day.

**Non-goals**
- Changing how articles look, or which moderation statuses are shown.
- Changing how editors work in Coverbe.
- Sanitising article HTML. `dictionary.js` already inserts Coverbe content as HTML; that is unchanged and deserves its own task.

## 2. Approaches considered

| Option | Trade-off |
|---|---|
| **A. Full copy in our database, pushed by Coverbe (chosen)** | Changes in both repositories |
| B. Coverbe signals a change, we fetch on the next visit | The fetch can hold a web worker for about a second |
| C. Nginx cache on the `.online` server | Least code, but clearing one verb on a push is awkward |

Anton chose A on 2026-12-25.

## 3. Coverbe side

1. **Shared builder.** Move the article-building code out of the `/api/:encodedVerbId` handler into one function. The API, push and export all use it, so their output is identical. The public API keeps its current behaviour.
2. **Push triggers.** `onDocumentWritten` on `verbs`, `blocks` and `examples` in the `production` database, region `europe-west1` (as `onUserDeleted`). Each one:
   - takes the verb ID from the document before and after the write (both, if it moved);
   - records the time, then reads and builds the article;
   - sends `{verb, asOf, article}` to Le-Francais. `article` is `null` when the verb has neither a verb document nor blocks.
3. **Retries.** Enabled for network errors, 429 and 5xx. Events older than one hour are dropped and left to the nightly sync. Other 4xx responses are logged and not retried.
4. **Export.** `GET /api/export/articles`, protected by the shared secret, returns `{asOf, articles: [...]}`. It reads each collection once, so a full export should cost roughly what one unindexed page call used to.
5. **Indexes in the repo.** Add the two live indexes to `firestore.indexes.json` and reference it from `firebase.json`.

## 4. Le-Francais side

1. **Model `conjugation.CoverbeArticle`**
   - `verb`: unique, matches `Verb.infinitive` (the key used today, so homonyms keep sharing one article);
   - `payload`: article JSON, or null for a deleted article;
   - `as_of`: Coverbe's read time.

   Deleted articles keep their row, so a late, older push cannot bring them back.
2. **Push endpoint** `POST /api/coverbe/articles/`
   - Checks the secret in constant time.
   - Writes only if `asOf` is newer than the stored value, in a single atomic step.
   - Returns 204 when stored or ignored as older, 400 for bad data, 401 for a bad secret.
3. **Command `sync_coverbe_articles`**
   - Loads the export with the same "newer wins" rule.
   - Marks articles missing from the export as deleted, unless they were updated after the export's `asOf`.
   - Stops without changes if the export is empty or malformed.
   - Used for the first fill, then nightly.
4. **Verb page**
   - Includes the article once as JSON, escaped so that its content cannot close the script tag.
   - With no article, includes the existing "help us add one" message, now kept on our side.
5. **`dictionary.js`**
   - Both the mobile and desktop blocks render from the included JSON.
   - If the JSON is absent, it uses the existing request to Coverbe.
   - `dictionary.min.js` is rebuilt.
6. **Switch `COVERBE_LOCAL_ARTICLES`**, off by default. While off, pages work as they do today. It prevents pages from showing "no article" before the first fill, and it is the rollback.

## 5. Configuration

- `COVERBE_SYNC_SECRET`: the same random value in Render and in Firebase Secret Manager. Sent as `Authorization: Bearer`, never committed or logged.
- Push target: `https://www.le-francais.online`.

## 6. Failure behaviour

| Failure | Result |
|---|---|
| Coverbe is down | Pages keep showing stored articles |
| Le-Francais is down or deploying | Pushes retry, then the nightly sync catches up |
| Pushes arrive out of order | The newest `asOf` wins |
| One save causes many pushes | Each is one small write; the last leaves the complete article |

## 7. Testing

- **Django:** secret check, bad data, new/edit/delete, older push ignored, sync including deletions and an empty export, JSON escaping, page with and without an article, switch on and off.
- **Coverbe:** builder output matches the current API for sample verbs; verb ID extraction for create, edit, delete and move; retry decisions.
- **`dictionary.js`:** two blocks render with no request; falls back when the JSON is absent.
- **Live:** compare stored articles with the API for a sample, then edit a test verb and watch it arrive.

## 8. Rollout

1. Deploy Le-Francais with the switch off, including the migration and secret.
2. Deploy the Coverbe functions with the secret.
3. Run the first sync and compare a sample with the API.
4. Turn the switch on.
5. Schedule the nightly sync.
6. Confirm in the logs that API calls fall, and in billing that reads fall.

## 9. To settle in the plan

- **Node version.** The functions use Node 20, which may no longer be accepted for new deployments. Check Google's runtime schedule and move to a supported version if needed.
- **Nightly job.** Check whether an existing Render cron job can run the sync. A new one may add a small cost.
- **Local database.** It was not running during design, so homonym and name matching still needs checking against real verbs.
