# Dependencies

Every third-party package this repo installs, pinned and vetted. Rule: **adding a package needs the owner's approval and a row here** (vetting = PyPI licence, maintainer, release date of the pin, and an OSV query for the exact pin). Check DEP001 compares the names in `uv export` with the first column of the table below and fails on any name that is missing ("new dependency = owner approval + vetting row").

Vetting method: PyPI JSON plus an osv.dev query per exact version (2026-12-04). Pins that were vetted in the Python 3.12 spike keep that evidence; the dev tools and build backend were vetted the same way during the toolchain build. `uv.lock` pins every transitive package with hashes.

## Allowed sources
- PyPI (`https://pypi.org/simple`) for everything except torch and torchaudio.
- `https://download.pytorch.org/whl/cu128` (explicit uv index `pytorch-cu128`) for `torch` and `torchaudio` only.
- Nothing else. Model weights come only from the publishers in `models/manifest.toml`.

## Packages

| package | version | licence | maintainer | pin released | OSV advisories for pin | purpose | group | status |
|---|---|---|---|---|---|---|---|---|
| ast-serialize | 0.13.1 | MIT | Jukka Lehtosalo <jukka.lehtosalo@iki.fi> | 2026-10-17 | none | pulled by mypy | dev | transitive of mypy |
| av | 19.0.2 | BSD-3-Clause | WyattBlue <wyattblue@auto-editor.com> | 2026-10-21 | none | Decoding uploaded clips in a child process | runtime | named in design |
| certifi | 2026.11.20 | MPL-2.0 | Kenneth Reitz | 2026-11-20 | none | pulled by requests | runtime | transitive of requests |
| cffi | 2.1.1 | MIT-0 | Armin Rigo | 2026-08-03 | none | pulled by sounddevice | runtime | transitive of sounddevice |
| charset-normalizer | 3.5.3 | MIT | Ahmed R. TAHRI | 2026-11-23 | none | pulled by requests | runtime | transitive of requests |
| click | 8.5.1 | BSD-3-Clause | Pallets <contact@palletsprojects.com> | 2026-11-06 | none | pulled by import-linter | dev | transitive of import-linter |
| colorama | 0.4.6 | BSD License | Jonathan Hartley <tartley@tartley.com> | 2022-10-25 | none | pulled by pytest, tqdm | runtime | transitive of pytest, tqdm |
| einops | 0.8.0 | MIT | Alex Rogozhnikov | 2024-04-28 | none | Seed-VC import | runtime | named in design |
| filelock | 4.3.2 | MIT | Bernát Gábor <gaborjbernat@gmail.com> | 2026-11-27 | none | pulled by huggingface-hub, torch, transformers | runtime | transitive of huggingface-hub, torch, transformers |
| fsspec | 2026.9.0 | BSD-3-Clause | Martin Durant <mdurant@anaconda.com> | 2026-09-18 | none | pulled by huggingface-hub, torch | runtime | transitive of huggingface-hub, torch |
| grimp | 3.20 | BSD 2-Clause License | David Seddon <david@seddonym.me> | 2026-11-13 | none | pulled by import-linter | dev | transitive of import-linter |
| huggingface-hub | 0.36.2 | Apache-2.0 | Hugging Face | 2026-02-06 | none | Part of the transformers stack; offline only | runtime | named in design |
| hypothesis | 6.170.28 | MPL-2.0 | David R. MacIver and Zac Hatfield-Dodds | 2026-12-04 | none | Property tests (no-leak property) | dev | named in design |
| idna | 3.21 | BSD-3-Clause | Kim Davies <kim+pypi@gumleaf.org> | 2026-12-04 | none | pulled by requests | runtime | transitive of requests |
| import-linter | 2.17 | BSD 2-Clause License | David Seddon <david@seddonym.me> | 2026-11-18 | none | Layer contracts (G1 LAYER) | dev | named in design |
| iniconfig | 2.3.1 | MIT | Ronny Pfannschmidt <opensource@ronnypfan | 2026-10-06 | none | pulled by pytest | dev | transitive of pytest |
| jinja2 | 3.1.6 | BSD License | Pallets <contact@palletsprojects.com> | 2025-03-05 | none | pulled by torch | runtime | transitive of torch |
| librt | 0.17.0 | MIT | Jukka Lehtosalo <jukka.lehtosalo@iki.fi> | 2026-11-19 | none | pulled by mypy | dev | transitive of mypy |
| markdown-it-py | 4.3.0 | MIT License | Chris Sewell <chrisj_sewell@hotmail.com> | 2026-11-10 | none | pulled by rich | dev | transitive of rich |
| markupsafe | 3.0.4 | BSD-3-Clause | Pallets <contact@palletsprojects.com> | 2026-10-02 | none | pulled by jinja2 | runtime | transitive of jinja2 |
| mdurl | 0.1.2 | MIT License | Taneli Hukkinen <hukkin@users.noreply.gi | 2022-08-14 | none | pulled by markdown-it-py | dev | transitive of markdown-it-py |
| mpmath | 1.3.0 | BSD-3-Clause | Fredrik Johansson <fredrik.johansson@gma | 2023-03-07 | none | pulled by sympy | runtime | transitive of sympy |
| munch | 4.0.0 | MIT | Rotem Yaari | 2023-07-01 | none | Seed-VC import | runtime | named in design |
| mypy | 2.4.1 | MIT | Jukka Lehtosalo <jukka.lehtosalo@iki.fi> | 2026-10-28 | none | Strict type checking | dev | named in design |
| mypy-extensions | 1.2.0 | MIT | The mypy developers <jukka.lehtosalo@iki | 2026-11-03 | none | pulled by librt, mypy | dev | transitive of librt, mypy |
| networkx | 3.7 | BSD-3-Clause | Aric Hagberg <hagberg@lanl.gov> | 2026-09-21 | none | pulled by torch | runtime | transitive of torch |
| numpy | 1.26.4 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | Travis E. Oliphant et al. | 2024-02-05 | none | Audio buffers | runtime | named in design |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | Donald Stufft <donald@stufft.io> | 2026-11-23 | none | pulled by huggingface-hub, pytest, transformers | runtime | transitive of huggingface-hub, pytest, transformers |
| pathspec | 1.1.1 | Mozilla Public License 2.0 (MPL 2.0) | "Caleb P. Burns" <cpburnz@gmail.com> | 2026-04-27 | none | pulled by mypy | dev | transitive of mypy |
| pluggy | 1.7.0 | MIT | Holger Krekel | 2026-10-15 | none | pulled by pytest | dev | transitive of pytest |
| pycparser | 3.12 | BSD-3-Clause | Eli Bendersky <eliben@gmail.com> | 2026-10-22 | none | pulled by cffi | runtime | transitive of cffi |
| pygments | 2.21.0 | BSD-2-Clause | Georg Brandl <georg@python.org> | 2026-08-17 | none | pulled by pytest, rich | dev | transitive of pytest, rich |
| pytest | 9.2.0 | MIT | Brianna Laugher | 2026-10-27 | none | Tests | dev | named in design |
| pyyaml | 6.0.4 | MIT | Kirill Simonov | 2026-11-20 | none | Seed-VC config import | runtime | named in design |
| regex | 2026.12.2 | Apache-2.0 AND CNRI-Python | Matthew Barnett <regex@mrabarnett.plus.c | 2026-12-02 | none | pulled by transformers | runtime | transitive of transformers |
| requests | 2.34.2 | Apache-2.0 | Kenneth Reitz <me@kennethreitz.org> | 2026-05-14 | none | pulled by huggingface-hub, transformers | runtime | transitive of huggingface-hub, transformers |
| rich | 15.0.0 | MIT | Will McGugan | 2026-04-12 | none | pulled by import-linter | dev | transitive of import-linter |
| ruff | 0.17.6 | MIT | Astral Software Inc. <hey@astral.sh> | 2026-11-19 | none | Lint and format | dev | named in design |
| safetensors | 0.8.0 | Apache Software License | Nicolas Patry <patry.nicolas@protonmail. | 2026-06-09 | none | Weight loading (no pickle) | runtime | named in design |
| setuptools | 84.2.1 | MIT | Python Packaging Authority <distutils-si | 2026-10-20 | none | pulled by torch | runtime | transitive of torch |
| sortedcontainers | 2.4.0 | Apache 2.0 | Grant Jenks | 2021-05-16 | none | pulled by hypothesis | dev | transitive of hypothesis |
| sounddevice | 0.5.6 | MIT | Matthias Geier <Matthias.Geier@gmail.com | 2026-08-17 | none | The three audio streams (bundles PortAudio) | runtime | named in design |
| soxr | 1.2.0 | LGPL-2.1-or-later | KEUM Myungchul | 2026-11-29 | none | Resampling 48 kHz and 22.05 kHz on the worker thread | runtime | named in design |
| sympy | 1.14.0 | BSD | SymPy development team | 2025-04-27 | none | pulled by torch | runtime | transitive of torch |
| tokenizers | 0.20.3 | Apache Software License | Nicolas Patry <patry.nicolas@protonmail. | 2024-11-05 | none | Part of the transformers stack | runtime | named in design |
| torch | 2.11.0+cu128 | Apache-2.0 AND Apache-2.0 WITH LLVM-exception AND BSD-2-Clause AND BSD-3-Clause AND BSL-1.0 AND ISC AND MIT AND Zlib | PyTorch Team <packages@pytorch.org> | 2026-03-23 | GHSA-rrmf-rvhw-rf47 (CVE-2025-3000), accepted (note B) | GPU inference (design 2: PyTorch cu128) | runtime | named in design |
| torchaudio | 2.11.0+cu128 | BSD License | Soumith Chintala | 2026-03-23 | none | kaldi fbank for CAMPPlus (design 2) | runtime | named in design |
| tqdm | 4.70.1 | MPL-2.0 AND MIT | tqdm developers <devs@tqdm.ml> | 2026-09-11 | none | pulled by huggingface-hub, transformers | runtime | transitive of huggingface-hub, transformers |
| transformers | 4.46.3 | Apache 2.0 License | The Hugging Face team (past and future) | 2024-11-18 | 44 entries, accepted (note A) | Whisper-small encoder used by Seed-VC, local files only | runtime | named in design |
| typing-extensions | 4.16.0 | PSF-2.0 | Guido van Rossum | 2026-07-02 | none | pulled by huggingface-hub, mypy, torch | runtime | transitive of huggingface-hub, mypy, torch |
| urllib3 | 2.8.0 | MIT | Andrey Petrov <andrey.petrov@shazow.net> | 2026-09-15 | none | pulled by requests | runtime | transitive of requests |
| uv-build | 0.11.19 | MIT OR Apache-2.0 | Astral Software Inc. <hey@astral.sh> | 2026-06-03 | none | Build backend in `[build-system]` (build-time only, not installed in the venv) | build | QUESTION: not named in design |


