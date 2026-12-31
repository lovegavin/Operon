"""Frozen-plan tests using only synthetic text tables."""

import hashlib
import json
import unittest
from historical_capsule import historical_plan
from scripts.build_operator_runtime import SHA256, runtime_declaration
from copy import deepcopy

from operonsi.capsules.frozen import asset_declarations, check_requirements, describe_verified, freeze, verify


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def repack(files):
    manifest = {key: digest(value) for key, value in files.items()}
    return {"files": files, "manifest": manifest, "capsule_id": "cap_" + digest(canonical(manifest))}


KEY = ("prices", "1.0.0", "table.copy")
SOURCE = ('raise AssertionError("source executed")\r\n'
          'def run(inputs, params):\r\n    raise AssertionError("must not execute")\r\n')


class FrozenTests(unittest.TestCase):
    def setUp(self):
        self.metadata = {"library_id": KEY[0], "library_version": KEY[1], "operator_id": KEY[2], "inputs": {"csv": "text"},
                         "outputs": {"out": "form"}, "parameters": {}, **runtime_declaration()}
        self.operators = {KEY: (self.metadata, SOURCE), ("other", "7.0.0", "unused"): ({}, "not python")}
        self.inputs = {"data": "\ufeffitem,price\r\n\u8336,2\r\n", "DATA": "item,price\nwater,3\n"}
        self.graph = {
            "graph_id": "prices", "name": "\u4ef7\u683c",
            "inputs": {key: {"type": "text", "file": "prices.csv"} for key in self.inputs},
            "nodes": [{"id": node, "operator": {"library_id": KEY[0], "library_version": KEY[1], "operator_id": KEY[2]},
                       "inputs": {"csv": "input." + key}, "params": {}}
                      for node, key in zip(("b", "a"), self.inputs)],
            "outputs": {},
        }
        self.plan = historical_plan(self.graph, self.inputs, self.operators)
        self.files = self.plan["files"]
        self.meta = next(k for k in self.files if k.endswith("/operator.json"))
        self.source = next(k for k in self.files if k.endswith("/operator.py"))

    def test_deterministic_exact_snapshot_and_no_execution(self):
        self.assertEqual(self.plan, repack(self.files))
        self.assertEqual(len(self.files), 7)
        self.assertEqual(len({path.casefold() for path in self.files}), 7)
        self.assertIn("prices@1.0.0:table.copy", self.files[self.meta.removesuffix(".json") + ".md"])
        self.assertEqual(json.loads(self.files["asset-plan.json"])["operators"], {
            "prices@1.0.0:table.copy": ["cpython_3_12_16_x86_64@any@" + SHA256]})
        self.assertEqual(self.files[self.meta], canonical(self.metadata))
        self.assertEqual(self.files[self.source], SOURCE)
        self.assertEqual([n["id"] for n in self.graph["nodes"]], ["b", "a"])
        self.graph["nodes"].reverse()
        self.assertEqual(self.files["graph.json"], canonical(self.graph))
        self.assertEqual(verify(json.loads(json.dumps(self.plan))),
                         (self.graph, self.inputs, {KEY: (self.metadata, SOURCE)}))
        self.assertEqual(self.plan, historical_plan(dict(reversed(self.graph.items())), self.inputs,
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
        other = historical_plan(self.graph, {**self.inputs, "data": "item,price\npen,1"}, self.operators)
        self.assertNotEqual(other["capsule_id"], self.plan["capsule_id"])
        self.assertEqual(other["manifest"]["graph.json"], self.plan["manifest"]["graph.json"])
        self.graph["name"] = "updated"
        revised = historical_plan(self.graph, self.inputs, self.operators)
        self.assertNotEqual(revised["manifest"]["graph.json"], self.plan["manifest"]["graph.json"])

    def test_distinct_versions_are_not_collapsed(self):
        self.graph["nodes"][0]["operator"]["library_version"] = "2.0.0"
        key = (KEY[0], "2.0.0", KEY[2])
        self.operators[key] = ({**self.metadata, "library_version": "2.0.0"}, SOURCE + "# revised")
        plan = historical_plan(self.graph, self.inputs, self.operators)
        self.assertEqual(verify(plan)[2], {k: self.operators[k] for k in (KEY, key)})

    def test_same_operator_id_in_two_libraries_keeps_exact_source_and_asset_bindings(self):
        other = ("other", KEY[1], KEY[2])
        self.graph["nodes"][0]["operator"]["library_id"] = other[0]
        self.operators[other] = ({**self.metadata, "library_id": other[0]}, SOURCE + "# second library")
        plan = historical_plan(self.graph, self.inputs, self.operators)
        graph, _, selected = verify(plan)
        self.assertEqual(selected, {k: self.operators[k] for k in (KEY, other)})
        for key, pair in selected.items():
            prefix = "operators/" + digest(canonical(key))
            self.assertEqual(plan["files"][prefix + "/operator.json"], canonical(pair[0]))
            self.assertEqual(plan["files"][prefix + "/operator.py"], pair[1])
        with self.assertRaisesRegex(ValueError, "validation evidence"):
            freeze(graph, self.inputs, self.operators)
        with self.assertRaisesRegex(ValueError, "validation evidence"):
            check_requirements(graph, self.operators)
        requirements = check_requirements(graph, selected)
        refs = [node["operator"] for node in reversed(graph["nodes"])]
        self.assertEqual(requirements["operators"], refs)
        preview = describe_verified(plan, graph, selected)
        self.assertEqual(preview["asset_plan"]["source"]["implementations"], {
            "other@1.0.0:table.copy": refs[0], "prices@1.0.0:table.copy": refs[1]})
        for item, ref in zip(preview["operators"], refs, strict=True):
            self.assertEqual({k: v for k, v in item.items() if k not in (
                "metadata", "metadata_file", "source_files", "documentation", "form_counts")}, ref)
            self.assertEqual(item["form_counts"], {"inputs": 0, "outputs": 1})
            self.assertIn(ref["library_id"] + "@1.0.0:table.copy", item["documentation"]["markdown"])
            self.assertEqual({k: item["metadata"][k] for k in ref}, ref)

    def test_legacy_or_forged_reference_rejected_despite_recalculated_digests(self):
        for ref in ({"name": KEY[2], "version": KEY[1]},
                    {"library_id": KEY[0], "library_version": KEY[1], "operator_id": KEY[2], "version": "1"},
                    {"library_id": "other", "library_version": KEY[1], "operator_id": KEY[2]}):
            graph = json.loads(self.files["graph.json"])
            graph["nodes"][0]["operator"] = ref
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                verify(repack({**self.files, "graph.json": canonical(graph)}))

    def test_inventory_rejects_mismatched_identity_despite_recalculated_digests(self):
        self.assertEqual(list(asset_declarations(self.plan)), [self.metadata['assets']])
        for change in ({"library_id": "other"}, {"library_version": "2.0.0"}, {"operator_id": "copy"},
                       {"version": KEY[1]}):
            invalid = repack({**self.files, self.meta: canonical({**self.metadata, **change})})
            for check in (verify, lambda plan: list(asset_declarations(plan))):
                with self.subTest(change=change, check=check), self.assertRaises(ValueError):
                    check(invalid)

    def test_reject_bad_inputs_missing_or_invalid_required_operators(self):
        for inputs in [None, {}, {**self.inputs, "extra": "x"}, {**self.inputs, "DATA": b"x"},
                       {**self.inputs, "data": "\ud800"}]:
            with self.subTest(inputs=inputs), self.assertRaises(ValueError):
                freeze(self.graph, inputs, self.operators)
        for operators in [None, {}, {KEY: None}, {KEY: (self.metadata,)}, {KEY: [self.metadata, SOURCE]},
                          {KEY: ({**self.metadata, "library_version": "2.0.0"}, SOURCE)},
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
                plan = historical_plan(self.graph, self.inputs, {KEY: (self.metadata, source)})
                self.assertEqual(verify(plan)[2][KEY][1], source)

    def test_reject_missing_extra_or_aliased_paths_even_with_new_digests(self):
        for path in self.files:
            if path.endswith("/operator.md"):
                # All descriptions absent is the historical plan, with a different identity.
                old = repack({k: v for k, v in self.files.items() if k != path})
                self.assertNotEqual(old["capsule_id"], self.plan["capsule_id"])
                self.assertEqual(verify(old), verify(self.plan))
                continue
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
                           (self.meta, metadata.replace('"assets":', '"assets":[1],"assets":')),
                           (self.meta, canonical({**self.metadata, "operator_id": "other"})),
                           (self.meta, canonical({**self.metadata, "slot": "x"})),
                           (self.source, "def run(:")]:
            with self.subTest(path=path, text=text), self.assertRaises(ValueError):
                verify(repack({**self.files, path: text}))
