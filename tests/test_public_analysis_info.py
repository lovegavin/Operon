"""Complete audited field graphs under docs/protocol/{operator,capsule-run}.md."""

import pytest

from field_analysis import camera, penguin_pairs, spray_contrasts, tooth_probabilities
from field_classification import penguin_partitions, penguin_scores
from field_formats import forest_regions, reordered_scores, sparse_matrix
from field_ratings import paired_ratings, pooled_ratings
from field_statistics import abalone_moments, chick_blocks, matched_tables, penguin_groups, spray_groups, tooth_tables
from test_official_form_formats import official, workspace
from test_public_field_info import run_field_case, run_field_rejection


@pytest.mark.parametrize("case_fn", [paired_ratings, pooled_ratings, penguin_pairs,
                                     spray_contrasts, tooth_probabilities, camera,
                                     penguin_partitions, penguin_scores, penguin_groups, spray_groups,
                                     chick_blocks, abalone_moments, tooth_tables, matched_tables,
                                     forest_regions, reordered_scores, sparse_matrix])
def test_analysis_observations(case_fn, workspace, tmp_path, record_property):
    run_field_case(case_fn(), workspace, tmp_path, record_property)


def test_full_camera_size_limit(workspace, tmp_path, record_property):
    run_field_rejection(*camera(full=True), workspace, tmp_path, record_property)


def test_unrepresentable_abalone_tail(workspace, tmp_path, record_property):
    run_field_rejection(*abalone_moments(extreme=True), workspace, tmp_path, record_property)


@pytest.mark.parametrize("mode", ["first_pair", "tiny_tail", "missing_position", "region", "count_type", "statistic"])
def test_analysis_comparison_rejects_drift(mode):
    from copy import deepcopy
    from test_public_field_info import _compare

    if mode in ("first_pair", "missing_position"):
        entry = penguin_pairs().expected["partial"]
    elif mode == "region":
        entry = forest_regions().expected["regions"]
    elif mode == "count_type":
        entry = penguin_partitions().expected["pair_confusion_matrix"]
    else:
        entry = abalone_moments().expected["jarque_bera"]
    log = entry.get("log_port", "summary")
    reply = deepcopy({"form": entry["form"], log: entry["summary"]})
    _compare(entry, reply)
    if mode == "first_pair":
        reply[log]["sample_ids"].reverse()
    elif mode == "missing_position":
        reply[log]["excluded"]["right"].reverse()
    elif mode == "region":
        reply[log][0]["group"] = "Unknown"
    elif mode == "count_type":
        reply["form"]["data"][0][0] = float(reply["form"]["data"][0][0])
    elif mode == "tiny_tail":
        reply["form"]["data"][0][0] *= 2
    else:
        reply[log]["values"][0] += .1
    with pytest.raises(AssertionError):
        _compare(entry, reply)
