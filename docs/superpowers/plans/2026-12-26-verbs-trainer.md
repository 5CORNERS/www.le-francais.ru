# Verb Trainer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild the verb trainer as a standalone, tested Vue 3 app and ship it into the three places Le-Francais uses it.

**Architecture:** Pure functions turn API data into cards and each card into a list of steps (sound, wait, reveal). A framework-free player runs those steps through a replaceable audio output. Vue only renders the player's state. The built files are copied into the Django app, which mounts them from one template.

**Tech Stack:** Vue 3.5, TypeScript 6.0, Vite 8, Vitest 4, jsdom 29; Django 1.11, Python 3.7.

**Spec:** `docs/superpowers/specs/2026-12-26-verbs-trainer-design.md`

**Scope now:** Tasks 1-7 build the app. Tasks 8-9 put it into the site and are deferred at the owner's request (2026-12-26); do not start them without a new go-ahead.

## Global Constraints

- New project: `verbs-trainer` (called `APP` below). Site: `le-francais` (called `SITE`).
- Versions: `vue@^3.5.48`, `vite@^8.4.6`, `@vitejs/plugin-vue@^6.1.2`, `vitest@^4.1.11`, `jsdom@^29.1.1`, `@vue/test-utils@^2.6.0`, `vue-tsc@^3.4.5`, `typescript@~6.0.3`. Vitest 5 and jsdom 31 do not support the installed Node 25.
- Build target `safari13`. No runtime dependency except Vue: no jQuery, Bootstrap or Howler inside the app.
- All CSS is scoped under `.verbs-trainer`.
- Site code: Python 3.7, Django 1.11. No `?v=` on `{% static %}`. Run Python only through Micromamba.
- Site work happens in a worktree on branch `feature/verbs-trainer`, created from `origin/render`. Do not touch the uncommitted files in the main checkout. Copy the gitignored `.env` into the worktree and call the main checkout's `tools\bin\micromamba.exe` and `tools\env` by absolute path.
- Commits are allowed (owner, 2026-12-26). Stage files by name. Never push, or create a GitHub repository, without being asked.
- User-facing text is Russian, copied exactly where quoted.

## Review Focus

1. A sound that never loads (dead mobile connection): playback moves on after 8 s instead of hanging. → Task 4
2. Fast repeated taps on next or play/pause: one card plays, never two sounds at once. → Task 3
3. Turning negatives off while a negative card is playing: moves to the next visible card and keeps playing. → Task 3
4. Browser storage blocked inside the courses embed: defaults are used and the trainer still starts. → Task 5
5. The lesson tab's HTML inserted twice: one working trainer, not two playing together. → Task 6

---

### Task 1: Project and cards

**Files:**
- Create: `APP/package.json`, `tsconfig.json`, `vite.config.ts`, `.gitignore` (`node_modules`, `dist`), `src/domain/types.ts`, `src/domain/cards.ts`
- Test: `APP/tests/cards.test.ts`

**Interfaces:**
- Produces, in `types.ts`:

```ts
export type Mode = 'learn' | 'drill'
export type View = 'verbs' | 'participles'
export enum Tense { Present = 0, PasseCompose = 1, Imperative = 2, Imparfait = 3, Futur = 4, Participe = 5 }
export interface Card {
  id: number                 // position in the full list
  kind: 'infinitive' | 'form'
  fr: string; ru: string
  frSound: string | null; ruSound: string | null
  tense: Tense
  negative: boolean          // API type === 1
  shownInLearn: boolean      // API isShownOnDrill
}
export interface Settings { showNegative: boolean; translateInfinitives: boolean; thinkSeconds: 1 | 2 | 3 | 4 | 5 }
export interface ApiForm { form: string; translation: string | null; pollyUrl: string | null; trPollyUrl: string | null; isShownOnDrill: boolean; type: 0 | 1; tense: Tense }
export interface ApiVerb { verb: string; translation: string | null; pollyUrl: string | null; trPollyUrl: string | null; isShownOnDrill: boolean; type: 0 | 1; tense: Tense; forms: ApiForm[] }
export interface ApiPacket { id: number; lessonNumber: number; verbsCount: number | null; participesCount: number | null }
export interface ApiResponse { verbs: ApiVerb[]; packets: ApiPacket[]; errors: { message: string; code: number }[] }
```

