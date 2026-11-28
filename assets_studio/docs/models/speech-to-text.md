# Speech to text

<!-- markdownlint-disable MD013 -->

## Qwen3-ASR 1.7B with Qwen3-ForcedAligner 0.6B

Added November 27, 2026 as the studio's first speech recogniser (`qwen3_asr`),
for transcripts with word timings: dubbing, subtitles, the `voice_text` of a
voice sample for cloning.

| | |
| --- | --- |
| License | Apache-2.0 |
| Revisions | ASR `7278e1e70fe2`, aligner `c7cbfc2048c4` |
| Weights | 4.7 GB + 1.8 GB |
| GPU memory | 5.6 GB for both models, 6.5–6.8 GB at peak |
| Speed | ~8× real time (23.5 minutes in 177 s with word timings) |
| Languages | 30 and 22 Chinese dialects; word timings trained on 11 |

### Why this model

- Qwen reports Qwen3-ASR 1.7B ahead of the open recognisers it compared,
  Whisper large-v3 among them; the aligner is their own and covers Russian
  and English.
- Qwen's newer speech models, the Qwen-Audio 3.0 and 3.1 families (TTS,
  TTS-Next, ASR, ASR-Next, Realtime; July–September 2026), are served only
  through Alibaba Cloud: no weights are published on Hugging Face (checked
  November 27, 2026), so they cannot run in the studio. Qwen's open speech
  models remain Qwen3-TTS and Qwen3-ASR (January 2026).

### Integration findings

- Upstream decodes up to 32 pieces of a recording at once and cuts pieces of
  up to 20 minutes (3 with timings). With both models resident on an 8 GB
  GPU, these ran out of memory: the two pieces of a 4-minute recording at
  once, and one piece at a time of a 23-minute recording (3 minutes with
  timings, 20 without). The server sets 2-minute pieces (90 s with timings),
  decoded one at a time, and the expandable-segments allocator.
- The aligner works on the transcript without punctuation; the server maps
  its words back onto the transcript so that each SRT cue keeps its commas,
  stops and quotes.
- A word after music or silence starts, in the aligner's timings, where the
  speech before it ended: a 7 s intro gave `Why` 0.0–7.1 s, and in a
  recording looped five times the first word of a loop lasted up to 22 s.
  The ends are right, so a client takes long words' starts from their ends
  (`dubbing` does this).
- Language detection needs context. Ten Qwen3-TTS lines in Russian, 2–7 s
  each, sent one by one with `auto`: five were taken for Czech or Malay and
  written in Latin letters; with `ru` given, two of them were still garbled.
  The same ten joined into one 56 s recording with 1 s silences and `ru`: all
  ten at most 13% of characters off, most exact. Short clips go together, with
  the language set.
