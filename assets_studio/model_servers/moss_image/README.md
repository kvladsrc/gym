# MOSS-Image model server

Contract v1 text-to-image with
[MOSS-Image SFT](https://huggingface.co/OpenMOSS-Team/MOSS-Image-SFT): a 5B
single-stream diffusion transformer with a Qwen3.5-9B text encoder. It draws
lettering and follows long prompts, including JSON layouts that place objects
and text in boxes.

```sh
just setup    # Python 3.11 + PyTorch 2.9.1/CUDA 12.8 + diffusers (main) environment
just doctor   # PyTorch, GPU, downloaded weights and offload storage state
just serve    # http://127.0.0.1:9152; first start ~4 min, ~51 GB on disk
just test     # declarations, sizes, prompt encoding; no GPU or weights needed
```

Weight license: Apache-2.0.

## Capabilities

- 1–2 MP in any of eleven sizes, every side a multiple of 16 (the user guide's
  range); 1456² by default, the guide's example size.
- The card's sampling: CFG 3 with the negative branch skipping block 22,
  shift 5, Euler, 50 steps. Short prompts may want more guidance.
- Lettering: “THE MOSSY LANTERN” on a tavern sign came out without errors.
- An optional negative prompt; the card suggests “nsfw, worst quality, bad
  anatomy, watermark, jpeg artifact”.

## Fitting in 8 GB

The transformer (9.5 GB in bf16) and the encoder (16 GB) are 26 GB.

- Both stream their blocks to the GPU from disk
  (`~/.cache/assets-studio/moss_image-offload`, ~25 GB, written once at the
  first start). The page cache keeps the hot part in RAM when RAM is free.
- The transformer reads and sends the next block on a CUDA stream while one
  computes, pinning each block only as it is sent. Images came out
  pixel-identical and 27–41% faster, for up to 1.3 GB more VRAM.
- The encoder runs once per request for all variants; the negative prompt's
  embeddings are kept while it stays the same.
- The small VAE decoder stays on the GPU in fp32 and decodes in tiles.

Measured on an 8 GB RTX 3070 Laptop GPU, 50 steps:

| | 1024² | 1456² |
| --- | --- | --- |
| Time | 301 s (5.2 s/step) | 581 s (11 s/step) |
| Peak VRAM | 7.1 GB | 6.7 GB |
| Without the stream | 511 s, 5.7 GB | 800 s, 5.9 GB |

Loading takes ~10 s with the offload store written, ~4 min at the first start.
At least 22 GB of RAM stayed available while generating.
Run alone: it does not fit beside other GPU servers.

## Integration findings

- The model's classes (transformer, scheduler, pipeline) are code in the
  model repository (`pipeline_moss_image.py`); the server imports that file
  from the snapshot of the pinned revision.
- The encoder is `Qwen3_5Model`: its forward pass embeds the tokens before it
  calls the language model, so `embed_tokens` gets an offload group of its
  own; otherwise it stays on the CPU. The vision tower (~0.9 GB) is dropped:
  prompts are text.
- transformers uses its reference PyTorch implementations of the encoder's
  linear-attention layers (`flash-linear-attention` and `causal_conv1d` are
  not installed); the encoder runs once per request, so this costs seconds.
- The transformer is offloaded before the encoder is loaded, so the two are
  never in RAM together.
