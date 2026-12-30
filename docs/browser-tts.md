# Stage 9.4 — device-local text-to-speech

Yomu reads original text with the browser's Web Speech API (`speechSynthesis`).
It does not generate audio on the backend, upload speech requests to Yomu, or
send text to a remote voice through this feature.

## Interface

- Reader: click a word, then «Озвучить слово» or «Озвучить предложение».
  The latter uses the existing sentence boundaries, without requesting a
  translation. The translation panel can read its selected source text
  («Озвучить оригинал»); changing the target language does not change the
  language of pronunciation.
- Vocabulary: read a saved word or the original context associated with a
  saved meaning.
- Study: read the original word and saved context before or after revealing
  the answer. Speaking neither reveals nor rates the card.
- «Озвучивание» in the navigation: choose a local voice for Japanese,
  Korean, English and Russian; set a shared rate from 0.5× to 1.5×; test
  each available language. Preferences live in this browser's localStorage,
  not the account or database.

The playback button stops its own utterance on a second click. Starting
another utterance cancels the previous one. Changing the selected occurrence,
closing its panel, changing the target/card, submitting a review or leaving
the relevant page stops associated playback. No audio plays automatically.

## Design and limitations

`frontend/src/tts/speech.ts` defines a provider interface, validates settings,
chooses a voice by language and manages one active utterance per authenticated
app shell. `browser.ts` implements it with the native API and admits only
voices with `localService === true`. `SpeechUi.tsx` binds playback ownership
to the component lifecycle. If a preference becomes unavailable, a local
voice of the same language is chosen, or an explanatory message is displayed.
A remote, unknown-locality or wrong-language voice is never a fallback.

For a Japanese word, an exact-form kana reading can be more reliable than an
isolated kanji. For a saved dictionary lemma, the inflected surface's reading
is not used when the forms differ. Korean uses original Hangul, not romanized
or Cyrillic transliteration. Sentences use original text so the engine can
interpret its context. This is a pronunciation aid, not a guarantee of
correct accent, intonation, readings of names, or natural prosody.

Actual local voices and quality depend on browser/OS. Some systems expose only
remote voices or no voices. Install a supported local language voice in the
OS, then refresh the list or reload the browser. At most 1000 Unicode code
points are accepted in one utterance; use shorter selections for longer
passages. No audio files are created, downloaded, cached, or synced. No new
backend service, dependency, DB migration, .env option, or model weights are
needed. The Web Speech API is not a guarantee of OS-level privacy beyond the
browser's localService indicator. A future alternative neural provider would
require separate quality, license, privacy and resource evaluation.

References:
[SpeechSynthesis](https://developer.mozilla.org/en-US/docs/Web/API/SpeechSynthesis),
[SpeechSynthesisVoice.localService](https://developer.mozilla.org/en-US/docs/Web/API/SpeechSynthesisVoice/localService).

## Check

From the repository root, with the other services already running:

```powershell
docker compose up -d --build web
```

Open Yomu in the usual browser. In «Озвучивание», check the available voices
and test each language. Select a different Japanese voice and speed, reload,
and check that both preferences remain. In a Japanese book, speak a word,
its sentence, and the original text of a translation; switch words while
playing. Check a saved Korean word and its context; in «Повторение» check
that speaking does not reveal the answer and that rating stops playback.
If a local voice is missing, verify that an explanatory message appears and
that a voice of another language is not substituted.

Frontend verification:

```sh
cd frontend
npm install
npm run typecheck
npm test
npm run build
# Optional real-browser UI tests with mocked speech API and backend:
npm install --no-save --package-lock=false playwright
npx playwright install chromium
node tests/tts.browser.cjs
npm run test:browser
node tests/study.browser.cjs
```

The automated tests exercise voice filtering, playback text, settings,
cancellation and UI state with synthetic speech voices, not actual audio or
native speaker perception. Manual listening on the target browser/OS is
necessary before treating pronunciation quality as verified.

## Deferred roadmap improvement

After the core roadmap, evaluate a separate neural/server TTS provider for
consistent pronunciation across devices, verify commercial-use model/data
licenses and resource costs, then design opt-in provider selection and
audio caching. Do not silently use cloud voices. No new model is introduced
by stage 9.5; mobile listening checks on actual Android/iOS remain open.
