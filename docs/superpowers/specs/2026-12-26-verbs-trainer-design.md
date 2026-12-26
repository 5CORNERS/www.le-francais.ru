# Verb Trainer as a Standalone App - Design

**Date:** 2026-12-26
**Status:** Design approved in conversation on 2026-12-26
**Repositories:** new `verbs-trainer`; `le-francais` (base `render`)

## 1. Why

The verb trainer is an 800-line script (`verbs.js`) plus markup inside a Django template. It has no tests and is hard to change safely. It should feel as polished as the flashcards and be safe to change.

**Goals**
- The same hands-free exercise, rebuilt as its own project.
- All three entry points keep working: the lesson's «Глаголы» tab, the page launched from «Мои глаголы», and the embedded version on the courses site.
- Playback behaves predictably, and that is covered by automated tests.

**Non-goals**
- Saving progress, spaced repetition, or asking students to mark answers.
- Changing the «Мои глаголы» table, the verb data, or how audio is generated.
- Changing the flashcards app. Its unfinished verbs mode stays as it is.

**This has failed if** a student must touch the screen between cards, or if one of the three entry points loses the trainer.

## 2. Approaches considered

| Option | Trade-off |
|---|---|
| **A. New project, built files shipped into the site (chosen)** | A second project to maintain, but current tools, tests, and the same way of plugging in as the flashcards |
| B. Finish the verbs mode in the flashcards app | Reuses its look, but builds on unsupported Vue 2 tooling, and that mode is a copy of the word cards that fails on loading |
| C. Clean up the script inside the site | Least setup, but it is not a separate app and stays hard to test |

The owner approved A, with the exercise unchanged and no saved progress, on 2026-12-26.

## 3. The exercise

**Two modes**
- **«Запоминаем»:** plays cards in order, in French. Infinitives also get their Russian translation when that setting is on. Cards marked as not shown on drill are skipped, as today.
- **«Отрабатываем»:** plays shuffled cards. Shows and says the Russian, waits, then shows and says the French. Reshuffles on each pass.

**Participles** are a separate set, offered only when the verbs include them («Учим глаголы» / «Учим причастия»). Their translation is always given.

**Tense announcements** play in «Запоминаем» when the tense changes, and before the first card unless every card is Indicatif Présent. There are none for participles.

**Timings, unchanged**

| Moment | Delay |
|---|---|
| After a tense announcement | 1 s |
| Before an infinitive's translation («Запоминаем») | 0.5 s |
| Before the answer («Отрабатываем») | 1-5 s, chosen by the student, default 5 |
| After a card, when it or the next one is an infinitive | 1.2 s |
| After any other card | 0.5 s in «Запоминаем», 1 s in «Отрабатываем» |
| After a participle card | 0.5 s in «Запоминаем», 1 s in «Отрабатываем» |

**Adding verbs from earlier lessons** stays on the lesson tab only, for up to five lessons back.

## 4. What changes for students

- **Pause** stops the sound at once. Resuming replays the current card from the start.
- **Previous and next** both work, playing or paused, and never land on a hidden card. Next wraps from the last card to the first; previous stops at the first card.
- **Keyboard:** Space plays and pauses, the arrows move between cards, while focus is inside the trainer. Lock-screen buttons work where the browser supports them.
- **Card:** the verb or form, its tense, its position («3 из 16») and a progress bar.
- **Settings** are remembered on the device: negatives, infinitive translations, pause length.
- **Look:** the flashcards' card, colours and buttons, designed for phones first. It follows the courses site's dark theme.
- **Missing audio:** the text stays up for 1.5 s, then playback moves on. A sound that has not started within 8 s counts as missing.
- **Failed load:** a message with a «Повторить» button. An empty set shows a message instead of breaking.
- **«Устранение неполадок»** is left out. If iPhone testing shows it is still needed, the switch stays on the old trainer until that is solved.

## 5. How it plugs into the site

- The build produces `verbs-trainer.js` and `verbs-trainer.css`, copied to `le_francais_dictionary/static/verbs_trainer/` and committed there.
- The template provides `<div class="verbs-trainer">` with its settings in `data-` attributes. It does not reuse `#dict-app`, which the flashcards also use on lesson pages.
- The lesson tab loads cards from the existing `/dictionary/verbs/` addresses. The other two entry points put the cards in the page, as today, but escaped safely: today a backtick or quote in a translation can break the page.
- The hint above the trainer and «Советы» below it stay in the template, unchanged.
- Verbs launched by selection or by the courses site play in lesson order. Today their order is not defined.
- `VERBS_TRAINER_LEGACY=True` on the server brings back the old trainer. The old files are removed later, as a separate task.

## 6. Constraints

- Vue 3, TypeScript, Vite. Browsers from Safari 13 up.
- Django code stays Python 3.7 and Django 1.11 compatible.
- Asset addresses in templates use `{% static %}`, without `?v=`.
- The courses embed reports its height and receives its theme through existing scripts, which stay as they are.

## 7. Left to the builder

Component layout, exact spacing, and wording not quoted here, in keeping with the flashcards.

## 8. Decisions made while writing this up

These were not discussed, and are easy to change: the project name `verbs-trainer`; resume replays the current card; previous stops at the first card; the 1.5 s and 8 s limits for missing audio; lesson order for selected verbs; the server switch name.
