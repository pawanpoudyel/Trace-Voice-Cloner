"""Inference adapter: engine registry, the single inference worker, GPU checks. Imports torch only lazily."""

# Importing the engine modules registers 'fake', 'identity' and 'seed_vc' (torch loads when seed_vc loads).
from trace_vc.infer.engines import base, fake, seed_vc  # noqa: F401
