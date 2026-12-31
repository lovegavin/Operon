"""Static mineral coordinates, restricted to source comparisons under docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
from importlib import import_module
from importlib.metadata import version
import inspect
import json
from pathlib import Path

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import ReaderError
from test_source_file_measurements import _labels, _sha
from test_source_observation_measurements import _pack


XYZ, GRO = "XyzReader", "GroReader"
SIC, NISB = "1010995", "1010930"
# Public-domain CIF files from ase-3.30.0-py3-none-any.whl, test/testdata/minerals.
MINERALS = {
    SIC: ("Braekken, H. (1930), Z. Kristallogr. 75, 572-573", "Si4C4",
          "a62ba809cad446c2e7adc11e011f46e122f0c88a65a0356d853b34f4baf0a4c1"),
    NISB: ("Alsen, N. (1925), Geol. Foren. Stockholm Forh. 47, 19-73", "Ni2Sb2",
           "86dba2caa5db47190d7d8adad9a249c33c7a82b54b8da04a457c239c1ab1dadf"),
}
FORMATS = {XYZ: "xyz", GRO: "gromacs"}
AXES = ["atom", "feature"]
COMMON = ("bad_count", "truncated", "zero_count", "short_record", "nonnumeric", "infinite", "nan",
          "overlong", "trailing_data", "invalid_labels", "invalid_dims", "wrong_encoders",
          "wrong_dim", "repeated_dim", "empty_dim", "short_labels", "duplicate_position", "bool_position")
SPECIAL = {XYZ: ("unknown_symbol", "no_standard_weight"),
           GRO: ("bad_serial", "missing_box", "short_box", "invalid_box", "infinite_box", "unsupported_encoder")}
ATOL = 1e-12


def _digest(obj):
    return sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode()).hexdigest()


def _entry(name):
    index = SEED / "reader_index.json"
    entry, = (r for r in json.loads(index.read_bytes()) if r["id"] == name)
    module, cls = entry["entry_point"].split(":")
    reader = getattr(import_module(module), cls)()
    source = Path(inspect.getfile(type(reader))).resolve()
    assert source == SEED / entry["doc"]
    assert reader.definition["id"] == name and reader.definition["version"] == entry["version"]
    assert reader.definition["file_input"] == dict(dims=AXES, labels=dict(atom="auto", feature="builtin"))
    parameters = source.parent / reader.parameters_file
    assert set(json.loads(parameters.read_bytes())["properties"]) == {"encoders"}
    dependencies = {}
    for key in (module, "src.reader.readers._encoder", "src.reader.readers._labels",
                "src.reader.readers._table_common", "src.core.numeric", "src.reader.base", "src.core.forms.form"):
        path = Path(inspect.getfile(import_module(key))).resolve()
        assert path == (SEED if key.startswith("src.reader.readers.") else SEED.parents[1]) / (key.replace(".", "/")+".py")
        dependencies[key] = _sha(path)
    local = {k: v for k, v in dependencies.items() if k.startswith("src.reader.readers.")}
    return reader, dict(operator=name, entry_point=entry["entry_point"], source=entry["doc"],
                        version=entry["version"], source_sha256=_sha(source), parameters_sha256=_sha(parameters),
                        test_sha256=_sha(Path(__file__)), index_sha256=_sha(index), dependency_digests=dependencies,
                        definition_sha256=_digest(reader.definition), static_files_sha256=_digest(local),
                        input_output_contract_sha256=_digest(reader.definition["contracts"]),
                        scope="source_unit", protocol_identity=None, acceptance=False)


def _crystal(cod):
    ase = pytest.importorskip("ase")
    io = pytest.importorskip("ase.io")
    gemmi = pytest.importorskip("gemmi")
    article, formula, pin = MINERALS[cod]
    filename = f"cod_{cod}.cif"
    path = Path(ase.__file__).parent / "test/testdata/minerals" / filename
    if not path.is_file():
        pytest.skip("Install ASE 3.30.0 including its COD mineral test files")
    assert _sha(path) == pin
    atoms = io.read(path, format="cif")
    other = gemmi.read_small_structure(str(path))
    assert other.name == cod and str(atoms.symbols) == formula
    # Bring both sets of symmetry-equivalent positions into the same unit cell.
    sites = other.get_all_unit_cell_sites()
    elements = np.array([site.element.name for site in sites])
    expanded = np.array([other.cell.orthogonalize(site.fract.wrap_to_unit()).tolist() for site in sites])
    same_element = elements[None, :] == np.array(atoms.get_chemical_symbols())[:, None]
    matches = same_element & (np.max(abs(atoms.positions[:, None, :] - expanded), axis=2) <= ATOL)
    assert np.all(matches.sum(axis=0) == 1) and np.all(matches.sum(axis=1) == 1)
    order = np.argmax(matches, axis=1)
    direct = expanded[order]
    np.testing.assert_allclose(atoms.positions, direct, atol=ATOL, rtol=0)
    src = dict(sha256=pin, file=filename, cod=cod, url=f"https://www.crystallography.net/cod/{cod}.cif",
               article=article, license="public domain per deposited file", acquired_from="ASE mineral test files",
               original_positions_angstrom=atoms.positions.tolist(), gemmi_positions_angstrom=expanded.tolist(),
               gemmi_indices_in_ase_order=order.tolist(),
               original_symbols=atoms.get_chemical_symbols(), unit_cell_angstrom=atoms.cell.tolist(),
               max_abs_ase_gemmi_angstrom=float(np.max(np.abs(atoms.positions-direct))))
    ref = dict(ase=ase.__version__, gemmi=gemmi.__version__, numpy=np.__version__, pandas=version("pandas"),
               method="ASE and Gemmi CIF cell expansion, ASE explicit plain XYZ or Gromacs decoder and original cells",
               cif_atol_angstrom=ATOL)
    return atoms, io, src, ref


def _project(tmp_path, name, case, cod):
    atoms, io, src, ref = _crystal(cod)
    if case == "reversed":
        atoms = atoms[::-1]
    path = tmp_path / (cod + (".xyz" if name == XYZ else ".gro"))
    fmt = FORMATS[name]
    io.write(path, atoms, format=fmt, **({"comment": "COD " + cod} if name == XYZ else {}))
    lines = path.read_text(encoding="utf-8").splitlines()
    if name == GRO:
        # A static input, remove ASE's placeholder velocities and shorten an orthogonal box.
        lines[2:-1] = [line[:44] for line in lines[2:-1]]
        if cod == SIC:
            assert np.count_nonzero(list(map(float, lines[-1].split()[3:]))) == 0
            lines[-1] = " ".join(lines[-1].split()[:3])
        path.write_text("\n".join(lines)+"\n", encoding="utf-8")
    decoded = io.read(path, format=fmt)
    assert decoded.get_chemical_symbols() == atoms.get_chemical_symbols()
    unit = "angstrom" if name == XYZ else "nm"
    precision = ATOL if name == XYZ else 0.005 + ATOL
    delta = float(np.max(np.abs(decoded.positions-atoms.positions)))
    assert delta <= precision
    src.update(projection=fmt, reverse_order=case == "reversed", units=unit,
               projection_max_abs_angstrom=delta, projection_atol_angstrom=precision)
    ref.update(encoded_positions_angstrom=decoded.positions.tolist(), format=fmt)
    if name == GRO:
        np.testing.assert_allclose(decoded.cell, atoms.cell, atol=0.00005+ATOL, rtol=0)
        ref.update(cell_angstrom=decoded.cell.tolist(), box_atol_angstrom=0.00005+ATOL)
    return path, lines, decoded, src, ref


def _expect(name, decoded, lines, params):
    row, col = params["dims"]
    n = len(decoded)
    info = dict(missing_code=None, n_atoms=n, format="XYZ" if name == XYZ else "GRO")
    fields = ["x", "y", "z"]
    if name == XYZ:
        fields += ["atomic_number", "atomic_mass"]
        data = np.column_stack([decoded.positions, decoded.numbers, decoded.get_masses()])
        info["comment"] = lines[1]
    else:
        fields += ["residue_number", "atom_number", "residue_name", "atom_name"]
        serials = [int(line[15:20]) for line in lines[2:-1]]
        assert serials == list(range(1, n + 1))
        arrays = decoded.arrays
        cols = [decoded.positions / 10, arrays["residuenumbers"], serials]
        mappings = {}
        for field, key in (("residue_name", "residuenames"), ("atom_name", "atomtypes")):
            names = arrays[key].tolist()
            lookup = _labels(dict.fromkeys(names))
            cols.append([lookup[x] for x in names])
            mappings[field] = dict(name="labelencoder", mapping=lookup, decoded=names)
        data = np.column_stack(cols)
        info.update(box=lines[-1].strip(), encoders={col: mappings})
    labels = {row: _labels(f"atom{i+1}" for i in range(n)), col: _labels(fields)}
    if isinstance(params["labels"].get(row), dict):
        labels[row] = params["labels"][row]
    return _pack(dict(data=data, labels=labels, info=info, axis_info={}, dims=[row, col], dtype="float64"))


def _snapshot(form):
    info = deepcopy(form.info)
    for dim, encoders in info.get("encoders", {}).items():
        for field, encoder in encoders.items():
            values = form.data[:, form.labels[dim][field]]
            encoders[field] = dict(name=encoder.name, mapping=encoder.mapping, decoded=encoder.inverse_transform(values))
    return _pack(dict(data=form.data, labels=form.labels, info=info, axis_info=form.axis_info,
                      dims=form.dims, dtype=str(form.data.dtype)))


def _proof(name, case, path, params, src, ref):
    reader, proof = _entry(name)
    lost = ["CIF symmetry, oxidation states, uncertainties and source identifiers", "units absent from Form"]
    lost += (["cell vectors", "symbol strings"] if name == XYZ else
             ["title", "coordinates quantized to 0.001 nm on projection"])
    if src is None:
        lost = ["symbol strings", "units absent from Form"]
    proof.update(case=case, parameters=deepcopy(params), input_sha256={path.name: _sha(path)},
                 input_text=path.read_text(encoding="utf-8"), provenance=src, reference=ref, lost=lost,
                 limitations="Static projections of two experimental inorganic unit cells. "
                             "No multiframe, velocities, extended XYZ, physical model or capsule validation.")
    return reader, proof


def _record(path, proof, record):
    assert proof["input_sha256"] == {path.name: _sha(path)}
    record("source_static_material", json.dumps(_pack(proof), ensure_ascii=False, sort_keys=True, allow_nan=False))


@pytest.mark.parametrize("name", [XYZ, GRO])
@pytest.mark.parametrize("cod,case", [(SIC, "cubic"), (NISB, "hexagonal"), (SIC, "reversed"),
                                     (SIC, "named_axes"), (SIC, "site_labels")])
def test_static_crystal_coordinates(tmp_path, name, cod, case, record_property):
    path, lines, decoded, src, ref = _project(tmp_path, name, case, cod)
    dims = ["site", "quantity"] if case == "named_axes" else AXES.copy()
    labels = {dims[0]: "auto", dims[1]: "builtin"}
    if case == "site_labels":
        labels[dims[0]] = _labels(f"{cod}-{j}" for j in range(len(decoded)))
    params = dict(dims=dims, labels=labels)
    reader, proof = _proof(name, case, path, params, src, ref)
    expected = _expect(name, decoded, lines, params)
    form = reader.read(path, **deepcopy(params))
    form.validate()
    actual = _snapshot(form)
    proof.update(expected=expected, observed=actual, tolerance=ATOL, metric="Maximum absolute error by feature, "
                 "exact dtype, shape, missingness, labels, decoder round trip, metadata and axis bindings")
    assert {k: v for k, v in actual.items() if k != "data"} == {k: v for k, v in expected.items() if k != "data"}
    assert np.isfinite(form.data).all() and form.data.shape == np.shape(expected["data"])
    errors = np.abs(form.data-np.asarray(expected["data"]))
    by_feature = {field: float(errors[:, index].max()) for field, index in actual["labels"][dims[1]].items()}
    matched = errors.max() <= ATOL
    proof.update(deviation=float(errors.max()), by_feature=by_feature, conclusion="matched" if matched else "discrepancy")
    _record(path, proof, record_property)
    assert matched, by_feature


def test_xyz_standard_weights(tmp_path, record_property):
    ase = pytest.importorskip("ase")
    io = pytest.importorskip("ase.io")
    gemmi = pytest.importorskip("gemmi")
    # A tabulated control, not a third experimental data set. No isotope masses.
    numbers = [z for z in range(1, 84) if z not in (43, 61)] + [90, 91, 92]
    symbols = [gemmi.Element(z).name for z in numbers]
    path = tmp_path / "tabulated.xyz"
    lines = [str(len(numbers)), "standard and conventional weights"]
    lines.extend(f"{symbol.lower()} {z} 0 0" for symbol, z in zip(symbols, numbers, strict=True))
    path.write_text("\n".join(lines)+"\n", encoding="utf-8")
    decoded = io.read(path, format="xyz")
    assert decoded.numbers.tolist() == numbers and len(numbers) == 84
    params = dict(dims=AXES.copy(), labels={})
    ref = dict(ase=ase.__version__, gemmi=gemmi.__version__, method="Gemmi element names and ASE read_xyz, "
               "atomic numbers and default standard or conventional weights", doi="10.1515/pac-2015-0305")
    expected = _expect(XYZ, decoded, lines, params)
    reader, proof = _proof(XYZ, "standard_weights", path, params, None, ref)
    form = reader.read(path, **deepcopy(params))
    form.validate()
    actual = _snapshot(form)
    proof.update(expected=expected, observed=actual, tolerance=0, metric="exact properties, labels and metadata",
                 deviation=float(np.max(np.abs(form.data - np.asarray(expected["data"])))),
                 limitations="Tabulated property control. Artificial coordinates. No isotope-specific claim.",
                 conclusion="matched" if actual == expected else "discrepancy")
    _record(path, proof, record_property)
    assert actual == expected


def _invalid(path, lines, name, case, n):
    params = dict(dims=AXES.copy(), labels={})
    i = int(name == GRO)
    if case == "bad_count":
        lines[i] = "none"
    elif case == "truncated":
        lines[i] = str(n+2)
    elif case == "overlong":
        lines[i] = str(n-1)
    elif case == "trailing_data":
        lines.append(lines[2])
    elif case == "invalid_labels":
        params["labels"] = []
    elif case == "invalid_dims":
        params["dims"] = None
    elif case == "wrong_encoders":
        params["encoders"] = []
    elif case == "zero_count":
        lines[i] = "0"
    elif case == "short_record":
        lines[2] = lines[2][:7]
    elif case in ("nonnumeric", "infinite", "nan"):
        token = {"nonnumeric": "bad", "infinite": "inf", "nan": "nan"}[case]
        if name == GRO:
            lines[2] = lines[2][:20] + token.rjust(8) + lines[2][28:]
        else:
            atom, _, y, z = lines[2].split()
            lines[2] = " ".join((atom, token, y, z))
    elif case in ("unknown_symbol", "no_standard_weight"):
        tag = "Qq" if case == "unknown_symbol" else "Tc"
        lines[2] = tag + " " + " ".join(lines[2].split()[1:])
    elif case == "bad_serial":
        lines[2] = lines[2][:15]+"  bad"+lines[2][20:]
    elif case == "missing_box":
        lines.pop()
    elif case == "short_box":
        lines[-1] = "0.4 0.4"
    elif case == "infinite_box":
        lines[-1] = "0.4 inf 0.4"
    elif case == "invalid_box":
        lines[-1] = "0.4 bad 0.4"
    elif case == "unsupported_encoder":
        params["encoders"] = dict(atom_name="unknown")
    elif case in ("wrong_dim", "repeated_dim", "empty_dim"):
        params["dims"] = {"wrong_dim": ["atom"], "repeated_dim": ["atom", "atom"],
                          "empty_dim": ["", "feature"]}[case]
    else:
        mapping = _labels(range(n))
        if case == "short_labels":
            mapping.pop("0")
        elif case == "duplicate_position":
            mapping["0"] = 1
        else:
            assert case == "bool_position"
            mapping["0"] = False
        params["labels"] = dict(atom=mapping)
    path.write_text("\n".join(lines)+"\n", encoding="utf-8")
    return params


@pytest.mark.parametrize("name,case", [(name, case) for name in (XYZ, GRO) for case in COMMON+SPECIAL[name]])
def test_static_crystal_faults(tmp_path, name, case, record_property):
    path, lines, decoded, src, ref = _project(tmp_path, name, case, SIC)
    ref.update(fault=case, condition="One static coordinate set, finite components, standard element weights (XYZ), "
               "numeric cell with 3 or 9 fields (GRO), complete valid Form labels and supported encoders. "
               "ASE and Gemmi decode the clean control. Rejection is checked against these conditions.")
    params = _invalid(path, lines, name, case, len(decoded))
    reader, proof = _proof(name, case, path, params, src, ref)
    proof.update(expected="ReaderError", metric="Reject without a partial Form", tolerance=0)
    try:
        result = reader.read(path, **deepcopy(params))
    except ReaderError as exc:
        proof.update(conclusion="rejected", rejected=dict(fault=case, reason=str(exc)))
    else:
        proof.update(conclusion="discrepancy", issue="Input accepted", observed=_snapshot(result))
    _record(path, proof, record_property)
    assert proof["conclusion"] == "rejected"
