# source scripts/env.sh   (keeps every dev install inside the repo)
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export UV_PYTHON_INSTALL_DIR="$root/.cache/python" UV_CACHE_DIR="$root/.cache/uv"
export HF_HOME="$root/.cache/hf" TORCH_HOME="$root/.cache/torch" CUDA_CACHE_PATH="$root/.cache/cuda" XDG_CACHE_HOME="$root/.cache/xdg"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
