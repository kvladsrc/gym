import argparse

from model_server_sdk import serve
from qwen3_asr_model_server.server import Qwen3AsrServer

DEFAULT_PORT = 9151


def _make(_arguments: argparse.Namespace) -> Qwen3AsrServer:
    return Qwen3AsrServer()


def main() -> None:
    serve(_make, default_port=DEFAULT_PORT, description="Speech to text")


if __name__ == "__main__":
    main()
