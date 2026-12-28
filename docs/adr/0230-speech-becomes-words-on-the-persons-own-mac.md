---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), architect (shape)
related: 0162, 0180, 0193, 0214
---

# 0230: Speech becomes words on the person's own Mac

## Context and Problem Statement

People want to say a message to a Heinzel instead of typing it, in the browser, on the phone and in the apps, in German
or English. Browsers offer a recognition of their own, but some send the sound to a company. What turns speech into
words without a recording leaving the person's own devices?

## Decision Drivers

- No recording, and no text made of it, goes to a company or stays anywhere.
- It works in every browser and in today's apps, without a new permission and without a large download.
- Nobody chooses a language.

## Considered Options

- The browser's own recognition.
- The recognition of macOS (`SpeechTranscriber`, macOS 26), run by hz on the Mac it lives on.
- The same recognition on the iPhone or iPad itself, in the app.
- An open model that hz brings along, such as Whisper large-v3-turbo (574 MB).

## Decision Outcome

Chosen: the recognition of macOS, run by hz, for the browser and the apps alike.

1. **A microphone beside Send.** Press, speak, press again: the words stand in the field at the caret, and nothing is
   sent before the person sends it. Escape throws the recording away. After two minutes it stops by itself. In a narrow
   field the microphone has Send's place while there is nothing to send, and is in the plus menu after that.
2. **The page records, hz listens.** The page makes 16 kHz sound with one channel of it and sends it to its own hz over
   the signed-in connection. A small program, `heinzel-hearing`, gets it through a pipe and gives the words back. The
   sound is never a file, and neither sound nor words go into a log. The program has no network and can't write a file.
3. **German and English side by side.** The recognition needs to be told the language, so hz tries those of the two
   that are on the Mac and keeps the one that is more certain and reads more like its language.
4. **A language that is missing is offered, never fetched unasked.** Somebody who reads German gets the question at the
   first press, and so does somebody whose words came out too uncertain for the language that is there. A button has
   macOS get it from Apple, with how far it is and a way out; the recording waits for it. macOS keeps the language and
   doesn't say beforehand how large it is.
5. **Only where it works.** Without macOS 26, without a microphone in the browser or without https the page shows no
   microphone and says nothing.
6. **Only the person.** No agent can call it. A request is at most as large as two minutes of sound, two recordings are
   worked on at once, and the program ends after a minute at the latest.

It is on for everybody; the switch `heinzel_voice` in Settings turns it off (28 December 2026).

### Consequences

- Good, because no model is in the package and the iPhone and iPad need no new app.
- Good, because Apple says that this recognition
  [doesn't send the voice to its servers](https://developer.apple.com/documentation/speech/asking-permission-to-use-speech-recognition).
- Bad, because hz on Linux or an older Mac has no microphone.
- Bad, because the words come only after the second press, not while one speaks.

### Confirmation

`tests/unit/modules/heinzel_hearing_test.py` holds that sound and words are kept nowhere, the limits, the choice of the
language and that nothing is fetched unasked; `tests/unit/gates/hearing_test.py` holds point 6.
`web/src/chat/voice/voice.test.tsx` holds what the person sees.

## More Information

Left for later: words while one speaks, sending by voice alone, answers read aloud, and the recognition on the iPhone and iPad
themselves, which needs a new app.
