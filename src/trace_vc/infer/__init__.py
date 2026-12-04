"""Inference adapter: engine registry, the single inference worker, GPU checks. Imports torch only lazily."""

from trace_vc.infer.engines import base, fake  # noqa: F401  (importing registers 'fake' and 'identity')
