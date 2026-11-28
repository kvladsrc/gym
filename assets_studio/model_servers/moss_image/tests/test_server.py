"""Declarations, sizes, prompt encoding and failure handling; no GPU or
weights required."""

import types
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from moss_image_model_server.server import (
    SIZES,
    TASKS,
    UNCOND_SKIP_LAYERS,
    MossImageServer,
    TextToImageParams,
    load_model_code,
)
from PIL import Image

from model_server_sdk import GenerationError, Job, create_app


def test_server_declarations_pass_the_sdk_validation() -> None:
    create_app(MossImageServer())
    assert [task.task for task in TASKS] == ["text-to-image"]


def test_size_choices_match_the_sizes() -> None:
    choices = TextToImageParams.model_json_schema()["properties"]["resolution"]["enum"]
    assert set(choices) == set(SIZES)
    assert TextToImageParams().resolution in SIZES


@pytest.mark.parametrize("size", sorted(SIZES))
def test_sizes_are_multiples_of_16_between_1_and_2_megapixels(size: str) -> None:
    width, height = SIZES[size]
    assert f"{width}x{height}" == size
    assert width % 16 == 0
    assert height % 16 == 0
    # The user guide's range: 1, 1.5 or 2 megapixels.
    assert 0.75e6 <= width * height <= 2.2e6


def test_defaults_follow_the_model_card() -> None:
    params = TextToImageParams()
    assert (params.steps, params.guidance, params.negative_prompt) == (50, 3.0, "")
    assert UNCOND_SKIP_LAYERS == (22,)


def test_model_code_is_imported_from_the_snapshot(tmp_path: Path) -> None:
    (tmp_path / "pipeline_moss_image.py").write_text("class MOSSImagePipeline:\n    pass\n")
    assert hasattr(load_model_code(tmp_path), "MOSSImagePipeline")


# Generation with a stand-in pipeline


class _Pipeline:
    def __init__(self, fail: Exception | None = None) -> None:
        self.fail = fail
        self.encoded: list[str] = []
        self.calls: list[dict[str, Any]] = []

    def encode_prompt(self, prompt: str) -> tuple[str, str]:
        self.encoded.append(prompt)
        return f"embeds:{prompt}", f"mask:{prompt}"

    def __call__(self, **kwargs: Any) -> Any:
        if self.fail is not None:
            raise self.fail
        self.calls.append(kwargs)
        return types.SimpleNamespace(images=[Image.new("RGB", (16, 16), (9, 9, 9))])


def _server(pipeline: _Pipeline) -> MossImageServer:
    server = MossImageServer()
    server._pipeline = pipeline
    return server


def _job(params: TextToImageParams, seeds: Sequence[int] = (1, 2)) -> Job:
    return Job(
        task="text-to-image", prompt="a lantern", inputs={}, params=params, seeds=tuple(seeds)
    )


def test_prompts_are_encoded_once_for_all_variants() -> None:
    pipeline = _Pipeline()
    outputs = _server(pipeline).generate(_job(TextToImageParams(resolution="1664x1248")))
    assert pipeline.encoded == ["a lantern", ""]
    assert len(outputs) == 2
    assert {(call["width"], call["height"]) for call in pipeline.calls} == {(1664, 1248)}
    assert {call["prompt_embeds"] for call in pipeline.calls} == {"embeds:a lantern"}
    assert {call["negative_prompt_embeds"] for call in pipeline.calls} == {"embeds:"}
    assert {call["uncond_skip_layers"] for call in pipeline.calls} == {(22,)}
    assert outputs[0].meta == {"width": 16, "height": 16, "steps": 50, "guidance": 3.0}


def test_the_negative_prompt_is_encoded_again_only_when_it_changes() -> None:
    pipeline = _Pipeline()
    server = _server(pipeline)
    server.generate(_job(TextToImageParams(), seeds=(1,)))
    server.generate(_job(TextToImageParams(), seeds=(1,)))
    server.generate(_job(TextToImageParams(negative_prompt="watermark"), seeds=(1,)))
    assert pipeline.encoded == ["a lantern", "", "a lantern", "a lantern", "watermark"]


def test_guidance_1_has_no_negative_branch() -> None:
    pipeline = _Pipeline()
    _server(pipeline).generate(_job(TextToImageParams(guidance=1.0), seeds=(1,)))
    assert pipeline.encoded == ["a lantern"]
    assert pipeline.calls[0]["negative_prompt_embeds"] is None


def test_variants_differ_by_seed() -> None:
    pipeline = _Pipeline()
    _server(pipeline).generate(_job(TextToImageParams(), seeds=(5, 6)))
    assert [call["generator"].initial_seed() for call in pipeline.calls] == [5, 6]


def test_out_of_memory_is_a_retryable_failure() -> None:
    pipeline = _Pipeline(fail=RuntimeError("CUDA out of memory. Tried to allocate 2 GiB"))
    with pytest.raises(GenerationError) as caught:
        _server(pipeline).generate(_job(TextToImageParams()))
    assert caught.value.retryable


def test_other_errors_are_not_swallowed() -> None:
    pipeline = _Pipeline(fail=RuntimeError("shape mismatch"))
    with pytest.raises(RuntimeError, match="shape mismatch"):
        _server(pipeline).generate(_job(TextToImageParams()))
