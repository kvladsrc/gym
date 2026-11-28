import os

# Before torch initialises CUDA: activations of many sizes come and go between
# offloaded blocks, and growable segments keep them from fragmenting memory.
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

from model_server_sdk import serve
from moss_image_model_server.server import MossImageServer

DEFAULT_PORT = 9152


def main() -> None:
    serve(lambda _: MossImageServer(), default_port=DEFAULT_PORT, description="MOSS-Image images")


if __name__ == "__main__":
    main()
