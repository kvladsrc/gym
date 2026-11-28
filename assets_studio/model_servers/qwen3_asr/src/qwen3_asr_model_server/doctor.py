"""Report PyTorch, the CUDA device and whether the weights are downloaded.

python -m qwen3_asr_model_server.doctor [--download]
"""

import argparse
import json

from qwen3_asr_model_server.server import ALIGNER, ASR, cached, weights


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--download", action="store_true")
    arguments = parser.parse_args()
    if arguments.download:
        for checkpoint in (ASR, ALIGNER):
            print(checkpoint.repository, weights(checkpoint), flush=True)
        return

    import torch

    report = {
        "torch": torch.__version__,
        "cuda": torch.cuda.is_available(),
        "device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
        "downloaded": {c.repository: cached(c) for c in (ASR, ALIGNER)},
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
