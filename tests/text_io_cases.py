"""Shared raw inputs for text I/O comparisons under docs/protocol/operator.md."""

import csv
from hashlib import sha256
from io import StringIO
from typing import NamedTuple


class Table(NamedTuple):
    text: str
    features: tuple = ("x",)
    annotations: tuple = ("id",)
    suffix: str = ".txt"
    delimiter: str = "\t"
    header: bool = True
    delegate: str | None = None
    names: tuple = ()

    def records(self):
        rows = csv.reader(StringIO(self.text.removeprefix("\ufeff"), newline=""),
                          delimiter=self.delimiter, strict=True)
        names = next(rows) if self.header else list(self.names)
        assert names and all(names) and len(set(names)) == len(names)
        assert set(self.features).isdisjoint(self.annotations)
        return [dict(zip(names, row, strict=True)) for row in rows]

    def reference(self):
        rows = self.records()
        assert rows

        def number(x):
            if not x:
                return None
            return int(x) if x.isdecimal() else float(x)

        return dict(data=[[number(r[k]) for k in self.features] for r in rows],
                    features=list(self.features),
                    annotations={k: [r[k] for r in rows] for k in self.annotations})

    @property
    def digest(self):
        return sha256(self.text.encode("utf8")).hexdigest()


# The source reader treats 'id' as a row label. In a numeric Form exported
# by to_csv, keep it as a selected annotation alongside positional row labels.
TABLES = {
    "default": Table("x\ty\n1\t2\n0\t4\n", ("x", "y"), ()),
    "tab": Table("id\tx\n甲\t1\n乙\t0\n", suffix=".tab"),
    "uppercase": Table("id\tx\r\nA\t-2.5\r\nB\t3e-2\r\n", suffix=".TXT", delegate=" CsV "),
    "tsv": Table("id\tx\nA\t-12\nB\t0", suffix=".tab", delegate=" tSv "),
    "comma": Table('id,x\n"甲,乙",1\n"西""北",2\n', delimiter=",", delegate="csv"),
    "semicolon": Table('id;x\n"A;B";1\nC;2\n', delimiter=";"),
    "no_header": Table("甲\t1\t2\n乙\t-1\t0\n", ("2", "1"), ("0",), header=False,
                       names=("0", "1", "2")),
    "unicode": Table('\ufeffid\t测量\t批次\r\n甲\t-12.5\t北\r\n乙\t.125\t南\r\n',
                     ("测量",), ("id", "批次")),
    "quotes": Table('id\tnote\tx\r\n"a\tb"\t"内""引号"\t1\r\n末\t"换\n行"\t2\r\n',
                    annotations=("id", "note")),
    "crlf": Table('id,note,x\r\n"A\r\nB","X\rY",1\r\nC,"  ",0\r\n',
                  annotations=("id", "note"), delimiter=","),
    "reordered": Table("y\tid\tunused\tx\tbatch\tnote\n1\tA\t99\t2\teast\t甲\n3\tB\t98\t4\twest\t乙\n",
                       ("x", "y"), ("id", "note", "batch")),
    "missing": Table("id\tx\ty\nA\t0\t\nB\t\t7\nC\t\t\n", ("x", "y")),
    "leading_zero": Table("id\tx\n001\t0\n1\t1\n010\t2\n"),
    "duplicate_id": Table("id\tx\nsame\t0\nsame\t1\nlast\t2\n", delegate="tsv"),
    "empty_id": Table("id\tx\n\t-1\nA\t0\n"),
    "na_id": Table("id\tx\nNA\t-1\nN/A\t0\nNULL\t9\n"),
    "numeric_info": Table("id\tbatch\tx\nA\t001\t1\nB\t1\t2\nC\t010\t3\n",
                          annotations=("id", "batch"), delegate="tsv"),
    "na_info": Table("id\tgroup\tx\nA\tNA\t1\nB\tNULL\t2\nC\t\t3\n", annotations=("id", "group")),
    "exponent_info": Table("id,code,x\nA,1e3,0\nB,1000,1\n", annotations=("id", "code"), delimiter=","),
    "large_integer": Table("id\tx\nA\t9007199254740993\nB\t9007199254740992\n"),
    "adjacent": Table("id\tx\nA\t0.30000000000000004\nB\t0.3\n"),
    "sign": Table("id\tx\nA\t-0.0\nB\t0.0\nC\t-1.0\n"),
}


# Malformed records are intentionally kept out of Table.reference().
MALFORMED = {
    "duplicate_header": "id\tx\tx\nA\t1\t2\n",
    "empty_header": "id\t\tx\nA\t1\t2\n",
    "short": "id\tx\ty\nA\t1\t2\nB\t3\n",
    "wide": "id\tx\nA\t1\t2\nB\t3\t4\n",
    "no_rows": "id\tx\n",
    "empty": "",
    "unclosed": 'id\tx\n"unfinished\t1\n',
}
