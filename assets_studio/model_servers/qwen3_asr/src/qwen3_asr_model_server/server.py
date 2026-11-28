"""Qwen3-ASR speech recognition server (contract v1).

Qwen3-ASR 1.7B (Alibaba Qwen, January 2026) writes down speech in 30
languages and 22 Chinese dialects and names the language it heard.
Qwen3-ForcedAligner 0.6B, published with it, finds when each word was said.
The calls are those of Qwen's ``qwen-asr`` package: it cuts a long recording
at quiet points into pieces of at most 20 minutes (3 minutes with word
timings), transcribes them in batches and joins the results.

One task, ``audio-to-text``: the result is the transcript, or with
``timestamps`` the same words as SubRip (SRT) cues, one cue per aligned word
with the transcript's own punctuation. Recognition is greedy decoding, so
every seed gives the same text and a job makes one output.
"""

import gc
import io
import logging
import os
import re
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import soundfile
from pydantic import BaseModel, ConfigDict, Field

from model_server_sdk import (
    GenerationError,
    InputSpec,
    InvalidInput,
    Job,
    ModelInfo,
    ModelServer,
    Output,
    TaskSpec,
    is_out_of_memory,
    ui,
)

logger = logging.getLogger("qwen3_asr_model_server")


@dataclass(frozen=True)
class Checkpoint:
    repository: str
    revision: str
    files: tuple[str, ...]


_COMMON = (
    "chat_template.json",
    "config.json",
    "generation_config.json",
    "merges.txt",
    "preprocessor_config.json",
    "tokenizer_config.json",
    "vocab.json",
)
ASR = Checkpoint(
    "Qwen/Qwen3-ASR-1.7B",
    "7278e1e70fe206f11671096ffdd38061171dd6e5",  # pragma: allowlist secret
    (
        *_COMMON,
        "model-00001-of-00002.safetensors",
        "model-00002-of-00002.safetensors",
        "model.safetensors.index.json",
    ),
)
ALIGNER = Checkpoint(
    "Qwen/Qwen3-ForcedAligner-0.6B",
    "c7cbfc2048c462b0d63a45797104fc9db3ad62b7",  # pragma: allowlist secret
    (*_COMMON, "model.safetensors"),
)

# Codes of the languages Qwen3-ASR recognises, with upstream's names for them.
LANGUAGES: dict[str, str] = {
    "ru": "Russian",
    "en": "English",
    "de": "German",
    "fr": "French",
    "es": "Spanish",
    "it": "Italian",
    "pt": "Portuguese",
    "nl": "Dutch",
    "sv": "Swedish",
    "da": "Danish",
    "fi": "Finnish",
    "pl": "Polish",
    "cs": "Czech",
    "ro": "Romanian",
    "hu": "Hungarian",
    "mk": "Macedonian",
    "el": "Greek",
    "tr": "Turkish",
    "ar": "Arabic",
    "fa": "Persian",
    "hi": "Hindi",
    "th": "Thai",
    "vi": "Vietnamese",
    "id": "Indonesian",
    "ms": "Malay",
    "fil": "Filipino",
    "ja": "Japanese",
    "ko": "Korean",
    "zh": "Chinese",
    "yue": "Cantonese",
}
Language = Literal[
    "auto", "ru", "en", "de", "fr", "es", "it", "pt", "nl", "sv", "da", "fi", "pl", "cs", "ro",
    "hu", "mk", "el", "tr", "ar", "fa", "hi", "th", "vi", "id", "ms", "fil", "ja", "ko", "zh",
    "yue",
]  # fmt: skip
# The languages Qwen3-ForcedAligner was trained on; it tokenises the others
# like English and its timings there are not evaluated.
ALIGNED_LANGUAGES = frozenset(
    LANGUAGES[code] for code in ("ru", "en", "de", "fr", "es", "it", "pt", "ja", "ko", "zh", "yue")
)

MAX_SECONDS = 4 * 60 * 60
MIN_SECONDS = 0.5  # upstream pads shorter pieces with silence
MAX_CONTEXT_LENGTH = 2000
# Upstream cuts a recording into pieces of up to 20 minutes, or 3 minutes with
# word timings, and decodes 32 at once. With both models resident (5.6 GB) an
# 8 GB GPU ran out of memory on a single 3-minute piece of a 23-minute
# recording, so pieces are shorter and decoded one at a time.
CHUNK_SECONDS = 120
ALIGNED_CHUNK_SECONDS = 90
BATCH_SIZE = 1
# Upper bound of one piece's transcript: two minutes of fast speech is ~400 words.
MAX_NEW_TOKENS = 2048
_SILENCE_RMS = 1e-4


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: Language = Field(
        default="auto",
        description="Language of the speech; auto lets the model tell",
        json_schema_extra=ui(ru="Язык речи; auto — модель определит сама", primary=True),
    )
    timestamps: bool = Field(
        default=False,
        description=(
            "Word timings: SubRip (SRT) cues, one per word, by Qwen3-ForcedAligner"
            " (trained on 11 languages: ru, en, de, fr, es, it, pt, ja, ko, zh, yue)"
        ),
        json_schema_extra=ui(
            ru=(
                "Время каждого слова: субтитры SRT, по слову на титр, от Qwen3-ForcedAligner"
                " (обучен на 11 языках: ru, en, de, fr, es, it, pt, ja, ko, zh, yue)"
            ),
            primary=True,
        ),
    )


