"""Frozen-plan tests using only synthetic text tables."""

import hashlib
import json
import unittest
from copy import deepcopy

from operon.capsules.frozen import freeze, verify


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def repack(files):
    manifest = {key: digest(value) for key, value in files.items()}
    return {"files": files, "manifest": manifest, "capsule_id": "cap_" + digest(canonical(manifest))}


KEY = ("table.copy", "1.0.0")
SOURCE = ('raise AssertionError("source executed")\r\n'
          'def run(inputs, params):\r\n    return {"out": inputs["csv"]}\r\n')


class FrozenTests(unittest.TestCase):
    def setUp(self):
        self.metadata = {"name": KEY[0], "version": KEY[1], "inputs": {"csv": "text"},
                         "outputs": {"out": "text"}, "parameters": {}, "environment": [], "assets": []}
        self.operators = {KEY: (self.metadata, SOURCE), ("unused", "7"): ({}, "not python")}
        self.inputs = {"data": "\ufeffitem,price\r\n\u8336,2\r\n", "DATA": "item,price\nwater,3\n"}
        self.graph = {
            "graph_id": "prices", "name": "\u4ef7\u683c",
            "inputs": {key: {"type": "text", "file": "prices.csv"} for key in self.inputs},
            "nodes": [{"id": node, "operator": {"name": KEY[0], "version": KEY[1]},
                       "inputs": {"csv": "input." + key}, "params": {}}
                      for node, key in zip(("b", "a"), self.inputs)],
            "outputs": {"first": "b.out", "second": "a.out"},
        }
        self.plan = freeze(self.graph, self.inputs, self.operators)
        self.files = self.plan["files"]
        self.meta = next(k for k in self.files if k.endswith("/operator.json"))
        self.source = next(k for k in self.files if k.endswith("/operator.py"))

    def test_deterministic_exact_snapshot_and_no_execution(self):
        self.assertEqual(self.plan, repack(self.files))
        self.assertEqual(len(self.files), 6)
        self.assertEqual(len({path.casefold() for path in self.files}), 6)
        self.assertEqual(json.loads(self.files["asset-plan.json"])["operators"], {KEY[0]: []})
        self.assertEqual(self.files[self.meta], canonical(self.metadata))
        self.assertEqual(self.files[self.source], SOURCE)
        self.assertEqual([n["id"] for n in self.graph["nodes"]], ["b", "a"])
        self.graph["nodes"].reverse()
        self.assertEqual(self.files["graph.json"], canonical(self.graph))
        self.assertEqual(verify(json.loads(json.dumps(self.plan))),
                         (self.graph, self.inputs, {KEY: (self.metadata, SOURCE)}))
        self.assertEqual(self.plan, freeze(dict(reversed(self.graph.items())), self.inputs,
                                           {KEY: (dict(reversed(self.metadata.items())), SOURCE)}))

    def test_no_mutable_aliases_or_library_dependency(self):
        original = deepcopy(self.plan)
        self.graph["nodes"].clear()
        self.inputs.clear()
        self.metadata.clear()
        self.operators.clear()
        graph, inputs, operators = verify(self.plan)
        graph["inputs"].clear()
        inputs.clear()
        operators[KEY][0]["outputs"].clear()
        self.assertEqual(self.plan, original)
        self.assertEqual(freeze(*verify(self.plan)), original)

    def test_identity_covers_all_content_and_revision_is_graph_only(self):
        identities = {self.plan["capsule_id"]}
        for path, text in self.files.items():
            identities.add(repack({**self.files, path: text + " "})["capsule_id"])
        self.assertEqual(len(identities), 1 + len(self.files))
        other = freeze(self.graph, {**self.inputs, "data": "item,price\npen,1"}, self.operators)
        self.assertNotEqual(other["capsule_id"], self.plan["capsule_id"])
        self.assertEqual(other["manifest"]["graph.json"], self.plan["manifest"]["graph.json"])
        self.graph["name"] = "updated"
        revised = freeze(self.graph, self.inputs, self.operators)
        self.assertNotEqual(revised["manifest"]["graph.json"], self.plan["manifest"]["graph.json"])

    def test_distinct_versions_are_not_collapsed(self):
        self.graph["nodes"][0]["operator"]["version"] = "2"
        key = (KEY[0], "2")
        self.operators[key] = ({**self.metadata, "version": "2"}, SOURCE + "# revised")
        plan = freeze(self.graph, self.inputs, self.operators)
        self.assertEqual(verify(plan)[2], {k: self.operators[k] for k in (KEY, key)})

    def test_reject_bad_inputs_missing_or_invalid_required_operators(self):
        for inputs in [None, {}, {**self.inputs, "extra": "x"}, {**self.inputs, "DATA": b"x"},
                       {**self.inputs, "data": "\ud800"}]:
            with self.subTest(inputs=inputs), self.assertRaises(ValueError):
                freeze(self.graph, inputs, self.operators)
        for operators in [None, {}, {KEY: None}, {KEY: (self.metadata,)}, {KEY: [self.metadata, SOURCE]},
                          {KEY: ({**self.metadata, "version": "2"}, SOURCE)},
                          {KEY: ({**self.metadata, "environment": ["unexpected"]}, SOURCE)}]:
            with self.subTest(operators=operators), self.assertRaises(ValueError):
                freeze(self.graph, self.inputs, operators)
        for source in [None, "", "# empty", "x = 1", "def run(:", "return\n" + SOURCE, SOURCE + "\0"]:
            with self.subTest(source=source), self.assertRaises(ValueError):
                freeze(self.graph, self.inputs, {KEY: (self.metadata, source)})

    def test_reject_bad_envelopes_and_tampered_digests(self):
        manifest = self.plan["manifest"]
        for bad in [None, {}, {**self.plan, "runs": []}, {**self.plan, "manifest": []},
                    {**self.plan, "files": {**self.files, 1: "x"}}, {**self.plan, "files": None},
                    {**self.plan, "capsule_id": self.plan["capsule_id"][:-1]},
                    {**self.plan, "manifest": {**manifest, "graph.json": manifest["graph.json"].upper()}},
                    {**self.plan, "manifest": {**manifest, "extra": digest("")}}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                verify(bad)
        for path, text in self.files.items():
            with self.subTest(path=path), self.assertRaises(ValueError):
                verify({**self.plan, "files": {**self.files, path: text + " "}})

    def test_entry_must_accept_connected_inputs_and_parameters_without_executing(self):
        for args in ("", "inputs", "inputs, *, params", "inputs, params, third", "inputs, params, *, other"):
            source = f"def run({args}): raise AssertionError('must not execute')"
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    freeze(self.graph, self.inputs, {KEY: (self.metadata, source)})
                with self.assertRaises(ValueError):
                    verify(repack({**self.files, self.source: source}))
        for args in ("inputs, params, /", "inputs, params, optional=None", "inputs, *rest", "*args"):
            source = f"def run({args}): raise AssertionError('must not execute')"
            with self.subTest(args=args):
                plan = freeze(self.graph, self.inputs, {KEY: (self.metadata, source)})
                self.assertEqual(verify(plan)[2][KEY][1], source)

    def test_reject_missing_extra_or_aliased_paths_even_with_new_digests(self):
        for path in self.files:
            with self.subTest(missing=path), self.assertRaises(ValueError):
                verify(repack({k: v for k, v in self.files.items() if k != path}))
        for path in ["../graph.json", "./graph.json", "/graph.json", "Graph.json", "runs/out.txt",
                     "operators/unused/operator.py", "inputs\\data", "inputs//data", "graph.json\0"]:
            with self.subTest(extra=path), self.assertRaises(ValueError):
                verify(repack({**self.files, path: "extra"}))

    def test_reject_noncanonical_or_invalid_content_even_with_new_digests(self):
        graph = self.files["graph.json"]
        metadata = self.files[self.meta]
        for path, text in [("graph.json", graph + "\n"), ("graph.json", canonical(self.graph)),
                           ("graph.json", graph.replace('"id":"a"', '"id":"z","id":"a"')),
                           ("graph.json", graph.replace("prices.csv", "../prices.csv")),
                           ("graph.json", graph.replace("input.DATA", "a.out")),
                           ("graph.json", "null"), ("graph.json", '{"inputs":{},"nodes":[{}]}'),
                           (self.meta, metadata.replace('"assets":[]', '"assets":[1],"assets":[]')),
                           (self.meta, canonical({**self.metadata, "name": "other"})),
                           (self.meta, canonical({**self.metadata, "slot": "x"})),
                           (self.source, "def run(:")]:
            with self.subTest(path=path, text=text), self.assertRaises(ValueError):
                verify(repack({**self.files, path: text}))