- Produces, in `cards.ts`:
  - `toCards(verbs: ApiVerb[]): Card[]`: each verb, then its forms
  - `visibleCards(cards: Card[], mode: Mode, view: View, showNegative: boolean): Card[]`
  - `shuffled<T>(items: T[], random?: () => number): T[]`: Fisher-Yates, returns a copy
  - `loadMoreOptions(packets: ApiPacket[], lesson: number): { lessons: number; label: string }[]`

- [ ] **Step 1: Create the project.** `git init`, install the versions above. Scripts: `dev` = `vite`, `test` = `vitest run`, `typecheck` = `vue-tsc --noEmit`, `build` = `npm run typecheck && vite build`. Vitest environment: `jsdom`.
- [ ] **Step 2: Write the failing tests**

```ts
const f = (form: string, o = {}) => ({ form, translation: 'т', pollyUrl: 'f.mp3', trPollyUrl: 'r.mp3', isShownOnDrill: true, type: 0, tense: 0, ...o })
const v = (verb: string, forms: any[], o = {}) => ({ verb, translation: 'т', pollyUrl: 'v.mp3', trPollyUrl: 'vr.mp3', isShownOnDrill: true, type: 0, tense: 0, forms, ...o })
const names = (cards: Card[]) => cards.map(c => c.fr)
const cards = toCards([
  v('ÊTRE', [f('je suis'), f('elle est', { isShownOnDrill: false }), f('je ne suis pas', { type: 1 })]),
  v('FAIRE', [f('fait', { tense: 5 })], { tense: 5 }),
])

test('verb comes before its forms', () => {
  expect(names(cards)).toEqual(['ÊTRE', 'je suis', 'elle est', 'je ne suis pas', 'FAIRE', 'fait'])
  expect(cards.map(c => c.kind)).toEqual(['infinitive', 'form', 'form', 'form', 'infinitive', 'form'])
})
test('learn skips cards not shown on drill', () =>
  expect(names(visibleCards(cards, 'learn', 'verbs', true))).toEqual(['ÊTRE', 'je suis', 'je ne suis pas']))
test('drill includes them', () =>
  expect(names(visibleCards(cards, 'drill', 'verbs', true))).toContain('elle est'))
test('negatives can be hidden', () =>
  expect(names(visibleCards(cards, 'learn', 'verbs', false))).toEqual(['ÊTRE', 'je suis']))
test('participles are a separate set', () =>
  expect(names(visibleCards(cards, 'learn', 'participles', true))).toEqual(['FAIRE', 'fait']))
test('null translation becomes an empty string', () =>
  expect(toCards([v('X', [], { translation: null })])[0].ru).toBe(''))
test('shuffled keeps every item and leaves the input alone', () => {
  const input = [1, 2, 3, 4]
  expect(shuffled(input, () => 0).sort()).toEqual([1, 2, 3, 4])
  expect(input).toEqual([1, 2, 3, 4])
})
test('load-more options add up and skip lessons without verbs', () =>
  expect(loadMoreOptions([
    { id: 1, lessonNumber: 9, verbsCount: 2, participesCount: null },
    { id: 2, lessonNumber: 7, verbsCount: 3, participesCount: 1 },
  ], 10)).toEqual([
    { lessons: 1, label: 'одного урока (+2 глагола)' },
    { lessons: 3, label: 'трёх уроков (+5 глаголов, а также 1 причастие)' },
  ]))
```

