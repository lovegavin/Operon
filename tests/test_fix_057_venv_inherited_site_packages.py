"""A Windows ``--system-site-packages`` venv inherits its base interpreter's packages.

``pyvenv.cfg`` records ``home`` as the directory that holds ``python.exe`` on
Windows (``...\\runtime\\python``) but as ``.../bin`` on POSIX.  Deriving only
the parent directory therefore reported every inherited package as missing, so a
finished environment stayed "incomplete" forever.
"""

from operonsi import environment_install


def _venv(tmp_path, home, inherited="true"):
    venv = tmp_path / "env"
    (venv).mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text(
        f"home = {home}\ninclude-system-site-packages = {inherited}\n", encoding="utf-8"
    )
    return venv


def test_windows_home_directory_is_used_directly(tmp_path):
    runtime = tmp_path / "runtime" / "python"
    site = runtime / "Lib" / "site-packages"
    site.mkdir(parents=True)
    venv = _venv(tmp_path, runtime)

    assert environment_install._inherited_site_packages(str(venv)) == site


def test_posix_home_bin_directory_still_works(tmp_path):
    prefix = tmp_path / "prefix"
    site = prefix / "lib" / "python3.11" / "site-packages"
    site.mkdir(parents=True)
    venv = _venv(tmp_path, prefix / "bin")

    assert environment_install._inherited_site_packages(str(venv)) == site


def test_isolated_venv_has_no_inheritance(tmp_path):
    venv = _venv(tmp_path, tmp_path / "python", inherited="false")

    assert environment_install._inherited_site_packages(str(venv)) is None
