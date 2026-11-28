"""MOSS-Image SFT server: text to image (contract v1).

A 5B single-stream DiT reading a Qwen3.5 9B encoder, decoded by the small
FLUX.2 decoder: lettering in the prompt's words, prompts up to 4,096 tokens,
and JSON layouts that place objects and text in boxes. On an 8 GB card both
models stay in bf16, as released, and are streamed to the GPU block by block,
their blocks kept on disk rather than in RAM, as in the Qwen-Image server.

The model code is the ``pipeline_moss_image.py`` of the pinned Hugging Face
revision, imported from the downloaded snapshot. The weights and that code are
under Apache-2.0.
"""

import contextlib
import gc
import importlib.util
import logging
from pathlib import Path
from types import ModuleType
from typing import Any, Literal

from model_server_sdk.images import encode_png
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from model_server_sdk import (
    GenerationError,
    Job,
    KnownTask,
    ModelInfo,
    ModelServer,
    Output,
    TaskSpec,
    is_out_of_memory,
    offload,
    ui,
)

logger = logging.getLogger("moss_image_model_server")

REPO = "OpenMOSS-Team/MOSS-Image-SFT"
# A git revision, not a secret.
REVISION = "f972bd4b4b9e3852133cc5da954d87bc32cd8fb9"  # pragma: allowlist secret
FILES = [
    "LICENSE",
    "model_index.json",
    "pipeline_moss_image.py",
    "scheduler/*",
    "text_encoder/*",
    "tokenizer/*",
    "transformer/*",
    "vae/*",
]
# The offload store holds the transformer (~10.2 GB) and the encoder's
# language model (~15.9 GB), both bf16.
OFFLOAD_BYTES = 27 * 10**9
# How the models are split into offload groups; part of the store's identity,
# since the store's files are named after the groups.
OFFLOAD_LAYOUT = "groups1"

# The user guide recommends 1, 1.5 or 2 megapixels in any aspect ratio, every
# side a multiple of 16; 1456² is its example size.
SIZES = {
    "1024x1024": (1024, 1024),
    "1152x896": (1152, 896),
    "896x1152": (896, 1152),
    "1344x768": (1344, 768),
    "768x1344": (768, 1344),
    "1248x1248": (1248, 1248),
    "1456x1456": (1456, 1456),
    "1664x1248": (1664, 1248),
    "1248x1664": (1248, 1664),
    "1920x1088": (1920, 1088),
    "1088x1920": (1088, 1920),
}
Size = Literal[
    "1024x1024",
    "1152x896",
    "896x1152",
    "1344x768",
    "768x1344",
    "1248x1248",
    "1456x1456",
    "1664x1248",
    "1248x1664",
    "1920x1088",
    "1088x1920",
]
# The model card's guidance: CFG 3, the negative branch without block 22
# (zero-based), shift 5 (the scheduler's config), Euler, 50 steps or more.
UNCOND_SKIP_LAYERS = (22,)


class TextToImageParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolution: Size = Field(
        default="1456x1456", description="Size", json_schema_extra=ui(ru="Размер", primary=True)
    )
    steps: int = Field(
        default=50, ge=20, le=100, description="Steps", json_schema_extra=ui(ru="Шаги")
    )
    guidance: float = Field(
        default=3.0,
        ge=1.0,
        le=6.0,
        description="Prompt strength (CFG; 3 for long prompts, more for short ones)",
        json_schema_extra=ui(ru="Сила подсказки (CFG; 3 для длинных, больше для коротких)"),
    )
    negative_prompt: str = Field(
        default="",
        max_length=2000,
        description="What the image must not have (e.g. worst quality, watermark)",
        json_schema_extra=ui(ru="Чего не должно быть (например, worst quality, watermark)"),
    )


TASKS = (TaskSpec(KnownTask.TEXT_TO_IMAGE, TextToImageParams, ("image/png",)),)