SPEECH = InputSpec(
    role="audio",
    mime=["audio/wav", "audio/flac", "audio/ogg", "audio/mpeg"],
    description="Speech to write down, up to 4 hours",
    labels={"ru": "Речь, которую записать текстом, до 4 часов"},
)
TASK = TaskSpec(
    "audio-to-text", Params, ("text/plain",), prompt="optional", inputs=(SPEECH,), max_count=1
)


def read_audio(data: bytes) -> tuple[np.ndarray, int]:
    """The recording as mono float32 and its rate: it must decode completely,
    last 0.5 s to 4 hours and not be silent."""
    try:
        info = soundfile.info(io.BytesIO(data))
        if info.duration > MAX_SECONDS:
            raise InvalidInput(
                f"the recording is {info.duration / 3600:.1f} h; the limit is"
                f" {MAX_SECONDS // 3600} h"
            )
        samples, rate = soundfile.read(io.BytesIO(data), dtype="float32", always_2d=True)
    except (RuntimeError, soundfile.LibsndfileError) as error:
        raise InvalidInput(f"cannot read the recording: {error}") from error
    seconds = len(samples) / rate
    if seconds < MIN_SECONDS:
        raise InvalidInput(f"the recording is {seconds:.2f} s; give at least {MIN_SECONDS} s")
    mono = samples.mean(axis=1)
    if float(np.sqrt(np.mean(np.square(mono)))) < _SILENCE_RMS:
        raise InvalidInput("the recording is silent")
    return np.ascontiguousarray(mono, dtype=np.float32), int(rate)


def _kept(character: str) -> bool:
    """The characters Qwen3-ForcedAligner keeps of a word (its is_kept_char)."""
    import unicodedata

    return character == "'" or unicodedata.category(character)[0] in "LN"


def word_spans(text: str, words: list[str]) -> list[tuple[int, int] | None]:
    """Where each aligned word starts and ends in the transcript.

    The aligner gets the transcript without punctuation: each item is a run
    of letters, digits and apostrophes, in order (``U.S.`` becomes ``US``).
    A word that cannot be found ends the matching: it and the words after it
    get no span.
    """
    spans: list[tuple[int, int] | None] = []
    position = 0
    for word in words:
        letters = [c for c in word if _kept(c)]
        index = position
        while index < len(text) and not _kept(text[index]):
            index += 1
        start = index
        matched = 0
        while index < len(text) and matched < len(letters):
            if text[index] == letters[matched]:
                matched += 1
            elif _kept(text[index]):
                break
            index += 1
        if matched < len(letters):
            logger.warning("aligned word %r not found in the transcript at %d", word, start)
            return spans + [None] * (len(words) - len(spans))
        spans.append((start, index))
        position = index
    return spans


def cue_texts(text: str, words: list[str]) -> list[str]:
    """Each aligned word as written in the transcript: with the punctuation
    after it and quotes or brackets before it, up to the next word. A word
    not found in the transcript stays as the aligner gave it."""
    spans = word_spans(text, words)
    starts: list[int | None] = []
    previous_end = 0
    for span in spans:
        if span is None:
            starts.append(None)
            continue
        start, end = span
        # A word's cue begins after the space before it: "(word" keeps its bracket.
        space = max(text.rfind(" ", previous_end, start), text.rfind("\n", previous_end, start))
        starts.append(space + 1 if space >= previous_end else start)
        previous_end = end
    cues = []
    for index, word in enumerate(words):
        start, span = starts[index], spans[index]
        if start is None or span is None:
            cues.append(word)
            continue
        following = starts[index + 1] if index + 1 < len(starts) else len(text)
        cue = text[start : span[1] if following is None else following].strip()
        cues.append(cue or word)
    return cues


