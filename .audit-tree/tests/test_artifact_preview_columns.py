"""The artifact table preview must not drop columns it still advertises.

Regression for a hard-coded 12-column window in ``Service.preview``: a 20-column
composition table returned twelve values next to twenty column labels, so the
numbers could not be checked against the artifact itself.
"""
from pathlib import Path

import numpy as np
import pytest

from src.web.service import TABLE_PREVIEW_COLUMNS, JobService


def _preview(tmp_path: Path, values: np.ndarray, labels: dict | None = None):
    path = tmp_path / 'data.npy'
    np.save(path, values)
    service = object.__new__(JobService)
    service.artifact = lambda key, artifact_id: (path, {'kind': 'array'})
    service._artifact_labels = lambda value: labels
    return JobService.preview(service, 'job', 'artifact', offset=0, limit=100)


def test_every_value_is_returned_with_its_column(tmp_path):
    labels = {'dims': ['residue', 'residue_type'],
              'labels': {'residue': ['sp|P0CG48|UBC_HUMAN'], 'residue_type': ['A', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'K', 'L',
                                                                                'M', 'N', 'P', 'Q', 'R', 'S', 'T', 'V', 'W', 'Y']}}
    values = np.array([[2, 0, 5, 6, 2, 6, 1, 7, 7, 9, 1, 2, 3, 6, 4, 3, 7, 4, 0, 1]], dtype=np.float32)
    table = _preview(tmp_path, values, labels)
    assert len(table['columns']) == 20
    assert table['rows'][0] == values[0].tolist()


def test_a_wide_artifact_is_capped_consistently(tmp_path):
    values = np.arange(3 * 100, dtype=np.float32).reshape(3, 100)
    table = _preview(tmp_path, values)
    assert len(table['columns']) == TABLE_PREVIEW_COLUMNS
    assert all(len(row) == TABLE_PREVIEW_COLUMNS for row in table['rows'])
    assert table['rows'][0] == values[0][:TABLE_PREVIEW_COLUMNS].tolist()
