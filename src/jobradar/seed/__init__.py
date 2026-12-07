"""Demo data: fictional companies, ~50 job offers and a demo user with a CV."""

from jobradar.seed.loader import SeedData, load_seed_data
from jobradar.seed.runner import SeedStats, seed_database

__all__ = ["SeedData", "SeedStats", "load_seed_data", "seed_database"]
