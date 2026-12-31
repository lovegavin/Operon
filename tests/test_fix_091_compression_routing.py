"""Compression routing: a wrapper must never silently change the Reader."""
from __future__ import annotations

from operonsi.file_formats import (
    COMPRESSION_SUFFIXES,
    compression_extensions,
    primary_ext,
    reader_extensions,
    uncompressed_path,
)

PLAIN = {'id': 'BedReader', 'extensions': ['.bed'], 'handles_compression': False}
SELF = {'id': 'MtxReader', 'extensions': ['.mtx'], 'handles_compression': True}
DECLARED = {
    'id': 'GzipReader', 'extensions': ['.tsv'], 'handles_compression': True,
    'file_input': {'compression': ['.gz']},
}
NARROW = {
    'id': 'BzReader', 'extensions': ['.bed'], 'handles_compression': False,
    'file_input': {'compression': ['.bz2']},
}


def test_a_plain_reader_accepts_every_wrapper_the_framework_can_strip():
    assert list(compression_extensions(PLAIN)) == ['.gz', '.bz2', '.xz']
    assert set(reader_extensions(PLAIN)) == {
        '.bed', '.bed.gz', '.bed.bz2', '.bed.xz',
    }


def test_a_self_unwrapping_reader_must_declare_its_compression():
    assert compression_extensions(SELF) == []
    assert reader_extensions(SELF) == ['.mtx']


def test_a_declared_compression_round_trips():
    assert compression_extensions(DECLARED) == ['.gz']
    assert reader_extensions(DECLARED) == ['.tsv', '.tsv.gz']


def test_an_explicit_narrowing_wins_over_the_default():
    assert compression_extensions(NARROW) == ['.bz2']
    assert '.bed.gz' not in reader_extensions(NARROW)
    assert reader_extensions(NARROW) == ['.bed', '.bed.bz2']


def test_uncompressed_path_and_primary_ext_see_through_wrappers():
    assert uncompressed_path('a.bed.gz').name == 'a.bed'
    assert uncompressed_path('a.mtx').name == 'a.mtx'
    assert primary_ext('a.bed.bz2') == '.bed'
    assert '.zst' in COMPRESSION_SUFFIXES
