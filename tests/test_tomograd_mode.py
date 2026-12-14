"""Tests of the tomograd-native mode (schema-generated tabs, config round trip,
validation feedback, the tomogui-tomograd runner) and of the backend resolution.

Run in the tomograd conda env:  QT_QPA_PLATFORM=offscreen pytest tests/
Tests that need tomograd / PyQt5 are skipped when those are missing.
"""
import copy
import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tomogui import headless as H


# ---------------------------------------------------------------------------
# backend / executable resolution (no tomograd needed)
# ---------------------------------------------------------------------------

def test_recon_exe_tomocupy_on_path_is_bare_name(monkeypatch):
    monkeypatch.delenv("TOMOCUPY_EXE", raising=False)
    monkeypatch.setattr(H.shutil, "which", lambda n: "/opt/x/bin/" + n)
    assert H.recon_exe("tomocupy") == "tomocupy"          # unchanged command line


def test_recon_exe_tomocupy_field_env_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr(H.shutil, "which", lambda n: None)
    monkeypatch.setenv("TOMOCUPY_EXE", "/env/tomocupy")
    assert H.recon_exe("tomocupy", tomocupy_exe="/field/tomocupy") == "/field/tomocupy"
    assert H.recon_exe("tomocupy") == "/env/tomocupy"
    monkeypatch.delenv("TOMOCUPY_EXE")
    monkeypatch.setattr(H.Path, "home", staticmethod(lambda: tmp_path))
    assert H.recon_exe("tomocupy") == "tomocupy"
    exe = tmp_path / "miniconda3" / "envs" / "tomocupy" / "bin" / "tomocupy"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    assert H.recon_exe("tomocupy") == str(exe)


def test_recon_exe_tomograd_modes(monkeypatch):
    monkeypatch.setattr(H.shutil, "which", lambda n: None)
    assert os.path.basename(H.recon_exe("tomograd")) == "tomogui-tomograd"
    monkeypatch.setenv("TOMOGRAD_TOMOCUPY_EXE", "/x/tomograd-tomocupy")
    assert H.recon_exe("tomograd-tomocupy") == "/x/tomograd-tomocupy"
    for n in ("tomocupy", "/a/tomograd-tomocupy", "/b/tomogui-tomograd"):
        assert H.is_recon_exe(n)
    assert not H.is_recon_exe("tomolog")
    with pytest.raises(ValueError):
        H.resolve_backend("bogus")


def test_headless_tomograd_base_cmd(tmp_path):
    s = H.Session(data_folder=str(tmp_path), backend="tomograd", tomograd_config="/c.yaml")
    cmd = H._base_cmd("/d/scan.h5", "try", s)
    assert os.path.basename(cmd[0]) == "tomogui-tomograd"
    assert cmd[-2:] == ["--tomograd-config", "/c.yaml"]


# ---------------------------------------------------------------------------
# tomograd-dependent tests
# ---------------------------------------------------------------------------

tg = pytest.importorskip("tomograd")
pytest.importorskip("PyQt5")
from PyQt5.QtWidgets import QApplication  # noqa: E402

from tomogui import tomograd_backend as TB  # noqa: E402


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture(scope="session")
def synth(tmp_path_factory):
    from tomograd.io.synthetic import simulate_dataset
    d = tmp_path_factory.mktemp("data")
    p = str(d / "synth_scan.h5")
    simulate_dataset(p, n_slices=8, n_cols=96, n_angles=121, center=49.0)
    return p


class Host:
    def __init__(self, f=None, out=None):
        self.f, self.out, self.cor, self.logs = f, out, None, []

    def current_file(self):
        return self.f

    def current_cor(self):
        return self.cor

    def set_cor(self, c):
        self.cor = c

    def log(self, t):
        self.logs.append(t)

    def show_images(self, paths, title):
        self.shown = paths

    def device(self):
        return "cpu"

    def config_dir(self):
        return os.path.join(self.out, "tomograd_configs")

    def params_dir(self):
        return self.out

    def output_path(self, f, fmt):
        return os.path.join(self.out, "scan_rec.h5")

    def auto_nsino(self):
        return False


