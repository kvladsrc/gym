# Text to text (LLM)

## Outcome

`model_servers/llm` (llama.cpp b11312 + GGUF), two models as two servers:

- **Gemma 4 12B, Q8_0**: default (`just gemma`, port 9106).
- **Qwen3.8 27B, UD-Q4_K_M**: richer, slower (`just qwen`, port 9107).
- **Hy-MT3 7B, Q6_K**: translation, entirely on the GPU (`just translator`,
  port 9153); added 2026-11-28, see [Translation](#translation-hy-mt3-7b).

Both passed contract checks 10/10 without warnings (prompt caching disabled,
so identical seeds repeat responses byte for byte).

## Candidates (official releases as of 2026-10-01)

Hugging Face popularity lists contain many repacks (“uncensored”, distilled);
only author-published models were considered.

| Model | Selection rationale |
| --- | --- |
| Gemma 4 12B (Google, May 2026) | Selected: Q8 nearly lossless, 6.6 GB on GPU |
| Qwen3.8 27B (Alibaba, August 2026) | Selected: latest dense model, 16.5 GB in Q4 |
| Qwen3.6 35B-A3B (MoE) | Untested: 22 GB in Q4, barely fits free RAM |
| GLM-5.3-Flash | 321B parameters: far beyond 8 GB of VRAM and 30 GB of RAM |
| Gemma 4 26B-A4B, 31B | Untested; dense 31B is slower than Qwen3.8 27B |

## Runtime

llama.cpp publishes prebuilt Linux CUDA 12.8 binaries; no compiler is needed,
and driver 595 supports them. The build is pinned with GitHub checksums.
llama.cpp assigns layers itself (`--fit`).

| | Gemma 4 12B Q8 | Qwen3.8 27B Q4 |
| --- | --- | --- |
| Load time | 18 s | 21 s |
| VRAM | 6.6 GB | 6.3 GB |
| Free RAM while running | ≥19 GB | ≥17 GB |
| Speed | 4.8–5.4 tokens/s | 3.1–3.5 tokens/s |

## Comparison (seeds 7 and 11)

Seven tasks: tavern names, blacksmith line, item description, shortening text,
side quest, branching dialogue and pause menu. Texts are in the session log.
Findings:

- **Gemma 4 12B**: fluent and consistent but simpler; omitted “Resume” in the
  pause menu. One token corruption (“в егонутри”, a malformed Russian phrase).
- **Qwen3.8 27B**: more vivid place names and merchant characterization, with
  imagery such as “unpleasantly warm, as though the breath of a sleeping beast
  had frozen within it”. But Q4 makes Russian gender/government errors:
  “Костяной Гнезд”, “управляет топь”, “густой от спора”.

Repeated with model-card sampling (temperature 1.0, top_k 64 for Gemma and 20
for Qwen, min_p 0); the first run used temperature 0.8 and llama.cpp defaults.
Gemma became more vivid (“pulsing in time with its owner's slowing heartbeat”),
without corrupted tokens. Qwen3.8 retained grammatical errors (“Тихий Казнь”,
“жительны деревни”), attributed here to Q4 quantization rather than sampling.

No clear winner; both retained. Qwen3.8 Q5/Q6 (20–22 GB) would exceed free RAM
without swapping. Untested alternatives potentially faster than both: Qwen3.6
35B-A3B and Gemma 4 26B-A4B (MoE, 3–4B active parameters, experts in RAM).

## Translation: Hy-MT3 7B

Measured 2026-11-28 on an 8 GB RTX 3070 Laptop GPU with the dubbing tool's
request: a 14-minute English video, 148 timed phrases (15,071 characters) in
batches of up to 24 numbered lines, each with a character budget for the
Russian voice-over; system instruction, temperature 0.3.

| | Hy-MT3 7B Q6_K | Qwen3.8 27B Q4 |
| --- | --- | --- |
| Placement | 6.6 GB on the GPU (context 8,192) | ~6.3 GB on the GPU, ~10 GB in RAM |
| Load | 6 s | ~21 s |
| Speed | 28–29 tokens/s | ~3 tokens/s; 0.15–0.3 when RAM runs short |
| The whole video | 217 s | 15–30 min; several hours when RAM ran short |
| Russian characters | 12,688 (+11%) | 11,475 |
| Lines over their budget | 87 of 148, 97 s of extra speech | 73, 58 s |

Hy-MT3 keeps the numbering (148 of 148 lines), uses «вы» throughout and
keeps terms consistent, but writes longer lines and leaves more fillers
(«в основном», «фактически»). The prompt matters more than the sampling:

| Prompt | Lines over budget | Extra speech | Missing lines |
| --- | --- | --- | --- |
| Dubbing prompt, budget rule among the others | 136 | 210 s | 0 |
| Hy-MT3's own template (“[Source Text]”, “[Translation Tasks]”) | 92 | 120 s | 46 (merged) |
| Budget rule first, as “most important” | 87–88 | 89–97 s | 0 |

The card's sampling (temperature 0.7) and the dubbing tool's 0.3 gave the
same counts. With a short context (8,192 instead of 16,384) the KV cache
(~128 KB per token) and the weights stay on the GPU; the batches need under
4,000 tokens.

Other translation models considered:

| Model | Result |
| --- | --- |
| PLaMo 3 Translate 8B (PFN, 2026-10) | Not run: llama.cpp b11312 lacks its `plamo3` tokenizer (added 2026-10-06). Translates only the last message (history and context as options), so it cannot be told a character budget. PLaMo Community License: free for non-commercial use |
| Seed-X-PPO 7B (ByteDance, 2025-07) | A third-party Q6_K GGUF answered unrelated text in other languages and looped to the token limit on 52 of 148 lines. The authors advise against unofficial quantizations and recommend beam search, which llama-server lacks; the official weights need 15 GB (bf16) or vLLM (GPTQ-Int8). Translation only, no instructions |
| NLLB-200 (Meta, 2022) | Not run: sentence by sentence, without context or length control; CC BY-NC 4.0 |
| Hy-MT3 30B-A3B | Not run: the 7B already fits the time; MoE experts would sit in RAM |

## Verified

- Stopping the server with Ctrl+C also stops `llama-server`; `kill -9` does
  too (kernel SIGTERM via `PR_SET_PDEATHSIG`), releasing VRAM.
