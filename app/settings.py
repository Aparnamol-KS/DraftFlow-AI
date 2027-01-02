import os
from math import isfinite

from dotenv import load_dotenv

load_dotenv()


def positive_setting(name, default, convert=int):
    value = convert(os.getenv(name, str(default)))
    if not isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be positive and finite.")
    return value


ARTIFACT_TTL = positive_setting("DRAFTFLOW_ARTIFACT_TTL_SECONDS", 86400)
CLEANUP_INTERVAL = positive_setting("DRAFTFLOW_CLEANUP_INTERVAL_SECONDS", 300)
GENERATION_CAPACITY = positive_setting("DRAFTFLOW_GENERATION_CAPACITY", 2)
GENERATION_TIMEOUT = positive_setting("DRAFTFLOW_GENERATION_TIMEOUT_SECONDS", 240, float)
RUN_CAPACITY = positive_setting("DRAFTFLOW_RUN_CAPACITY", 64)
RUN_TTL = positive_setting("DRAFTFLOW_RUN_TTL_SECONDS", 3600)