- [ ] **Step 3: Run `npm test`.** Expected: FAIL, `cards.ts` not found.
- [ ] **Step 4: Implement `cards.ts`.** Options cover lessons `lesson - 1` to `lesson - 5`. Words for counts: одного, двух, трёх, четырёх, пяти. Plurals: глагол/глагола/глаголов, причастие/причастия/причастий.
- [ ] **Step 5: Run `npm test` and `npm run typecheck`.** Expected: PASS.
- [ ] **Step 6: Commit** `feat: project setup and card model`

### Task 2: What happens on each card

**Files:**
- Create: `APP/src/domain/steps.ts`
- Test: `APP/tests/steps.test.ts`

**Interfaces:**
- Consumes: `Card`, `Mode`, `View`, `Settings`, `Tense`
- Produces:

```ts
export type Step =
  | { kind: 'tense'; tense: Tense }
  | { kind: 'sound'; url: string | null }
  | { kind: 'wait'; ms: number }
  | { kind: 'reveal' }
export function cardSteps(deck: Card[], index: number, mode: Mode, view: View, settings: Settings): Step[]
```

- [ ] **Step 1: Write the failing tests.** Use a deck of `INF` (infinitive), `a`, `b` (forms), all Present, sounds `X.fr` / `X.ru`, settings `{ showNegative: true, translateInfinitives: true, thinkSeconds: 5 }`. Assert the full arrays:

| Test | Expected steps |
|---|---|
| learn, `INF` at 0 | sound INF.fr, wait 500, reveal, sound INF.ru, wait 1200 |
| learn, `INF`, `translateInfinitives: false` | sound INF.fr, wait 1200 |
| learn, `a` (next is a form) | sound a.fr, wait 500 |
| learn, last form (next wraps to `INF`) | sound b.fr, wait 1200 |
| drill, `a` | sound a.ru, wait 5000, reveal, sound a.fr, wait 1000 |
| drill, `a`, `thinkSeconds: 2` | second step is wait 2000 |
| drill, `INF` | last step is wait 1200 |
| participles learn, any card | sound fr, reveal, sound ru, wait 500 |
| participles drill, any card | sound ru, wait 5000, reveal, sound fr, wait 1000 |
| learn, first card, all cards Imparfait | starts with tense Imparfait, wait 1000 |
| learn, first card, Present and Futur mixed | starts with tense Present, wait 1000 |
| learn, card whose previous card has another tense | starts with its tense, wait 1000 |
| drill or participles, tense changes | no `tense` step |

