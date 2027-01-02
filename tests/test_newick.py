"""Test Newick tree decoding under docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import random
import tempfile

import pytest

from operonsi.capsules import validation
from scripts import build_newick_library as lib
from scripts.verify_operator_assets import operators

NAME = "read_newick"
FIELDS = ["parent", "branch_length", "depth", "is_leaf"]
ORIGINALS = {
    "mp100.bme.nni.nwk": "9e1f5e56329f09e9b51d21eeb8337b532f83f3c5c5977d14d5d294c1dd3792c7",
    "mp100.bme.nwk": "b7ec40666ed9c93a161d00717f08205e1de5ee9745eeb3b95551fce7e38d4bef",
    "mp100.gme.nni.nwk": "675c3482986c0d7c16bc8c894ec8d9ba59e24cc9323da423896dd91577c61945",
    "mp100.gme.nwk": "1747f1d3f7687a9ddec95d5f21cfb4d306899461c7ca4f65289c5c284a0a1b00",
    "mp100.nj.nwk": "609a26dad35717e1d7b182403966c13d26bf6e149b6cc676d7d29383dd8e7d1d",
    "mp100.upgma.nwk": "7fc5829aac2cec7f10804de031aa3c341f01be6482972665b7af5f20579c730e",
}


def program():
    scope = {}
    exec(lib.source(NAME), scope)
    return scope["run"]


def examples():
    rng = random.Random(712345)
    for i in range(96):
        notes = []

        def comment(value):
            notes.append("["+value+"]")
            return notes[-1]

        def length():
            return rng.choice(["", "", ":0", ":-0.003", ":.2", ":3e-4", ":+2.", ":-2.3E+1", ":.53e-1"])

        def label(j):
            return [f"Node_{j}", f"'X_{j}'", f"'Q''s {j}'", f"'n,{j}()'", f"终点{j}", f"'{j}:a;'",
                    f"0{j}", f"'n[{j}]'", f"枝{j}"][j % 9]

        tips = []
        for j in range(2+i % 27):
            tag = label(j)
            if i % 4 == 0 and j == 0:
                tag += comment("n="+str(i))
            tips.append(tag+length())
        if i % 13 == 0:
            tips[1] = "Internal2:10"
        group = 0
        while len(tips) > 1:
            take = rng.randint(2, min(len(tips), 4))
            start = rng.randrange(len(tips)-take+1)
            label_ = "" if (group+i) % 3 else f"Group{group}"
            sep = ",\r\n" if i % 7 == 3 else ", "
            block = "("+sep.join(tips[start:start+take])+")"+label_+length()
            tips[start:start+take] = [block]
            group += 1
        prefix = comment("tree "+str(i)) if i % 3 == 0 else ""
        suffix = comment("end") if i % 6 == 2 else ""
        text = prefix+tips[0]+";"+suffix+"\n"
        notes = sorted(([text.index(q), q] for q in notes))
        params = [{"node_dim": "节点", "field_dim": "attribute"}, {}, {"node_dim": "taxon"}, {}][i % 4]
        yield f"generated_{i}", text.encode(), params, notes


def original_cases(cases):
    assert cases.keys() == ORIGINALS.keys()
    for key, h in ORIGINALS.items():
        content = cases[key]
        assert sha256(content).hexdigest() == h
        yield key, content, {}, []


def reference(source, comments):
    import dendropy

    with source.open("r", encoding="utf-8", newline="") as stream:
        tree = dendropy.Tree.get(file=stream, schema="newick", preserve_underscores=False,
                                suppress_leaf_node_taxa=True, suppress_internal_node_taxa=True)
    nodes = list(tree.postorder_node_iter())
    positions = {z: i for i, z in enumerate(nodes)}
    return dict(comments=comments, rows=[dict(label=z.label, depth=len(list(z.ancestor_iter())),
                parent=positions.get(z.parent_node), leaf=z.is_leaf(), length=z.edge_length) for z in nodes])


def expected(ref, params):
    a, b = params.get("node_dim", "node"), params.get("field_dim", "field")
    rows = ref["rows"]
    names = [r["label"] for r in rows]
    generated = []
    for i, r in enumerate(rows):
        if names[i] is None:
            assert not r["leaf"]
            key = f"Internal{i}"
            while key in names:
                key += "#"
            names[i] = key
            generated.append(key)
    assert all(s.strip() for s in names) and len(set(names)) == len(names)
    parents = [names[r["parent"]] if r["parent"] is not None else None for r in rows]
    codes = list(dict.fromkeys(p for p in parents if p is not None))
    matrix = [[None if p is None else codes.index(p), r["length"], r["depth"], int(r["leaf"])]
              for p, r in zip(parents, rows, strict=True)]
    frame = {"dims": [a, b], "labels": {a: {k: i for i, k in enumerate(names)},
             b: {k: i for i, k in enumerate(FIELDS)}}, "data": matrix, "axis_info": {},
             "info": {"missing_code": None, "encoders": {b: {"parent": dict(zip(codes, range(len(codes)), strict=True))}}}}
    return dict(form=frame, summary=dict(nodes=len(rows), leaves=sum(r["leaf"] for r in rows), root=names[-1],
                generated=generated, missing_lengths=sum(r["length"] is None for r in rows),
                negative_lengths=sum(r["length"] is not None and r["length"] < 0 for r in rows),
                max_depth=max(r["depth"] for r in rows), comments=ref["comments"]))


def negatives():
    for j, s in enumerate(["", " ", ";", "A;", "(:2,B);", "(A,,B);", "(A,);", "(,A);", "();", "(A);(B);", "(A)",
                           "(A);z", "(A,B);;", "(A", ")A(", "(());", "(A,B)X:Y;", "(A B,C);", "(A,'B'junk);",
                           "(A,A);", "(A_B,'A B');", "((x,y)q,(z,t)q);", "(A,B)A;", "(A,'');", "(A,___);",
                           "(A,' ');", "(A,'x);", "(A,'x\ny');", "(A,B;)", "(A]);", "(A)[;", "((A),B);[",
                           "(A,#\0);", "(A,\x01);", "(A:1[foo]2);", "(a,A)A;", "(A)(B);", "(A:B:C);", "(A\tB);",
                           "((A,B)X(C,D));", "(A,[c],C);", "(A,[x[B],C);", "(A)\nB C;", "(A:1):2:3;", "(A,B)R:;"]):
        yield f"syntax_{j}", dict(text=s), {}
    for j, value in enumerate(["", ".", "1e", "a", "0x1", "nan", "Inf", "-inf", "-NaN", "+", "-",
                               "01.20.3", "1e309", "1e-400", "-.1e-4000", "1_0", "'2'", "9 9", "0,"]):
        for k, pattern in enumerate(["(a:{},b);", "((a,b):{},c);", "(a,b)r:{};"]):
            yield f"length_{j}_{k}", dict(text=pattern.format(value)), {}
    for key in ("node_dim", "field_dim"):
        for j, value in enumerate(["", " ", "\n", "\0", False, None, 0, [], {}]):
            yield f"param_{key}_{j}", dict(text="(A,B);"), {key: value}
    for j, p in enumerate([{"other": "tag"}, {"node_dim": "field"}, {"field_dim": "node"},
                           {"node_dim": "a", "field_dim": "a"}]):
        yield f"options_{j}", dict(text="(A,B);"), p


def test_newick_preconditions():
    run = program()
    seen = set()
    for key, args, opts in negatives():
        prior = deepcopy((args, opts))
        with pytest.raises(ValueError, match="."):
            run(args, opts)
        assert (args, opts) == prior and key not in seen
        seen.add(key)
    assert len(seen) == 124
    for args in (None, [], {}, {"text": False}, {"text": 1}, {"text": None}, {"text": "(A);", "other": 1}):
        with pytest.raises(ValueError):
            run(args, {})


def test_newick_dendropy():
    pytest.importorskip("dendropy")
    run = program()
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "input.nwk"
        for key, raw, opts, comments in examples():
            path.write_bytes(raw)
            inputs = dict(text=raw.decode())
            before = deepcopy((inputs, opts))
            wanted = expected(reference(path, comments), opts)
            assert validation.canonical(run(inputs, opts)) == validation.canonical(wanted), key
            assert (inputs, opts) == before


def test_newick_coding():
    run = program()
    s = "[outer[inner]](('a,b':-0.0,A_B:1e-40),'Q''s':-2,Internal2)0.90:3.5;"
    out = run({"text": s}, {})
    assert out["form"]["labels"]["node"] == {"a,b": 0, "A B": 1, "Internal2#": 2, "Q's": 3, "Internal2": 4, "0.90": 5}
    assert out["form"]["info"]["encoders"] == {"field": {"parent": {"Internal2#": 0, "0.90": 1}}}
    assert out["form"]["data"] == [[0, 0., 2, 1], [0, 1e-40, 2, 1], [1, None, 1, 0],
                                   [1, -2., 1, 1], [1, None, 1, 1], [None, 3.5, 0, 0]]
    assert out["summary"]["comments"] == [[0, "[outer[inner]]"]]
    assert out["summary"]["generated"] == ["Internal2#"]


def test_newick_deep_tree():
    depth = 5000
    result = program()({"text": "("*depth+"tip"+")"*depth+";"}, {})
    assert result["summary"]["max_depth"] == depth and result["summary"]["nodes"] == depth+1
    assert result["form"]["data"][0] == [0, None, depth, 1]
    assert result["form"]["data"][-1] == [None, None, 0, 0]


def test_newick_packaged_files(tmp_path):
    (meta, files), = operators(lib.build(tmp_path))
    assert files["operator.py"] == lib.source(NAME) and meta == lib.metadata(NAME)
    key = meta["library_id"], meta["library_version"], meta["operator_id"]
    validation.check_files(key, (meta, files["operator.py"].decode()), files)
    cases = json.loads(files["validation.json"])["cases"]
    assert len(cases) == 102 and len({item["input"]["key"] for item in cases}) == 102
    run = program()
    for case in cases:
        src = case["input"]
        assert case["conclusion"] == "pass" and case["deviation"] == case["tolerance"] == 0
        assert case["expected"] == case["observed"] == expected(src["reference_table"], case["parameters"])
        assert case["observed"] == run(dict(text=src["text"]), case["parameters"])
        if src["key"] in ORIGINALS:
            assert sha256(src["text"].encode()).hexdigest() == ORIGINALS[src["key"]]
