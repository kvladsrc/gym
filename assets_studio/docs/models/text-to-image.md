# Text to image and image editing

<!-- markdownlint-disable MD013 -->

## Which model to use

- **Text to image: MOSS-Image (`moss_image`).** The owner preferred it to
  Qwen-Image in every pair of a side-by-side test (November 28, 2026, below):
  more natural material detail and a closer reading of the construction.
- **Editing and alpha: Qwen-Image (`qwen_image`).** MOSS has no
  `image-to-image` and no `transparent` option. For a cut-out reference, cut
  MOSS's picture out with `birefnet` ([3D guide](../guides/3d.md#transparent-references)).
- Qwen-Image's licence is non-commercial, MOSS's is Apache-2.0.

### MOSS-Image against Qwen-Image

Six game props from one prompt each, seed 1, 1024×1024:

- the props were a coffin, a gliding vulture, a drop-tower ride, a boat-rental
  cabin, a small office and a suburban house;
- each prompt followed the [3D guide](../guides/3d.md)'s reference-prompt
  rules;
- Qwen-Image ran with `transparent` on and 40 steps;
- MOSS ran with 50 steps, guidance 3, on a plain light-grey background.

| | Qwen-Image 2.1 | MOSS-Image |
| --- | --- | --- |
| Time per image | 211–226 s | 285–304 s |
| Owner's choice | none | all six |

- **Materials.** MOSS draws worn lacquer, wood grain and plumage. Qwen-Image's
  surfaces are smoother and more toy-like.
- **Construction.** MOSS reads the description more closely, for example
  the cabin's plank landing on black posts and a lamp on the roof.
- **Prohibitions.** MOSS follows them less strictly. The vulture's prompt
  asked for “broad solid wing shapes, no thin separate feathers”. Qwen-Image
  kept the wings solid; MOSS drew separate feathers. Check such parts before
  the mesh jobs.

## Qwen-Image 2.1 (Q8): `qwen_image`

Text to image with transparency and lettering, and instruction editing
(`model_servers/qwen_image`, port 9109). Tested October 2, 2026 on an RTX 3070
Laptop (8 GB).

| | |
| --- | --- |
| License | Qwen Research License (non-commercial) |
| Revisions | Base `d26bb612`, GGUF `2c31ccd3`; diffusers main `578c9b2` |
| Transformer | GGUF Q8 (7.6 GB); Qwen3-VL 8B encoder bf16 (~16 GB) |
| Loading | ~100 s; first offload-storage write (~23 GB): ~2 min |
| Text-to-image, 40 steps | 1024² ~3.5 min (5 s/step); 2048² ~12 min (17 s/step) |
| Editing, 40 steps | 1K ~4 min; 2K ~27 min (no key/value cache) |
| Peak VRAM | 5.2–5.3 GB; editing 7.5 GB |
| Free RAM during generation | ≥15.5 GB |

Until MOSS-Image (above), the best quality of the image models tried. Plain-background
props are clean painted game assets. “THE MOSSY LANTERN” signage has no errors.
Transparent potion: 49% transparent, 50% opaque pixels, <1% translucent edge.
Editing (“emerald crystal, a little moss on the lid”) retains shape/composition.
2K contains real detail: individual stones/leaves at full-resolution crops.
Default 2K prioritizes quality; 1K is 3–6× faster.

Details and integration findings: [server README](../../model_servers/qwen_image/README.md).

## MOSS-Image SFT (bf16): `moss_image`

Text to image with lettering and JSON layouts (`model_servers/moss_image`,
port 9152). Tested November 28, 2026 on an RTX 3070 Laptop (8 GB).

| | |
| --- | --- |
| License | Apache-2.0 |
| Revision | `f972bd4b`; diffusers main `578c9b2` |
| Models | 5B transformer bf16 (9.5 GB); Qwen3.5-9B encoder bf16 (16 GB) |
| Loading | ~10 s; first offload-storage write (~25 GB): ~4 min |
| Text-to-image, 50 steps | 1024² 301 s (5.2 s/step); 1456² 581 s (11 s/step) |
| Peak VRAM | 6.7–7.1 GB |
| Free RAM during generation | ≥22 GB |

Two first images: a plain-background lantern prop (clean shape, green glass,
moss on the lid) and a tavern interior whose sign reads “THE MOSSY LANTERN”
without errors; the bard holds a guitar instead of the asked-for lute. Unlike
Qwen-Image it is under a permissive licence, but it has no editing and no
transparency, and at 1 MP it is slower (50 steps against 40).

Details and integration findings: [server README](../../model_servers/moss_image/README.md).

## FLUX 3 Image Klein (Q8): `flux3`, dropped

Dropped on November 24, 2026 after review. Almost every image had an obvious
error: a microphone nobody asked for, a figure sitting on a table, broken
faces. It was not faster than Qwen-Image in practice. The microphone came
from the upsampler: its caption for a tavern bard read “singing into a tiny
brass horn microphone”, and the image model drew the caption faithfully. The
server's code stays; restore it with `just setup` and `just download` in its
directory and a `[[servers]]` entry.

Text to image and instruction editing in 16 steps, with BFL's prompt
upsampler expanding a request in any language into a full English caption
(`model_servers/flux3`, port 9149). Tested November 23, 2026 on an RTX 3070
Laptop (8 GB).

| | |
| --- | --- |
| License | FLUX Kommunity License (non-commercial; outputs for Qualifying Users under US$5M revenue); upsampler Apache-2.0 |
| Revisions | Base `3b767ff9`, GGUF `12ef13ce`, upsampler GGUF `3dc3ad42`; diffusers 0.43.0 |
| Weights | Transformer GGUF Q8 (6.1 GB); Qwen3-VL 4B encoder bf16 (8.9 GB); upsampler Q8 (9.5 GB) |
| Loading | ~30–50 s; first offload-store write (14 GB) |
| Whole job, upsampler included | 1K 2–3 min; 1K edit 3 min; 2K 4.5 min |
| Peak VRAM | 5.4 GB; 6.9 GB in the upsampler |

Compared with Qwen-Image at 1K and seed 1 (three jobs, Studio project `test`):

- **Speed.** FLUX 3 took 126–187 s, Qwen-Image 212–259 s.
- **Prompt following.** FLUX 3 followed prompts more literally: a bard
  playing a lute on a small stage, with listeners. Qwen-Image drew a seated
  figure holding a stick.
- **Editing.** For “make the cape dark red, change nothing else”, FLUX 3
  changed only the cape. Qwen-Image also turned the blue plume red.
- **Transparency.** FLUX 3 has none: edits of transparent pictures come out on
  white. Qwen-Image keeps alpha.

Details and integration findings: [server README](../../model_servers/flux3/README.md).

## Replaced models

- **FLUX.1-schnell, GGUF Q8** (`flux`, retired; its code stays,
  [README](../../model_servers/flux/README.md)): 55–70 s per 1024² image at
  ~5.3 GB VRAM, with offloaded blocks kept on disk. For “a mossy stone lantern,
  stylized game asset, soft hand-painted texture, centered, plain light
  background” it drew exactly the description, Q8 with cleaner metalwork, moss
  and base than Q3.
- **SDXL base 1.0** (removed in October 2026): ~23 s per 1024² image at
  ~5.4 GB VRAM; stylized props with painted texture, and image-to-image at
  strength ~0.5 kept shape and composition. For the same prompt it added an
  unrequested forest and rocks; its CLIP encoders handle Russian poorly.

Both ignore prohibitions such as capes and held weapons on rig-ready
characters ([3D guide](../guides/3d.md)); Qwen-Image follows them.