def _clock(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, rest = divmod(milliseconds, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    whole, milli = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole:02d},{milli:03d}"


def srt(cues: list[tuple[float, float, str]]) -> str:
    blocks = []
    for number, (start, end, cue) in enumerate(cues, 1):
        cue = re.sub(r"\s+", " ", cue)
        blocks.append(f"{number}\n{_clock(start)} --> {_clock(max(end, start))}\n{cue}\n")
    return "\n".join(blocks)


def cached(checkpoint: Checkpoint) -> str | None:
    """The checkpoint's directory in the Hugging Face cache when every file of
    it is there, else None."""
    from huggingface_hub import try_to_load_from_cache

    paths = [
        try_to_load_from_cache(checkpoint.repository, name, revision=checkpoint.revision)
        for name in checkpoint.files
    ]
    if not all(isinstance(path, str) for path in paths):
        return None
    return os.path.dirname(paths[0])


def weights(checkpoint: Checkpoint) -> str:
    """A complete checkpoint from the cache without the network, else downloaded."""
    from huggingface_hub import snapshot_download

    return cached(checkpoint) or snapshot_download(
        checkpoint.repository,
        revision=checkpoint.revision,
        allow_patterns=list(checkpoint.files),
    )


class Qwen3AsrServer(ModelServer):
    model = ModelInfo(
        id="qwen3-asr",
        name="Qwen3-ASR 1.7B",
        revision=ASR.revision[:12],
        license="Apache-2.0",
        source=f"https://huggingface.co/{ASR.repository}",
        details={
            "parameters": "1.7 B + 0.6 B aligner",
            "precision": "bfloat16",
            "aligner": f"Qwen3-ForcedAligner-0.6B {ALIGNER.revision[:12]}",
            "languages": "30 languages and 22 Chinese dialects; word timings for 11",
        },
    )
    tasks = (TASK,)

    def __init__(self) -> None:
        self._model: Any = None

    def load(self) -> None:
        import torch
        from qwen_asr import Qwen3ASRModel

        torch.set_grad_enabled(False)  # the SDK runs load() and generate() on one thread
        if not torch.cuda.is_available():
            raise RuntimeError("Qwen3-ASR needs a CUDA GPU")
        # transcribe() reads the piece lengths from these module globals.
        from qwen_asr.inference import qwen3_asr

        qwen3_asr.MAX_ASR_INPUT_SECONDS = CHUNK_SECONDS
        qwen3_asr.MAX_FORCE_ALIGN_INPUT_SECONDS = ALIGNED_CHUNK_SECONDS
        settings = {"dtype": torch.bfloat16, "device_map": "cuda:0", "attn_implementation": "sdpa"}
        self._model = Qwen3ASRModel.from_pretrained(
            weights(ASR),
            forced_aligner=weights(ALIGNER),
            forced_aligner_kwargs=settings,
            max_inference_batch_size=BATCH_SIZE,
            max_new_tokens=MAX_NEW_TOKENS,
            **settings,
        )

    def generate(self, job: Job) -> list[Output]:
        import torch

        assert isinstance(job.params, Params)
        context = (job.prompt or "").strip()
        if len(context) > MAX_CONTEXT_LENGTH:
            raise InvalidInput(
                f"the prompt is {len(context)} characters; the limit is {MAX_CONTEXT_LENGTH}"
            )
        audio = read_audio(job.inputs["audio"].data)
        language = job.params.language
        torch.cuda.reset_peak_memory_stats()
        out_of_memory: str | None = None
        try:
            result = self._model.transcribe(
                audio=audio,
                context=context,
                language=None if language == "auto" else LANGUAGES[language],
                return_time_stamps=job.params.timestamps,
            )[0]
        except (torch.cuda.OutOfMemoryError, RuntimeError) as error:
            if not is_out_of_memory(error):
                raise
            out_of_memory = str(error)
            logger.warning("out of GPU memory: %s", out_of_memory)
        if out_of_memory is not None:
            gc.collect()
            torch.cuda.empty_cache()
            raise GenerationError("out of GPU memory; free GPU memory and retry", retryable=True)
        text = result.text.strip()
        meta: dict[str, Any] = {
            "language": result.language,
            "seconds": round(len(audio[0]) / audio[1], 2),
            "characters": len(text),
            "peak_vram_mib": round(torch.cuda.max_memory_allocated() / 1024**2),
        }
        if context:
            meta["context"] = context
        if not job.params.timestamps:
            return [Output("text/plain", (text + "\n").encode("utf-8"), meta)]
        items = list(result.time_stamps or [])
        cues = cue_texts(text, [item.text for item in items])
        meta["words"] = len(items)
        heard = [name for name in result.language.split(",") if name]
        meta["aligner_trained_on_language"] = all(name in ALIGNED_LANGUAGES for name in heard)
        body = srt(
            [(item.start_time, item.end_time, cue) for item, cue in zip(items, cues, strict=True)]
        )
        return [Output("text/plain", body.encode("utf-8"), meta)]