- [ ] **Step 2: Run `npm test`.** Expected: FAIL, `steps.ts` not found.
- [ ] **Step 3: Implement `cardSteps`.** "Next" is `deck[(index + 1) % deck.length]`. Zero waits are left out.
- [ ] **Step 4: Run `npm test`.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: card playback steps`

### Task 3: Player

**Files:**
- Create: `APP/src/player/player.ts`
- Test: `APP/tests/player.test.ts`, with a `FakeAudio` whose `play` promises the test resolves by hand

**Interfaces:**
- Consumes: `cardSteps`, `visibleCards`, `shuffled`
- Produces:

```ts
export type PlayResult = 'ended' | 'failed' | 'stopped' | 'blocked'
export interface AudioOutput { play(url: string): Promise<PlayResult>; stop(): void; preload(urls: string[]): void }
export interface PlayerState {
  playing: boolean; mode: Mode; view: View
  index: number; total: number; card: Card | null; revealed: boolean
  hasParticiples: boolean
}
export class TrainerPlayer {
  constructor(audio: AudioOutput, tenseSounds: Partial<Record<Tense, string>>, settings: Settings, random?: () => number)
  readonly state: PlayerState
  subscribe(listener: (state: PlayerState) => void): () => void
  load(cards: Card[]): void          // resets to learn / verbs / first card, paused; participles view if there are only participles
  play(): void; pause(): void; toggle(): void
  next(): void; previous(): void
  setMode(mode: Mode): void; setView(view: View): void   // both pause and go to the first card
  setSettings(settings: Settings): void
  destroy(): void
}
export const MISSING_SOUND_MS = 1500
```

- [ ] **Step 1: Write the failing tests** (`vi.useFakeTimers()`):
  - `plays through a card and moves to the next`: after the last wait, `index` is 1 and the second card's sound was requested
  - `pause stops the sound at once`: `audio.stop` called, `playing` false; advancing 60 s plays nothing more
  - `resume replays the current card`: the same URL is requested again, `revealed` is false
  - `next while playing starts the next card`, `next while paused shows it silently`
  - `next skips hidden negatives`
  - `next wraps to the first card`, `previous stays on the first card`
  - `five quick next calls leave one sound playing`: 5 calls while playing, then only the last requested sound was not stopped, and finishing it advances by one card
  - `play then pause then play within one wait does not double up`: exactly one sound request after the second play
  - `drill reshuffles on each pass`: `random` is called again after wrapping
  - `hiding negatives during a negative card moves to the next visible card and keeps playing`
  - `changing settings on a visible card keeps that card`
  - `missing sound shows the text for 1500 ms`: for `url: null` and for a `'failed'` result
  - `a failed tense announcement is skipped without the 1500 ms delay`
  - `blocked playback pauses`: result `'blocked'` gives `playing` false
  - `empty deck`: `card` null, `total` 0, and `play()` does nothing
  - `destroy stops everything`
- [ ] **Step 2: Run `npm test`.** Expected: FAIL, `player.ts` not found.
- [ ] **Step 3: Implement `TrainerPlayer`.** Every play, pause and move increments a run number; after each awaited step, a run whose number is stale returns without touching state. Drill keeps one shuffled order of all cards and filters it, so changing a setting does not reshuffle. Preload the next card's sounds when a card starts.
- [ ] **Step 4: Run `npm test`.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: trainer player`

### Task 4: Browser audio and lock screen

**Files:**
- Create: `APP/src/player/htmlAudio.ts`, `APP/src/player/mediaSession.ts`
- Test: `APP/tests/htmlAudio.test.ts`, `APP/tests/mediaSession.test.ts`

**Interfaces:**
- Consumes: `AudioOutput`, `PlayResult`, `TrainerPlayer`
- Produces: `class HtmlAudioOutput implements AudioOutput { constructor(element?: HTMLAudioElement) }`, `LOAD_TIMEOUT_MS = 8000`, `connectMediaSession(player: TrainerPlayer): () => void`

- [ ] **Step 1: Write the failing tests.** With a stub audio element: `ended` event gives `'ended'`; `error` event gives `'failed'`; `stop()` pauses the element and gives `'stopped'`; `play()` rejecting with `NotAllowedError` gives `'blocked'`; any other rejection gives `'failed'`; no `playing` event within 8000 ms gives `'failed'`; a long sound that started in time is not cut off; the same element is reused for every sound. For the media session: no error when `navigator.mediaSession` is missing; the four handlers (`play`, `pause`, `previoustrack`, `nexttrack`) call the player; the title in drill is the Russian prompt until `revealed`, so the answer is not given away.
- [ ] **Step 2: Run `npm test`.** Expected: FAIL, modules not found.
- [ ] **Step 3: Implement both.** One reused element matters on iPhone: only an element first played from a tap may play later on its own. Preload with separate `new Audio()` objects, `preload = 'auto'`.
- [ ] **Step 4: Run `npm test`.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: browser audio and lock-screen controls`

### Task 5: Settings and loading

**Files:**
- Create: `APP/src/config.ts`, `APP/src/settings.ts`, `APP/src/api.ts`
- Test: `APP/tests/config.test.ts`, `APP/tests/settings.test.ts`, `APP/tests/api.test.ts`

**Interfaces:**
- Produces:

```ts
export interface TrainerConfig {
  packetId: number | null; lessonNumber: number | null
  allowMore: boolean; myVerbsUrl: string; apiBase: string
  defaults: Settings; tenseSounds: Partial<Record<Tense, string>>
  inlineData: ApiResponse | null
}
export function readConfig(root: HTMLElement): TrainerConfig
export function loadSettings(defaults: Settings): Settings
export function saveSettings(settings: Settings): void
export function fetchVerbs(config: TrainerConfig, moreLessons?: number): Promise<ApiResponse>
```

- Attributes read by `readConfig`, which Task 8's template must write: `data-packet-id`, `data-lesson-number`, `data-allow-more`, `data-show-negative`, `data-translate-infinitives`, `data-my-verbs-url`, `data-api-base`, `data-tense-sounds` (JSON, tense number to URL). Inline cards come from a child `<script type="application/json" class="verbs-trainer-data">`.

- [ ] **Step 1: Write the failing tests:**
  - config: booleans accept `true` and `True` (Django prints both); an empty `data-packet-id` gives `null`; inline JSON is parsed; a missing `data-tense-sounds` gives `{}`
  - settings: saved values return after a reload; key is `verbsTrainer.settings.v1`; broken JSON, `thinkSeconds: 9`, and `localStorage` that throws each fall back to the defaults without an error
  - api: `fetchVerbs(config)` requests `/dictionary/verbs/20/`, with 3 extra lessons `/dictionary/verbs/20/3/`, both with the trailing slash; with inline data it makes no request; a 404, a 500 and a network failure all reject
- [ ] **Step 2: Run `npm test`.** Expected: FAIL, modules not found.
- [ ] **Step 3: Implement the three files.** Default `thinkSeconds` is 5.
- [ ] **Step 4: Run `npm test`.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: configuration, saved settings and loading`

