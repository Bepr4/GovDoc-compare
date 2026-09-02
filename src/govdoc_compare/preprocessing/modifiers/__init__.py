"""Modifier factories frozen by preprocessing profile ``govdoc-v1``."""

from .m05_unwrap_center_div import build_m05_modifier
from .m07_unescape_hyphen import build_m07_modifier
from .m11_remove_high_confidence_toc_blocks import build_m11_modifier
from .m17_remove_known_template_pollution import build_m17_modifier
from .m18a_remove_low_diversity_cycle import build_m18a_modifier
from .m18b_remove_visual_fill import build_m18b_modifier
from .m18c_remove_repeated_latex_visual import build_m18c_modifier
from .m18d_remove_repeated_html_table_rows import build_m18d_modifier
from .m19_unescape_plain_punctuation import build_m19_modifier

__all__ = [
    "build_m05_modifier",
    "build_m07_modifier",
    "build_m11_modifier",
    "build_m17_modifier",
    "build_m18a_modifier",
    "build_m18b_modifier",
    "build_m18c_modifier",
    "build_m18d_modifier",
    "build_m19_modifier",
]
