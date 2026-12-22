"""Regression: the installed desktop launcher must pass its selected root to the host."""

from pathlib import Path


def test_desktop_host_launch_pins_explicit_install_root():
    source = (Path(__file__).resolve().parents[1] / "desktop" / "v0" / "Program.cs").read_text(
        encoding="utf-8"
    )
    launch = source.split("public static StudioHost Start(", 1)[1].split("private void OnLine", 1)[0]
    assert 'start.ArgumentList.Add(layout.HostEntry);' in launch
    assert launch.index('start.ArgumentList.Add("--root");') > launch.index(
        'start.ArgumentList.Add(layout.HostEntry);'
    )
    assert launch.index('start.ArgumentList.Add(layout.Root.FullName);') > launch.index(
        'start.ArgumentList.Add("--root");'
    )
    assert launch.index('start.ArgumentList.Add("host");') > launch.index(
        'start.ArgumentList.Add(layout.Root.FullName);'
    )
