# Qwen3-ASR: speech to text

Qwen3-ASR 1.7B by Alibaba's Qwen team writes down speech in 30 languages and
22 Chinese dialects, Russian and English among them, and names the language
it heard. Qwen3-ForcedAligner 0.6B, published with it, finds when each word
was said. The studio lists the server under Text.

```sh
just setup     # the environment
just download  # weights, ~6.5 GB for both models
just doctor
just serve     # http://127.0.0.1:9151
just test      # no GPU or weights needed
```

## The task

`audio-to-text`: the `audio` input (WAV, FLAC, OGG or MP3, up to 4 hours)
becomes `text/plain`.

- `language`: `auto` (default) or one of the 30; given, the model writes
  only text in it.
- `timestamps`: the result is SubRip (SRT) instead of plain text, one cue per
  word with the transcript's punctuation (`"Don’t` stays one cue, `U.S.` one
  more). The aligner was trained on 11 languages: Russian, English, German,
  French, Spanish, Italian, Portuguese, Japanese, Korean, Chinese and
  Cantonese; in Chinese and Japanese a cue is a character. The result's
  metadata says whether the heard language is one of them.
- The optional prompt is context for the recogniser: names, terms, the
  subject.

Recognition is greedy, so a job makes one result and every seed gives the
same text.

## How it runs

- Both models stay on the GPU in bfloat16, about 5.6 GB, with PyTorch's
  scaled-dot-product attention. The calls are those of Qwen's `qwen-asr`
  package, which wants gradio for its web demo only; the environment leaves
  it out.
- Upstream cuts a recording at quiet points into pieces of up to 20 minutes
  (3 minutes with timings) and decodes up to 32 at once. On an 8 GB GPU two
  pieces at once ran out of memory, and so did a single 3-minute piece of a
  23-minute recording, so the server sets pieces of 2 minutes (90 s with
  timings) and decodes one at a time.
- Weights come from the Hugging Face cache at pinned revisions and download
  on the first start when they are missing.

## Measured

On an 8 GB RTX 3070 Laptop GPU, English narration over music:

| Recording | Timings | Time | Peak GPU memory |
| --- | --- | --- | --- |
| 3 min 54 s | yes | 30 s | 6.5 GB |
| 23 min 27 s | yes | 177 s | 6.5 GB |
| 23 min 27 s | no | 172 s | 6.8 GB |

Loading both models from the cache takes 10 to 25 s. A word after music or
silence starts, in the aligner's timings, where the speech before it ended
(up to 22 s early); its end is right.

License: Apache-2.0, both checkpoints and the `qwen-asr` package.