def _panel(host=None):
    from tomogui.tomograd_tabs import TomogradPanel
    return TomogradPanel(host or Host())


def test_tabs_generated_from_schema(app):
    from tomogui.tomograd_tabs import TAB_ORDER
    p = _panel()
    assert list(p.tabs) == TAB_ORDER
    # every schema property of the main sections has a widget (or is handled elsewhere)
    for sec in ("input", "preprocessing", "geometry", "output", "runtime"):
        for k in TB.section_props(sec):
            key = f"{sec}.{k}"
            from tomogui.tomograd_tabs import EXCLUDE
            if key in EXCLUDE:
                continue
            assert key in p.fields or key in p.methods or any(
                f.startswith(key + ".") for f in p.fields), key
    # method selectors list exactly what the schema allows
    rr = p.methods["preprocessing.ring_removal"]
    enum = TB.section_props("preprocessing")["ring_removal"]["anyOf"][0]["properties"]["method"]["enum"]
    assert [rr.combo.itemData(i) for i in range(rr.combo.count())] == enum
    # parameter widgets from describe(): units and required flags
    ph = p.methods["preprocessing.phase_retrieval"]
    ph.combo.setCurrentIndex(ph.combo.findData("paganin"))
    assert {"distance", "energy", "delta_beta"} <= set(ph.params)
    assert ph.params["energy"].spec.unit == "keV"
    assert ph.params["distance"].spec.unit == "mm"         # shown in mm, stored in m
    assert ph.params["delta_beta"].spec.required
    # algorithm: choices from the schema; switching rebuilds the parameters
    algos = TB.section_props("reconstruction")["algorithm"]["enum"]
    assert [p.algorithm.combo.itemData(i) for i in range(p.algorithm.combo.count())] == algos
    p.algorithm.combo.setCurrentIndex(p.algorithm.combo.findData("sirt"))
    assert "projector" in p.algorithm.params and "iterations" in p.algorithm.params
    # nothing is an override at the defaults
    p2 = _panel()
    assert p2.overrides() == {}


def test_new_method_appears_without_gui_changes(app, monkeypatch):
    sch = copy.deepcopy(TB.schema())
    rr = sch["properties"]["preprocessing"]["properties"]["ring_removal"]["anyOf"][0]
    rr["properties"]["method"]["enum"].append("brand_new")
    monkeypatch.setitem(TB._cache, "schema", sch)
    monkeypatch.setitem(TB._cache, "describe:ring_removal:brand_new", {
        "summary": "a method tomograd added later",
        "params": [{"name": "strength", "type": "number", "default": 0.5, "unit": "px",
                    "description": "how strong", "min": 0.0}]})
    p = _panel()
    sel = p.methods["preprocessing.ring_removal"]
    sel.combo.setCurrentIndex(sel.combo.findData("brand_new"))
    assert "strength" in sel.params and sel.params["strength"].spec.unit == "px"
    sel.params["strength"].widget.setText("0.9")
    assert p.overrides()["preprocessing.ring_removal"] == {"method": "brand_new", "params": {"strength": 0.9}}


def _set_some(p):
    p.methods["preprocessing.ring_removal"].combo.setCurrentIndex(
        p.methods["preprocessing.ring_removal"].combo.findData("sort"))
    p.methods["preprocessing.ring_removal"].params["size"].widget.setValue(31) \
        if hasattr(p.methods["preprocessing.ring_removal"].params["size"].widget, "setValue") \
        else p.methods["preprocessing.ring_removal"].params["size"].widget.setText("31")
    ph = p.methods["preprocessing.phase_retrieval"]
    ph.combo.setCurrentIndex(ph.combo.findData("paganin"))
    ph.params["energy"].widget.setText("25")
    ph.params["distance"].widget.setText("150")            # mm
    ph.params["delta_beta"].widget.setText("200")
    p.algorithm.params["filter"].set("hann")
    p.algorithm.params["cutoff"].widget.setText("0.8")
    p.fields["input.rows"].widget.setText("[2, 6]")
    p.fields["output.dtype"].set("float32")
    p.fields["preprocessing.minus_log"].set(False)


