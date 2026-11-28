"""Declarations, recordings and word cues; no GPU or weights."""

import io
import typing

import numpy as np
import pytest
import soundfile
from qwen3_asr_model_server.server import (
    ALIGNED_LANGUAGES,
    LANGUAGES,
    Language,
    Params,
    Qwen3AsrServer,
    cue_texts,
    read_audio,
    srt,
)

from model_server_sdk import InvalidInput, create_app


def wav(seconds: float, rate: int = 16000, channels: int = 1, level: float = 0.1) -> bytes:
    time = np.arange(int(seconds * rate)) / rate
    tone = (level * np.sin(2 * np.pi * 220 * time)).astype(np.float32)
    buffer = io.BytesIO()
    soundfile.write(buffer, np.stack([tone] * channels, axis=1), rate, format="WAV")
    return buffer.getvalue()


def test_declarations_pass_the_sdk_validation() -> None:
    create_app(Qwen3AsrServer())


def test_every_declared_language_is_upstreams() -> None:
    from qwen_asr.inference.utils import SUPPORTED_LANGUAGES

    assert set(typing.get_args(Language)) == {"auto", *LANGUAGES}
    assert set(LANGUAGES.values()) == set(SUPPORTED_LANGUAGES)
    assert len(ALIGNED_LANGUAGES) == 11


def test_a_request_without_parameters_is_valid() -> None:
    assert Params().language == "auto"
    assert not Params().timestamps


def test_a_stereo_recording_becomes_mono() -> None:
    samples, rate = read_audio(wav(1.0, rate=44100, channels=2))
    assert rate == 44100
    assert samples.shape == (44100,)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (wav(0.2), "at least"),
        (wav(1.0, level=0.0), "silent"),
        (b"not audio at all", "cannot read"),
    ],
)
def test_unusable_recordings_are_refused(data, message) -> None:
    with pytest.raises(InvalidInput, match=message):
        read_audio(data)


def test_cues_keep_the_transcripts_punctuation() -> None:
    text = 'He said: "Don’t go to the U.S. (yet)." Then — silence.'
    words = ["He", "said", "Dont", "go", "to", "the", "US", "yet", "Then", "silence"]
    assert cue_texts(text, words) == [
        "He",
        "said:",
        '"Don’t',
        "go",
        "to",
        "the",
        "U.S.",
        '(yet)."',
        "Then —",
        "silence.",
    ]


def test_cues_of_characters_in_chinese() -> None:
    assert cue_texts("你好，世界。", ["你", "好", "世", "界"]) == ["你", "好，", "世", "界。"]


def test_a_word_missing_from_the_transcript_keeps_the_aligners_text() -> None:
    assert cue_texts("one two", ["one", "three", "two"]) == ["one", "three", "two"]


def test_srt_numbers_cues_and_formats_times() -> None:
    assert srt([(0.0, 0.48, "Hello,"), (3661.5, 3662.25, "world.")]) == (
        "1\n00:00:00,000 --> 00:00:00,480\nHello,\n\n2\n01:01:01,500 --> 01:01:02,250\nworld.\n"
    )