### Task 6: Screen

**Files:**
- Create: `APP/src/App.vue`, `src/components/ModeSwitch.vue`, `src/components/TrainerCard.vue`, `src/components/PlayerControls.vue`, `src/components/SettingsPanel.vue`, `src/components/LoadMore.vue`, `src/styles.css`, `src/main.ts`, `index.html` (development page), `src/assets/` (icons `play`, `pause`, `previous`, `next` and `ProximaNova-Bold.woff`, copied from `dictionary/src/assets`)
- Test: `APP/tests/app.test.ts`

**Interfaces:**
- Consumes: everything above
- Produces: `mountAll(doc?: Document): void` in `main.ts`, run when the script loads. It mounts every `.verbs-trainer` that has no `data-mounted`, then sets that attribute. Before mounting, it unmounts apps whose element has left the page.

```text
     Запоминаем  ( ⇄ )  Отрабатываем
  [ Учим глаголы ]  [ Учим причастия ]     only with participles
 ╭──────────────────────────────────────╮
 │  Indicatif Présent            3 из 16 │
 │                je suis                │
 │                  ( ▶ )                │
 │                 я есть                │
 ╰──────────────────────────────────────╯
 ▓▓▓▓▓░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░
 [ ‹ ]                              [ › ]
 Настройки: отрицания · перевод · пауза
```

- [ ] **Step 1: Write the failing tests** with `@vue/test-utils` and a fake `AudioOutput`:
  - the first card shows `ÊTRE`, `Indicatif Présent` and `1 из 16`
  - in drill the Russian shows first, and the French is not anywhere in the page until revealed
  - «Учим причастия» appears only when there are participles
  - «Показывать отрицания», «Показывать перевод инфинитивов» (learn only) and the 1-5 s select (drill only) change the player's settings and are saved; the first two are hidden for participles
  - a failed load shows «Не удалось загрузить глаголы.» and «Повторить», which loads again
  - no verbs shows «Нет глаголов для изучения.»; a set emptied by the filter shows «Все карточки скрыты настройками.»
  - «Добавить глаголы из:» appears only with `allowMore`, and choosing 1 lesson reloads with that lesson
  - Space toggles and the arrows move; Space on a focused button triggers one toggle, not two; keys pressed in a `select` are ignored
  - play, previous and next have `aria-label`s («Слушать» / «Пауза», «Назад», «Вперёд»)
  - `mountAll` twice on the same HTML creates one app; when the HTML is replaced, the old app's audio is stopped
