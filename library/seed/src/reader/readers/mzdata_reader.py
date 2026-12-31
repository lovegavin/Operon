"""mzData 1.05 reader: one spectrum per row."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from src.core import Form, ReaderError
from src.reader.base import Reader
from ._xml20_common import attributes, descendants, frame_form, numeric


def _norm(text) -> str:
    """Lower-case and drop every non-alphanumeric character for cv matching."""
    return "".join(ch for ch in str(text or "").lower() if ch.isalnum())


class MzdataReader(Reader):
    provider = 'operonsi-readers'
    parameters_file = 'mzdata_reader.MzdataReader.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'MzdataReader',
     'version': '1.0.1',
     'kind': 'reader',
     'title': 'MzdataReader',
     'category': 'Data',
     'contracts': {'version': 1,
                   'inputs': [],
                   'output': {'version': 1,
                              'numeric': True,
                              'info': {'missing_code': {'type': ['number', 'null']},
                                       'encoders': {'type': 'object', 'optional': True}},
                              'dims': [],
                              'labels': [],
                              'parallel': [],
                              'ndim': 2,
                              'axis_fields': [],
                              'info_open': False}},
     'resources': {'memory_modes': ['full'], 'supports_cuda': False},
     'description': 'Reads .mzdata files.',
     'extensions': ['.mzdata'],
     'requires_siblings': [],
     'excludes_siblings': [],
     'handles_compression': False,
     'file_input': {'dims': ['spectrum', 'feature'],
                    'labels': {'spectrum': 'auto', 'feature': 'builtin'}}}

    def read(self, path: Path, dims: list, labels: dict, **args) -> Form:
        try:
            root = ET.parse(path).getroot()
        except (OSError, ET.ParseError) as exc:
            raise ReaderError(f"mzData reader: cannot parse {path}: {exc}") from exc
        records = []
        row_labels = []
        max_spectra = int(args.get("max_spectra", 100000))
        for spectrum in descendants(root, "spectrum"):
            if len(records) >= max_spectra:
                break
            attrs = attributes(spectrum)
            spectrum_id = attrs.get("id") or f"spectrum:{len(records)}"
            # mzData 1.05 nests spectrumInstrument under spectrumDesc/spectrumSettings,
            # so a direct-children lookup finds nothing and every instrument field
            # silently degrades to NaN/0.
            instrument = next(iter(descendants(spectrum, "spectrumInstrument")), None)
            iattrs = attributes(instrument) if instrument is not None else {}
            retention = float("nan")
            base_peak = float("nan")
            total_ion = float("nan")
            n_peaks = float("nan")
            polarity = ""
            for param in descendants(spectrum, "cvParam"):
                pattrs = attributes(param)
                # mzData 1.05 writes compact accession names ("TimeInSeconds",
                # "Polarity") while other writers spell them with spaces, so
                # normalise before matching keywords.
                name = _norm(pattrs.get("name", ""))
                value = pattrs.get("value")
                accession = str(pattrs.get("accession", ""))
                if "timeinminutes" in name:
                    retention = numeric(value) * 60.0
                elif "timeinseconds" in name or name == "time":
                    retention = numeric(value)
                elif "basepeakintensity" in name:
                    base_peak = numeric(value)
                elif "totalioncurrent" in name:
                    total_ion = numeric(value)
                elif "numberofpeaks" in name or "noofpeaks" in name:
                    n_peaks = numeric(value)
                elif "polarity" in name or accession in ("MS:1000465", "MS:1000130"):
                    lowered = _norm(value)
                    if "negative" in lowered:
                        polarity = "negative"
                    elif "positive" in lowered:
                        polarity = "positive"
            precursor_mz = float("nan")
            precursor_charge = float("nan")
            ion = next(iter(descendants(spectrum, "ion")), None)
            if ion is not None:
                iatts = attributes(ion)
                precursor_mz = numeric(iatts.get("mz"))
                precursor_charge = numeric(iatts.get("charge"))
            records.append({
                "spectrum_id": spectrum_id,
                "ms_level": numeric(iattrs.get("msLevel")),
                "retention_time": retention,
                "precursor_mz": precursor_mz,
                "precursor_charge": precursor_charge,
                "n_peaks": n_peaks,
                "base_peak_intensity": base_peak,
                "total_ion_current": total_ion,
                "low_mz": numeric(iattrs.get("mzRangeStart")),
                "high_mz": numeric(iattrs.get("mzRangeStop")),
                "polarity": polarity,
            })
            row_labels.append(spectrum_id)
        return frame_form(records, row_labels, dims, labels, "mzData", path,
                          args.get("encoders"), {})
