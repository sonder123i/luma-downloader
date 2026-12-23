"""Name registry for the project-side parity127 end-to-end regression suite.

Every scenario is declared exactly once here.  Wrappers and the group runner
resolve modules, case functions and report names from this single table so
the stable 7 + fixed 7 + attachment 2 = 16 scenarios can be selected, listed
and de-duplicated by case name without touching any temporary directory.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"
FIXTURES = TESTS / "parity127_fixtures"

CASES_STABLE = FIXTURES / "cases_stable.py"
CASES_FIXED = FIXTURES / "cases_fixed.py"
CASES_ATTACHMENTS = FIXTURES / "cases_attachments.py"
CASES_B3 = FIXTURES / "cases_b3.py"

STABLE_CASES = (
    "case_select_b_enqueue_produces_b_file",
    "case_select_b_tier_of_a_rejected",
    "case_standalone_subtitle_mode",
    "case_standalone_cover_mode",
    "case_standalone_audio_mp3",
    "case_naming_template_selected_b",
    "case_restart_survives",
)

FIXED_CASES = (
    "case_main_card_follows_selected_episode",
    "case_inspect_only_b_uses_b_metadata",
    "case_save_current_cover_targets_selected_b",
    "case_danmaku_area_50_is_applied",
    "case_switching_to_audio_keeps_video_chips_reachable",
    "case_audio_mode_does_not_stick_to_new_link",
    "case_option_memory_across_restart",
)

ATTACHMENT_CASES = (
    "case_attachment_controls_exist_and_enqueue_children_for_selected_b",
    "case_attachments_disabled_for_unavailable_resources",
)

# B3 (queue retry / embedded subtitle) acceptance added on 2026-12-21; kept as
# a separate suite so the original 16 scenario identities are unchanged.
B3_CASES = (
    "case_b3_embedded_subtitle_mkv_for_selected_b",
    "case_b3_embed_disabled_without_subtitle_capability",
    "case_b3_restart_retry_only_failed_attachment",
    "case_b3_cancelled_attachment_not_revived",
)

SUITES = {
    "stable": {"cases_file": CASES_STABLE, "cases": STABLE_CASES,
               "module": "tests.test_parity127_e2e", "prefix": "Test_"},
    "fixed": {"cases_file": CASES_FIXED, "cases": FIXED_CASES,
              "module": "tests.test_parity127_e2e_fixed", "prefix": "Fixed_"},
    "attachments": {"cases_file": CASES_ATTACHMENTS, "cases": ATTACHMENT_CASES,
                    "module": "tests.test_parity127_e2e_attachments", "prefix": "Attachment_"},
    "b3": {"cases_file": CASES_B3, "cases": B3_CASES,
           "module": "tests.test_parity127_e2e_b3", "prefix": "B3_"},
}

# The original 16 scenarios (stable 7 + fixed 7 + attachments 2).
ALL_ORDER = ("stable", "fixed", "attachments")
# New suites that are reported alongside but are not part of the original 16.
NEW_ORDER = ("b3",)


def class_name(case: str, suite: str) -> str:
    return SUITES[suite]["prefix"] + case.removeprefix("case_")


def all_cases() -> list[tuple[str, str]]:
    """(suite, case) pairs in canonical order; duplicate case names are an error."""
    seen: dict[str, str] = {}
    ordered: list[tuple[str, str]] = []
    for suite in ALL_ORDER:
        for case in SUITES[suite]["cases"]:
            if case in seen:
                raise RuntimeError(f"duplicate case name {case} in suites {seen[case]} and {suite}")
            seen[case] = suite
            ordered.append((suite, case))
    return ordered


def resolve_only(token: str, suites: list[str] | None = None) -> list[tuple[str, str]]:
    """Resolve a class name, case name or suffix to (suite, case) pairs."""
    selected = suites or list(ALL_ORDER)
    token = token.strip()
    matches: list[tuple[str, str]] = []
    for suite in selected:
        for case in SUITES[suite]["cases"]:
            cls = class_name(case, suite)
            short = case.removeprefix("case_")
            if token in {case, cls, short}:
                matches.append((suite, case))
    if not matches:
        for suite in selected:
            for case in SUITES[suite]["cases"]:
                cls = class_name(case, suite)
                if token in cls or token in case:
                    matches.append((suite, case))
    return matches
