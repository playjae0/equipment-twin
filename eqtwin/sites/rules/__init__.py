"""규칙 resolver 묶음. default_rules()가 자리 id → 규칙 함수 표를 돌려준다."""
from __future__ import annotations

from typing import Callable, Dict

from . import sheet_rules as sr
from . import unit_rules as ur

RULES_VERSION = sr.RULES_VERSION


def _diag_rules() -> Dict[str, Callable]:
    from eqtwin.diag.rules import diag_rules
    return diag_rules()


def default_rules() -> Dict[str, Callable]:
    return {
        "S01": sr.s01_sheet_type, "S02": sr.s02_view_split, "S03": sr.s03_view_correspondence,
        "S04": sr.s04_scale_unit, "S05": sr.s05_line_roles, "S06": sr.s06_title_block,
        "S07": sr.s07_unit_boundary, "S09": sr.s09_bom_table, "S10": sr.s10_balloon_link,
        "S11": ur.s11_drawing_refs, "S12": sr.s12_repeat_units, "S13": ur.s13_shape_approx,
        "S14": ur.s14_dim_link, "S15": ur.s15_std_part, "S16": ur.s16_missing_dim,
        "S17": ur.s17_equipment_frame, "S18": ur.s18_unit_placement, "S19": ur.s19_parent_child,
        "S21": ur.s21_stroke, "S26": sr.s26_feasibility,
        **_diag_rules(),
    }
