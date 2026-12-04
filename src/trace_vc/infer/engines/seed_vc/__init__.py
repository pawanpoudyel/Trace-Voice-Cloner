"""Seed-VC engine package. Importing it registers `seed_vc`; torch loads only when the engine loads."""

from trace_vc.infer.engines.seed_vc import engine  # noqa: F401  (registers 'seed_vc')