- [ ] **Step 2: Run `npm test`.** Expected: FAIL.
- [ ] **Step 3: Implement the components.** Colours as CSS variables on `.verbs-trainer`: accent `#1972bc`, card `#e3f4fc`, text `#4d4d4d`, muted `#808080`, track `#f2f2f2`; card radius 45px, 28px below 576px; minimum tap target 44px. Under `body.theme-dark`: card `#2d2d2d`, text `#e0e0e0`, track `#444`, links `#8ab4f8`. Long phrases wrap and never overflow at 320px. Respect `prefers-reduced-motion`.
- [ ] **Step 4: Set up the development page.** `index.html` uses packet 20, lesson 20; `vite.config.ts` proxies `/dictionary` to `https://www.le-francais.ru`.
- [ ] **Step 5: Run `npm test` and `npm run typecheck`.** Expected: PASS.
- [ ] **Step 6: Look at it.** Run `npm run dev` and check 320, 768 and 1280 px, light and dark, in a real browser. Expected: real verbs load and play, with no console errors.
- [ ] **Step 7: Commit** `feat: trainer screen`

### Task 7: Production build

**Files:**
- Modify: `APP/vite.config.ts`
- Create: `APP/README.md` (develop, test, build, how a page mounts the trainer)
- Test: `APP/tests/build.test.ts`

**Interfaces:**
- Produces: `npm run build` writes `dist/verbs-trainer.js`, `dist/verbs-trainer.css`, the source map and the font

- [ ] **Step 1: Write the failing test.** It runs the Vite build into a temporary folder, then asserts: both files exist under those exact names; the script is a plain script with no `import` or `export`; the CSS refers to the font by a relative path; run in jsdom against the mount element with inline data, the script shows the first verb.
- [ ] **Step 2: Run `npm test`.** Expected: FAIL, the files are missing.
- [ ] **Step 3: Configure the build.** Entry `src/main.ts`, IIFE output, `base: './'`, one JS and one CSS file with no hash in the name, source map on, target `safari13`.
- [ ] **Step 4: Run `npm test` and `npm run build`.** Expected: PASS, and `dist` holds the four files.
- [ ] **Step 5: Check the built files in a real browser**, with live verbs. Expected: play, pause, previous, next, both modes and settings work, with no console errors.
- [ ] **Step 6: Write the README and commit** `feat: production build` and `docs: README`

### Task 8 (deferred): Ship it into the site

**Files:**
- Create: `APP/scripts/export.mjs`
- Create in SITE: `le_francais_dictionary/static/verbs_trainer/` (built files), `le_francais_dictionary/templates/dictionary/verbs_trainer.html`, `le_francais_dictionary/templates/dictionary/verbs_trainer_legacy.html`
- Modify in SITE: `templates/dictionary/verbs_tab.html`, `templates/dictionary/verbs_app_standalone.html`, `views.py` (`start_app_verbs`) in `le_francais_dictionary/`; `le_francais/context_processors.py`; `le_francais/settings/base.py`; `AGENTS.md`
- Test: `SITE/le_francais_dictionary/tests/test_verbs_trainer.py`

**Interfaces:**
- Consumes: the attributes listed in Task 5
- Produces: `npm run export -- <SITE path>`, setting `VERBS_TRAINER_LEGACY`, context variable `verbs_trainer_legacy`

