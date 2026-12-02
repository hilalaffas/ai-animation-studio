import os


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def episode_duration_limits() -> tuple[float, float]:
    """Allowed total episode length in seconds (EPISODE_MIN_SECONDS / EPISODE_MAX_SECONDS).

    Defaults are permissive (1 s .. 1 h) so short pilots and test clips can be assembled.
    Set EPISODE_MIN_SECONDS=300 and EPISODE_MAX_SECONDS=600 to enforce the 5-10 minute
    episode target from the roadmap.
    """
    minimum = _float_env("EPISODE_MIN_SECONDS", 1)
    maximum = _float_env("EPISODE_MAX_SECONDS", 3600)
    if minimum <= 0 or maximum < minimum:
        return 1.0, 3600.0
    return minimum, maximum
