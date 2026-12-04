# Dot-source before using uv: . .\scripts\env.ps1   (keeps every dev install inside the repo)
$root = Split-Path -Parent $PSScriptRoot
$env:UV_PYTHON_INSTALL_DIR = Join-Path $root ".cache\python"
$env:UV_CACHE_DIR = Join-Path $root ".cache\uv"
$env:HF_HOME = Join-Path $root ".cache\hf"
$env:TORCH_HOME = Join-Path $root ".cache\torch"
$env:CUDA_CACHE_PATH = Join-Path $root ".cache\cuda"
$env:XDG_CACHE_HOME = Join-Path $root ".cache\xdg"
$env:HF_HUB_OFFLINE = "1"
$env:TRANSFORMERS_OFFLINE = "1"