def test_state_round_trip(app):
    p = _panel()
    _set_some(p)
    ov = p.overrides()
    assert ov["reconstruction.filter"] == "hann"
    assert ov["reconstruction.params.cutoff"] == 0.8
    assert ov["input.rows"] == [2, 6]
    assert ov["preprocessing.phase_retrieval"]["params"] == {"energy": 25.0, "distance": 0.15, "delta_beta": 200.0}
    st = p.get_state()
    import json
    st = json.loads(json.dumps(st))              # what recon_params.json stores
    q = _panel()
    q.set_state(st)
    assert q.overrides() == ov


def test_yaml_round_trip(app, synth, tmp_path):
    host = Host(synth, str(tmp_path))
    p = _panel(host)
    _set_some(p)
    host.cor = 49.0
    path = p.save_yaml(str(tmp_path / "cfg.yaml"))
    import yaml
    cfg = yaml.safe_load(open(path))
    assert cfg["input"]["path"] == synth and cfg["geometry"]["rotation_center"] == 49.0
    assert cfg["preprocessing"]["ring_removal"]["method"] == "sort"
    q = _panel(Host(synth, str(tmp_path)))
    q.load_yaml(path)
    assert q.overrides() == p.overrides()
    assert q.host.cor == 49.0


def test_validate_errors_surface(app, synth, tmp_path):
    p = _panel(Host(synth, str(tmp_path)))
    p.fields["reconstruction.pad_factor"].widget.setText("0.5") if "reconstruction.pad_factor" in p.fields \
        else p.algorithm.params["pad_factor"].widget.setText("0.5")
    ph = p.methods["preprocessing.phase_retrieval"]
    ph.combo.setCurrentIndex(ph.combo.findData("paganin"))
    ph.params["energy"].widget.setText("20000")       # eV instead of keV -> warning
    p.validate()
    items = [p.issue_list.item(i).text() for i in range(p.issue_list.count())]
    assert any(i.startswith("error:") and "pad_factor" in i for i in items)
    assert any(i.startswith("error:") and "delta_beta" in i for i in items)
    assert any(i.startswith("warning:") and "keV" in i for i in items)
    assert "border" in ph.combo.styleSheet()
    # unparsable value -> reported, not sent
    p.fields["input.rows"].widget.setText("[1, ")
    ov, errs = p.overrides_checked()
    assert errs and "input.rows" in errs[0]