def load_model_code(snapshot: Path) -> ModuleType:
    """The model's own module from the downloaded snapshot (its classes:
    MOSSImageTransformer, MOSSImageScheduler, MOSSImagePipeline)."""
    path = snapshot / "pipeline_moss_image.py"
    spec = importlib.util.spec_from_file_location("pipeline_moss_image", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MossImageServer(ModelServer):
    model = ModelInfo(
        id="moss-image-sft",
        name="MOSS-Image SFT",
        revision=REVISION[:8],
        license="Apache-2.0",
        source=f"https://huggingface.co/{REPO}",
        details={
            "transformer": "5B DiT, bf16 as released",
            "text encoder": "Qwen3.5 9B language model, bf16 (vision tower dropped)",
            "offloading": "both models streamed from disk block by block (offload store ~26 GB)",
            "GPU": "8 GB card",
        },
    )
    tasks = TASKS

    def __init__(self) -> None:
        self._pipeline: Any = None
        # The negative prompt's embeddings, reused while it stays the same.
        self._negative: tuple[str, Any, Any] | None = None
        # Holds the offload store's lock for the server's lifetime.
        self._resources = contextlib.ExitStack()

    def load(self) -> None:
        import diffusers
        import torch
        import transformers
        from diffusers import AutoencoderKLFlux2
        from diffusers.hooks import apply_group_offloading
        from huggingface_hub import snapshot_download
        from transformers import AutoModel, AutoTokenizer

        torch.set_grad_enabled(False)  # the SDK runs load() and generate() on one thread
        if not torch.cuda.is_available():
            raise RuntimeError("MOSS-Image needs a CUDA GPU (on the CPU an image takes hours)")
        gpu, cpu = torch.device("cuda"), torch.device("cpu")
        snapshot = Path(snapshot_download(REPO, revision=REVISION, allow_patterns=FILES))
        code = load_model_code(snapshot)

        # Offloaded blocks live on disk, not in RAM: the two models (~26 GB)
        # would not fit beside the rest of the desktop. The store is tied to
        # these exact weights and library versions (see offload.py).
        store_base = offload.base_directory("moss_image")
        self._resources.enter_context(offload.lock(store_base))
        store, complete = offload.prepare(
            store_base,
            offload.fingerprint(
                REVISION[:8],
                f"diffusers{diffusers.__version__}",
                f"transformers{transformers.__version__}",
                f"torch{torch.__version__}",
                OFFLOAD_LAYOUT,
            ),
            needed_bytes=OFFLOAD_BYTES,
        )
        if not complete:
            logger.info("writing the offload store to %s (~26 GB, once)", store)

        transformer = code.MOSSImageTransformer.from_pretrained(
            snapshot, subfolder="transformer", torch_dtype=torch.bfloat16
        ).eval()
        # Offloaded before the encoder is loaded, so the two never sit in RAM
        # together. The 42 DiT blocks are a ModuleList: one group each; the
        # embedders, the two text-refinement blocks and the heads form one more.
        transformer.enable_group_offload(
            onload_device=gpu,
            offload_device=cpu,
            offload_type="block_level",
            num_blocks_per_group=1,
            offload_to_disk_path=str(store / "transformer"),
            # The next block is read and sent on a CUDA stream while one
            # computes; each block is pinned only as it is sent.
            use_stream=True,
            record_stream=True,
        )
        encoder = AutoModel.from_pretrained(snapshot / "text_encoder", dtype=torch.bfloat16).eval()
        # Prompts are text: the vision tower (~0.9 GB) is never called.
        encoder.visual = None
        # The token embedding gets a group of its own: the model embeds the
        # tokens before it calls its decoder layers.
        apply_group_offloading(
            encoder.language_model,
            onload_device=gpu,
            offload_device=cpu,
            offload_type="block_level",
            num_blocks_per_group=1,
            offload_to_disk_path=str(store / "language"),
            block_modules=["embed_tokens"],
        )
        if not complete:
            offload.mark_complete(store)
        vae = AutoencoderKLFlux2.from_pretrained(
            snapshot, subfolder="vae", torch_dtype=torch.float32
        ).eval()
        vae.to(gpu)
        # A 2-megapixel image decoded in one piece in fp32 needs more than the
        # card has left; overlapping tiles are blended without visible seams.
        vae.enable_tiling()
        pipeline = code.MOSSImagePipeline(
            transformer=transformer,
            scheduler=code.MOSSImageScheduler.from_pretrained(snapshot, subfolder="scheduler"),
            text_encoder=encoder,
            tokenizer=AutoTokenizer.from_pretrained(snapshot / "tokenizer"),
            vae=vae,
        )
        self._pipeline = pipeline

    def generate(self, job: Job) -> list[Output]:
        import torch

        assert isinstance(job.params, TextToImageParams)
        try:
            return self._text(job, job.params)
        except (torch.cuda.OutOfMemoryError, RuntimeError) as error:
            if not is_out_of_memory(error):
                raise
            # Keep only the text: the traceback would pin the failed call's tensors.
            out_of_memory = str(error)
        logger.warning("out of GPU memory: %s", out_of_memory)
        gc.collect()
        torch.cuda.empty_cache()
        raise GenerationError(
            "out of GPU memory; free GPU memory (other model servers) and retry", retryable=True
        )

    def _text(self, job: Job, params: TextToImageParams) -> list[Output]:
        width, height = SIZES[params.resolution]
        # The prompt is encoded once for all variants; each encoding streams
        # the whole encoder through the GPU.
        embeds, mask = self._pipeline.encode_prompt(job.prompt or "")
        # At guidance 1 there is no negative branch.
        negative, negative_mask = (
            self._negative_embeddings(params.negative_prompt)
            if params.guidance != 1.0
            else (None, None)
        )
        outputs: list[Output] = []
        for seed in job.seeds:
            image = self._pipeline(
                prompt_embeds=embeds,
                prompt_attention_mask=mask,
                negative_prompt_embeds=negative,
                negative_prompt_attention_mask=negative_mask,
                width=width,
                height=height,
                num_inference_steps=params.steps,
                guidance_scale=params.guidance,
                uncond_skip_layers=UNCOND_SKIP_LAYERS,
                generator=_generator(seed),
            ).images[0]
            outputs.append(_png(image, params))
        return outputs

    def _negative_embeddings(self, text: str) -> tuple[Any, Any]:
        if self._negative is None or self._negative[0] != text:
            embeds, mask = self._pipeline.encode_prompt(text)
            self._negative = (text, embeds, mask)
        return self._negative[1], self._negative[2]


def _generator(seed: int) -> Any:
    import torch

    # A CPU generator: the same seed gives the same noise on any device.
    return torch.Generator(device="cpu").manual_seed(seed)


def _png(image: Image.Image, params: TextToImageParams) -> Output:
    image = image.convert("RGB")
    return Output(
        "image/png",
        encode_png(image),
        {
            "width": image.width,
            "height": image.height,
            "steps": params.steps,
            "guidance": params.guidance,
        },
    )