- [ ] **Step 1: Write the export script.** `export.mjs` builds, then replaces the contents of `<SITE>/le_francais_dictionary/static/verbs_trainer/`. It stops with an error if `<SITE>/manage.py` is missing.
- [ ] **Step 2: Create the site worktree** as described in Global Constraints and run the export into it. Expected: JS, CSS, map and font are present, and the CSS refers to the font by a relative path.
- [ ] **Step 3: Write the failing Django tests.** Class decorated with `@override_settings(STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')`:
  - `test_selected_verbs_page_mounts_trainer`: GET `dictionary:app_verbs` with `v=<relation pk>` contains `class="verbs-trainer"` and `verbs_trainer/verbs-trainer.js`, and not `id="flashcard-app"`
  - `test_inline_data_survives_special_characters`: with the translation `` `"</script>\ `` the JSON taken from `verbs-trainer-data` parses and returns that exact text
  - `test_iframe_page_mounts_trainer`: `iframe=True` contains the mount element and `size_sender.js`
  - `test_no_verbs_selected_still_renders`: no `v` gives status 200
  - `test_selected_verbs_follow_lesson_order`: relations created in reverse come back sorted by `packet__lesson__lesson_number`, then `order`, then `pk`
  - `test_lesson_tab_has_packet_and_lesson`: `render_to_string('dictionary/verbs_tab.html', ...)` with the context from `home/views.py` contains `data-packet-id`, `data-lesson-number` and `data-allow-more="true"`
  - `test_legacy_switch`: with `VERBS_TRAINER_LEGACY=True` the page contains `id="flashcard-app"` and `verbs.min.js`, and not `class="verbs-trainer"`
- [ ] **Step 4: Start PostgreSQL if `pg_isready` fails, then run** `manage.py test le_francais_dictionary.tests.test_verbs_trainer`. Expected: FAIL, the mount element is missing.
- [ ] **Step 5: Change the site.**
  - Move the old trainer's stylesheet link, markup and scripts from `verbs_tab.html` to `verbs_trainer_legacy.html`, unchanged. The hint, «Советы» and their script stay. `verbs_tab.html` includes one or the other by `verbs_trainer_legacy`.
  - `VERBS_TRAINER_LEGACY` reads the environment the same way as `FORUM_EDITOR_LEGACY`. Add and register a matching context processor.
  - `start_app_verbs` keeps `data` for the old trainer and adds `trainer_data`: the same JSON with `<`, `>`, `&`, U+2028 and U+2029 written as `\uXXXX`, marked safe. Django 1.11 has no `json_script`.
  - The `verbs_data` script in `verbs_app_standalone.html` is output only for the old trainer.
  - `data-tense-sounds` uses `{% static %}` for tenses 0 to 4: `indicatif_present`, `passe_compose`, `impératif_présent`, `imparfait`, `futur_simple`.
- [ ] **Step 6: Run the new tests, then `manage.py test le_francais_dictionary`.** Expected: the new tests pass, and nothing fails that did not fail before the change. Record the result from before the change first.
- [ ] **Step 7: Add the trainer to `AGENTS.md`**: where the source lives, `npm run export`, never edit the built files by hand, and how to switch back.
- [ ] **Step 8: Commit** in both repositories: `feat: export build to the site` and `feat(verbs): use the standalone verb trainer`

### Task 9 (deferred): Check it on the site

**Files:**
- Modify: `APP/README.md` (add export and switching back)

- [ ] **Step 1: Run the site from the worktree** and open a lesson with verbs, a selection from «Мои глаголы», and `/dictionary/app/verbs-iframe/20/`. In each: play two cards, pause, resume, previous, next, change mode. Expected: all work, with no console errors.
- [ ] **Step 2: On a lesson page, use the flashcards and the verbs together.** Expected: both work, and the page's other styles are unchanged.
- [ ] **Step 3: Check the embed.** Put `/dictionary/app/verbs-iframe/20/` in a test page, confirm the height messages arrive, and confirm that adding `theme-dark` to `body` restyles the trainer.
- [ ] **Step 4: Run once with `VERBS_TRAINER_LEGACY=True`.** Expected: the old trainer appears and plays in all three places.
- [ ] **Step 5: The owner checks on an iPhone**, in Safari: ten cards in a row without touching the screen, pause, the lock screen, and the courses embed. This decides whether the new trainer can go live by default. If it fails, set `VERBS_TRAINER_LEGACY=True` before deploying.
- [ ] **Step 6: Run every test once more** in both projects, update the README, and commit `docs: export and rollback`
