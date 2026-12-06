"""FIX-062/063: readers must keep missing values missing and read mzData 1.05 cv names."""
from pathlib import Path

import numpy as np
import pandas as pd

from src.reader.readers._table_common import encode_frame
from src.reader.readers.mzdata_reader import MzdataReader


def test_text_column_keeps_missing_as_nan():
    frame = pd.DataFrame({"a": [1.0, np.nan, 3.0], "b": ["x", "", "y"]})
    data, cols, encoders = encode_frame(frame, {}, "unit")
    assert cols == ["a", "b"]
    assert data.shape == (3, 2)
    assert np.isnan(data[1, 0]) and np.isnan(data[1, 1])
    assert data[0, 0] == 1.0 and data[2, 0] == 3.0
    assert data[0, 1] == 0.0 and data[2, 1] == 1.0
    assert encoders["b"].mapping == {"x": 0, "y": 1}


def test_all_missing_column_is_not_encoded():
    frame = pd.DataFrame({"a": [np.nan, np.nan], "b": ["", None]})
    data, cols, encoders = encode_frame(frame, {}, "unit")
    assert cols == ["a", "b"]
    assert np.isnan(data).all()
    assert encoders == {}


MZDATA = """<?xml version="1.0" encoding="UTF-8"?>
<mzData version="1.05" xmlns="http://www.mzdata.org/schema/1.05">
  <spectrumList count="1">
    <spectrum id="S1">
      <spectrumDesc>
        <spectrumSettings>
          <spectrumInstrument msLevel="2" mzRangeStart="100.0" mzRangeStop="2000.0">
            <cvParam name="TimeInSeconds" value="12.5"/>
          </spectrumInstrument>
        </spectrumSettings>
        <precursorList count="1">
          <precursor>
            <ion mz="445.3" charge="2"/>
          </precursor>
        </precursorList>
      </spectrumDesc>
      <mzArrayBinary/>
      <intenArrayBinary/>
      <cvParam name="Polarity" value="Positive"/>
      <cvParam name="number of peaks" value="3"/>
    </spectrum>
  </spectrumList>
</mzData>
"""


def test_mzdata_reads_nested_instrument_and_compact_cv_names(tmp_path: Path):
    path = tmp_path / "sample.mzdata"
    path.write_text(MZDATA, encoding="utf-8")
    form = MzdataReader().read(path, ["spectrum", "feature"], {"spectrum": "builtin", "feature": "auto"})
    data = np.asarray(form.data, dtype=float)
    assert data.shape[1] == 11
    row = data[0]
    assert row[1] == 2.0          # ms_level from nested spectrumInstrument
    assert row[2] == 12.5         # TimeInSeconds
    assert row[3] == 445.3        # precursor mz
    assert row[4] == 2.0          # precursor charge
    assert row[5] == 3.0          # number of peaks
    assert row[8] == 100.0 and row[9] == 2000.0
    # polarity is the last column and must encode the value of the cv, not its name
    assert form.info["encoders"]["feature"]["polarity"].mapping == {"positive": 0}