## Accepted advisories and notes
- **A. transformers 4.46.3**: 44 OSV entries (unsafe deserialization of untrusted checkpoints/pickles, ReDoS in specific tokenizers and models, and similar). Our use is only `WhisperEncoder` + `WhisperFeatureExtractor` on our own bundled safetensors, with no pickle and no tokenizer. Exposure is low. Follow-up candidate: copy the ~150-line Whisper encoder and log-mel extractor (Apache-2.0) and drop transformers, tokenizers, huggingface-hub, regex, requests and jinja2.
- **B. torch 2.11.0+cu128**: GHSA-rrmf-rvhw-rf47 (CVE-2025-3000) is memory corruption in `torch.jit.script` (fixed in 2.13). We never call `jit.script` on untrusted input. torch 2.15 ships only cu132 and is unproven; adopt it via the torch-bump procedure.
- **setuptools**: torch 2.11.0+cu128 declares `setuptools<82`, whose versions have advisories (GHSA-h35f-9h28-mq5c, GHSA-xmj3-9gf7-h52w). `[tool.uv] override-dependencies` forces `>=84.2.1`; the spike proved torch works with 84.2.1. It is not needed at runtime and the installer stage drops it.
- **hypothesis 6.170.28** was published on 2026-12-04 (the day it was pinned); it is the latest stable release and has no advisories.
- **uv-build** is a build-time requirement only; it is listed so DEP001 and reviewers see it, but it is not in `uv export`. DEP001 must ignore rows whose group is `build`.
- Not present (removed by design): scipy, librosa, numba, llvmlite, matplotlib.
