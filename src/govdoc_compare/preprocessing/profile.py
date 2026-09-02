"""组装当前已批准的 GovDoc Pipeline。"""

from importlib.metadata import version as distribution_version

from mdpolish import Pipeline

from govdoc_compare.preprocessing.modifiers import (
    build_m05_modifier,
    build_m07_modifier,
    build_m11_modifier,
    build_m17_modifier,
    build_m18a_modifier,
    build_m18b_modifier,
    build_m18c_modifier,
    build_m18d_modifier,
    build_m19_modifier,
)

PROFILE_ID = "govdoc-v1"
PROFILE_VERSION = "1.0.0"
MDPOLISH_VERSION = "0.7.0"


def require_supported_mdpolish() -> None:
    """Fail before preprocessing when the runtime library identity drifted."""
    installed = distribution_version("mdpolish")
    if installed != MDPOLISH_VERSION:
        raise RuntimeError(
            f"{PROFILE_ID} requires mdpolish {MDPOLISH_VERSION}, got {installed}"
        )


def build_pipeline() -> Pipeline:
    """返回当前已批准的 Compare 核心清洗 Pipeline。"""
    require_supported_mdpolish()
    return Pipeline(
        (
            build_m05_modifier(),
            build_m17_modifier(),
            build_m18c_modifier(),
            build_m18b_modifier(),
            build_m18a_modifier(),
            build_m18d_modifier(),
            build_m11_modifier(),
            build_m19_modifier(),
            build_m07_modifier(),
        )
    )