def test_runner_try_and_full(synth, tmp_path, monkeypatch):
    import numpy as np
    import yaml
    from tomogui import tomograd_run as R
    monkeypatch.setenv("TOMOGRAD_AGENT_DEVICE", "cpu")
    cfgp = tmp_path / "partial.yaml"
    cfgp.write_text(yaml.safe_dump({"reconstruction": {"filter": "hann"},
                                    "runtime": {"backend": "cpu"}, "output": {"dtype": "float32"}}))
    stem = tmp_path / "rec" / "try_center" / "synth_scan"
    rc = R.main(["recon", "--reconstruction-type", "try", "--file-name", synth,
                 "--tomograd-config", str(cfgp), "--rotation-axis", "49", "--center-search-width", "2",
                 "--center-search-step", "1", "--out-path-name", str(stem), "--rotation-axis-method", "ai",
                 "--device", "cpu", "--some-tomocupy-flag", "1"])
    assert rc == 0
    tiffs = sorted(stem.glob("recon_slice*_center*.tiff"))
    assert [t.name.split("center")[1] for t in tiffs] == ["47.00.tiff", "48.00.tiff", "49.00.tiff", "50.00.tiff"]
    assert (stem / "center_of_rotation.txt").exists()
    # full: replaced by `tomograd recon` (exec) -> run in a child process
    import subprocess
    full = [sys.executable, "-m", "tomogui.tomograd_run", "recon", "--reconstruction-type", "full",
            "--file-name", synth, "--tomograd-config", str(cfgp), "--rotation-axis", "49",
            "--start-row", "2", "--end-row", "6", "--out-path-name", str(tmp_path / "rec" / "synth_scan_rec")]
    r = subprocess.run(full, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-2000:]
    import h5py
    with h5py.File(tmp_path / "rec" / "synth_scan_rec.h5", "r") as fh:
        d = fh["/exchange/data"]
        assert d.shape[1:] == (96, 96) and d.shape[0] >= 4
        assert np.isfinite(d[d.shape[0] // 2]).all()
    cfg = yaml.safe_load(open(tmp_path / "rec" / "synth_scan_rec.tomograd.yaml"))
    assert cfg["reconstruction"]["filter"] == "hann" and cfg["input"]["rows"] == [2, 6]
    # existing output: refused without --overwrite, replaced with it
    r = subprocess.run(full, capture_output=True, text=True, timeout=600)
    assert r.returncode == 2 and "output exists" in r.stderr
    r = subprocess.run(full + ["--overwrite"], capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-2000:]


def test_gui_mode_switch_keeps_tomocupy_commands(app, synth, tmp_path):
    from tomogui.gui import TomoGUI
    g = TomoGUI()
    vis = lambda: [g.tabs.tabText(i) for i in range(g.tabs.count()) if g.tabs.isTabVisible(i)]  # noqa: E731
    g.recon_backend_box.setCurrentText("tomocupy")
    tomocupy_tabs = vis()
    assert "Rings" in tomocupy_tabs and "Input" not in tomocupy_tabs
    cmd_tc = g._try_cmd_from_gui(synth, 49.0)
    assert H.is_recon_exe(cmd_tc[0]) and os.path.basename(cmd_tc[0]) == "tomocupy"
    assert "--tomograd-config" not in cmd_tc
    g.recon_backend_box.setCurrentText("tomograd")
    assert vis()[:8] == ["Main", "Input", "Preprocessing", "Phase", "Geometry", "Reconstruction",
                         "Output", "Run"]
    assert "Rings" not in vis()
    g.data_path.setText(str(tmp_path))
    cmd = g._try_cmd_from_gui(synth, 49.0)
    assert os.path.basename(cmd[0]) == "tomogui-tomograd" and "--tomograd-config" in cmd
    st = g._gather_all_gui_params()
    assert "tomograd" in st
    g.recon_backend_box.setCurrentText("tomocupy")
    assert vis() == tomocupy_tabs
    assert g._try_cmd_from_gui(synth, 49.0) == cmd_tc


def test_phase_units_shown_in_mm_and_um(app):
    """Paganin distance is typed in mm and pixel size in µm (beamline units), stored in metres."""
    from tomogui import tomograd_backend as TB
    from tomogui.tomograd_tabs import FieldWidget
    d = TB.describe("phase_retrieval", "paganin")
    ps = {p["name"]: p for p in d["params"]}
    dist = FieldWidget(TB.field_from_param(ps["distance"]))
    pix = FieldWidget(TB.field_from_param(ps["pixel_size"]))
    assert dist.spec.unit == "mm" and pix.spec.unit == "µm"
    dist.widget.setText("3500")
    pix.widget.setText("0.65")
    assert abs(dist.get() - 3.5) < 1e-12 and abs(pix.get() - 0.65e-6) < 1e-18
    dist.set(0.2)
    assert dist.widget.text() in ("200", "200.0")


def test_unparsable_field_is_framed_and_units_tolerated(app):
    from tomogui import tomograd_backend as TB
    from tomogui.tomograd_tabs import FieldWidget
    ps = {p["name"]: p for p in TB.describe("phase_retrieval", "paganin")["params"]}
    dist = FieldWidget(TB.field_from_param(ps["distance"]))
    dist.widget.setText("3500 mm")
    assert abs(dist.get() - 3.5) < 1e-12
    dist.widget.setText("3,5")
    v, err = dist.value_or_error()
    assert err and "distance" in err and "border" in dist.widget.styleSheet()
    dist.widget.setText("3500")
    assert dist.value_or_error()[1] is None and "border" not in dist.widget.styleSheet()
