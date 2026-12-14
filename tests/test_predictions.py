"""The math behind a Predictions question: the ROC AUC by rank, and the curve
that turns a Course's AUCs into points. The commands that use them are tested
end to end in test_predictions_command.py."""

import pytest

from canvas_connector.predictions import CurveSettings, Result, curve, roc_auc


# --- ROC AUC --------------------------------------------------------------------


def test_auc_matches_the_textbook_four_point_example() -> None:
    assert roc_auc([0, 0, 1, 1], [0.1, 0.4, 0.35, 0.8]) == pytest.approx(0.75)


def test_auc_counts_a_tie_between_classes_as_half() -> None:
    assert roc_auc([0, 1], [0.5, 0.5]) == pytest.approx(0.5)
    assert roc_auc([0, 0, 1, 1], [0.2, 0.6, 0.6, 0.9]) == pytest.approx(0.875)


def test_auc_of_a_perfect_and_an_inverted_ranking() -> None:
    assert roc_auc([0, 0, 1], [0.2, 0.2, 0.9]) == pytest.approx(1.0)
    assert roc_auc([1, 1, 0], [0.2, 0.2, 0.9]) == pytest.approx(0.0)


def test_auc_needs_both_classes() -> None:
    with pytest.raises(ValueError):
        roc_auc([1, 1], [0.2, 0.3])


# --- The curve --------------------------------------------------------------------


def scored(auc: float, penalty: int = 0, status: str = "valid") -> Result:
    return Result(status, auc, penalty)


def test_curve_anchor_points_best_is_top_average_is_base() -> None:
    found = curve({"a": scored(0.9), "b": scored(0.8), "c": scored(0.7)})
    assert found.average == pytest.approx(0.8)
    assert found.best == pytest.approx(0.9)
    assert found.scores == {"a": 30, "b": 25, "c": 20}


def test_curve_floors_a_low_auc_at_15_and_caps_at_30() -> None:
    # average 0.8, best 0.9: 0.5 curves to 25 + 5 * -3 = 10, floored at 15.
    found = curve({"c": scored(0.5)}, frozen=(0.8, 0.9))
    assert found.scores["c"] == 15
    frozen = curve({"a": scored(0.95)}, frozen=(0.8, 0.9))
    assert frozen.scores["a"] == 30


def test_the_format_penalty_comes_off_after_the_curve_and_the_floor_still_holds() -> None:
    # average 0.8, best 0.9: 0.61 curves to 25 + 5 * -1.9 = 15.5, and 0.9 to 30.
    found = curve({"top": scored(0.9, 2, "recovered"), "low": scored(0.61, 2)}, frozen=(0.8, 0.9))
    assert found.scores["top"] == 28
    assert found.scores["low"] == 15, "15.5 less 2 is floored at 15, not 13.5"


def test_unrecoverable_gets_15_and_missing_gets_0() -> None:
    found = curve({"a": scored(0.9), "b": scored(0.7), "u": Result("unrecoverable", None, 0),
                   "m": Result("missing", None, 0)})
    assert found.scores["u"] == 15
    assert found.scores["m"] == 0


def test_average_and_best_come_from_every_student_with_an_auc() -> None:
    found = curve({"a": scored(0.9), "b": scored(0.6, 2, "recovered"), "u": Result("unrecoverable", None, 0),
                   "m": Result("missing", None, 0)})
    assert found.average == pytest.approx(0.75)
    assert found.best == pytest.approx(0.9)


def test_all_equal_aucs_score_base_less_any_penalty() -> None:
    found = curve({"a": scored(0.8), "b": scored(0.8), "c": scored(0.8, 2)})
    assert found.scores == {"a": 25, "b": 25, "c": 23}


def test_scores_are_rounded_to_four_decimals() -> None:
    # average 0.8, best 0.9: 0.8123456 curves to 25 + 5 * 0.123456 = 25.61728.
    found = curve({"a": scored(0.8123456)}, frozen=(0.8, 0.9))
    assert found.scores["a"] == 25.6173


def test_the_curve_numbers_are_settings_for_another_competition() -> None:
    settings = CurveSettings(base=8, spread=2, floor=5, top=10, unrecoverable=5, penalty_points=1)
    found = curve({"a": scored(0.9), "b": scored(0.8, 1), "c": scored(0.7), "u": Result("unrecoverable", None, 0)},
                  settings)
    assert found.scores == {"a": 10, "b": 7, "c": 6, "u": 5}


def test_a_frozen_curve_needs_best_above_average() -> None:
    with pytest.raises(ValueError):
        curve({"a": scored(0.9)}, frozen=(0.9, 0.8))


# --- The cutoff: a good model never scores below base ------------------------------


def test_an_auc_at_or_above_the_cutoff_scores_at_least_base() -> None:
    # average 0.8, best 0.9: 0.75 curves to 22.5 and 0.7 to 20; with a 0.75 cutoff
    # the first is raised to 25 and the second, below the cutoff, keeps its 20.
    settings = CurveSettings(cutoff=0.75)
    found = curve({"at": scored(0.75), "below": scored(0.7)}, settings, frozen=(0.8, 0.9))
    assert found.scores == {"at": 25, "below": 20}


def test_the_cutoff_leaves_scores_above_base_alone() -> None:
    found = curve({"a": scored(0.85), "b": scored(0.9)}, CurveSettings(cutoff=0.75), frozen=(0.8, 0.9))
    assert found.scores == {"a": 27.5, "b": 30}


def test_the_format_penalty_comes_off_after_the_cutoff() -> None:
    # 0.76 curves to 23, raised to 25 by the cutoff, less 2: 23.
    found = curve({"a": scored(0.76, 2)}, CurveSettings(cutoff=0.75), frozen=(0.8, 0.9))
    assert found.scores == {"a": 23}


def test_a_waived_format_penalty_takes_nothing_off() -> None:
    # 0.76 curves to 23, raised to 25 by the cutoff; with the penalty waived it keeps 25.
    found = curve({"a": scored(0.76, 2), "b": scored(0.85, 2)}, CurveSettings(cutoff=0.75, waive_penalty=True),
                  frozen=(0.8, 0.9))
    assert found.scores == {"a": 25, "b": 27.5}


def test_with_no_cutoff_the_published_formula_is_unchanged() -> None:
    assert CurveSettings().cutoff is None
    found = curve({"a": scored(0.75)}, frozen=(0.8, 0.9))
    assert found.scores == {"a": 22.5}
