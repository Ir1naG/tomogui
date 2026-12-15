"""tomograd-native parameter tabs (Input, Preprocessing, Phase, Geometry,
Reconstruction, Output, Run).

The widgets are generated at runtime from tomograd's config schema and the
``describe()`` metadata of every method (type, unit, range, default, choices,
help -> tooltip). Only the grouping below (which section goes to which tab,
which keys are "advanced", which geometry keys belong to which geometry type)
is written by hand. TomoGUI's own workflow (file list, Try / Full / View,
Recon Folder, batch, AI COR, viewer, log) is unchanged: in tomograd mode those
buttons run ``tomogui-tomograd`` with the config these tabs produce.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

import yaml
from PyQt5.QtCore import QThread, pyqtSignal, Qt
from PyQt5.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from . import tomograd_backend as TB
from .tomograd_backend import UNSET, FieldSpec

# ---------------------------------------------------------------------------
# Hand-written layout (only grouping; every field comes from the schema)
# ---------------------------------------------------------------------------

TAB_ORDER = ["Input", "Preprocessing", "Phase", "Geometry", "Reconstruction", "Output", "Run"]
SECTION_TAB = {"input": "Input", "preprocessing": "Preprocessing", "geometry": "Geometry",
               "reconstruction": "Reconstruction", "postprocessing": "Reconstruction",
               "output": "Output", "runtime": "Run", "distributed": "Run"}
SKIP_SECTIONS = {"version"}
# keys handled elsewhere (file list, Main-tab COR, Recon Folder, overwrite dialog)
EXCLUDE = {"input.path", "input.raw", "geometry.rotation_center", "reconstruction.center",
           "reconstruction.params", "output.path", "output.dataset", "output.overwrite"}
ADVANCED = {
    "input.layout", "input.order", "input.flats_file", "input.darks_file", "input.staging_path",
    "input.keep_staging", "input.staging_store",
    "preprocessing.eps", "preprocessing.fix_invalid", "preprocessing.defects",
    "reconstruction.tile_size", "reconstruction.tiling_scratch_dir", "reconstruction.tiling_scratch",
    "reconstruction.view_batch", "reconstruction.geometry_path",
    "output.restart", "output.parallel_hdf5", "output.compression_level", "output.ome_zarr",
    "output.lossy", "output.multiscale",
    "runtime.prefetch", "runtime.reader_threads", "runtime.writer_threads", "runtime.kernel_backend",
    "runtime.profile", "distributed",
    "geometry.det_tilt", "geometry.det_slant", "geometry.det_skew", "geometry.detector_offset_px",
    "geometry.translations_file", "geometry.volume_nz", "geometry.volume_shape_yx",
}
# geometry keys only meaningful for some geometry types (others are always shown)
GEOM_TYPE_KEYS = {
    "geometry.lamino_angle": {"laminography"}, "geometry.axis_roll": {"laminography"},
    "geometry.sod_mm": {"cone"}, "geometry.sdd_mm": {"cone"}, "geometry.source_offset_mm": {"cone"},
    "geometry.vectors_file": {"vector"}, "geometry.vectors_unit": {"vector"}, "geometry.beam": {"vector"},
}
TRY_DEFAULTS = {"center_search_width": 50.0, "center_search_step": 0.5, "nsino": "0.5", "center_method": "cpr"}
# automatic centre methods offered (tomograd find_center); the first is the default
CENTER_METHODS = [("cpr", "conjugate-ray prediction: robust to rings, local tomography, phase contrast, "
                          "off-centre 360 degree axes"),
                  ("vo", "Vo et al. 2014 Fourier double-wedge metric"),
                  ("pc", "phase correlation of the 0 and 180 degree projections")]


def _scaled(v: Any, f: float) -> Any:
    """Multiply numbers (and lists of numbers) by ``f``; other values unchanged."""
    if f == 1.0 or v is None or isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return round(v * f, 12)
    if isinstance(v, (list, tuple)):
        return [_scaled(x, f) for x in v]
    return v


def _fmt(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, (list, dict)):
        return json.dumps(v)
    return str(v)


# ---------------------------------------------------------------------------
# One value widget
# ---------------------------------------------------------------------------

class FieldWidget:
    """A widget for one FieldSpec (bool/int/float/str/choice/text)."""

    def __init__(self, spec: FieldSpec):
        self.spec = spec
        s = spec
        tip = s.tooltip()
        if s.kind == "bool":
            w = QCheckBox()
        elif s.kind == "int" and not s.nullable and s.default is not None:
            w = QSpinBox()
            lo = int(s.minimum) if s.minimum is not None else -10**9
            hi = int(s.maximum) if s.maximum is not None else 10**9
            w.setRange(lo, hi)
        elif s.kind == "choice":
            w = QComboBox()
            if s.nullable or s.default is None:
                w.addItem("(none)" if s.nullable else "(default)", None)
            for c in s.choices:
                w.addItem(str(c), c)
        else:
            w = QLineEdit()
            if s.required and s.default is None:
                w.setPlaceholderText("required")
            elif s.default is not None:
                w.setPlaceholderText(f"default {_fmt(_scaled(s.default, 1 / s.scale))}")
            else:
                w.setPlaceholderText("default (auto)")
        w.setToolTip(tip)
        self.widget = w
        self._base_style = w.styleSheet()
        self.reset()

    # -- value <-> widget -------------------------------------------------
    def reset(self):
        self.set(self.spec.default)

    def set(self, value: Any):
        s, w = self.spec, self.widget
        if value is UNSET:
            value = s.default
        if isinstance(w, QCheckBox):
            w.setChecked(bool(value))
        elif isinstance(w, QSpinBox):
            try:
                w.setValue(int(value if value is not None else 0))
            except (TypeError, ValueError):
                w.setValue(0)
        elif isinstance(w, QComboBox):
            idx = w.findData(value)
            if idx < 0 and value is not None:
                w.addItem(str(value), value)       # value outside the declared choices
                idx = w.count() - 1
            w.setCurrentIndex(max(idx, 0))
        else:
            if value is None or value == s.default:
                w.setText("")
            else:
                w.setText(_fmt(_scaled(value, 1 / s.scale)))

    def get(self) -> Any:
        """Current value, or UNSET when the widget is empty (= default)."""
        s, w = self.spec, self.widget
        if isinstance(w, QCheckBox):
            return w.isChecked()
        if isinstance(w, QSpinBox):
            return int(w.value())
        if isinstance(w, QComboBox):
            return w.currentData()
        txt = w.text().strip()
        if txt == "":
            return UNSET
        if s.unit and s.kind in ("float", "int", "text"):      # tolerate a typed unit: "3500 mm", "0.65um"
            for u in {str(s.unit), "um" if s.unit == "µm" else str(s.unit)}:
                if txt.lower().endswith(u.lower()) and len(txt) > len(u):
                    txt = txt[: -len(u)].strip()
                    break
        if s.kind == "float":
            return _scaled(float(txt), s.scale) if txt.lower() not in ("null", "none") else None
        if s.kind == "int":
            return int(float(txt)) if txt.lower() not in ("null", "none") else None
        if s.kind == "str":
            return None if txt.lower() == "null" else txt
        v = yaml.safe_load(txt)
        if s.scale != 1.0 and not (isinstance(v, (int, float)) and not isinstance(v, bool)
                                   or isinstance(v, list) and all(isinstance(x, (int, float)) for x in v)):
            raise ValueError(f"expected a number or a list of numbers in {s.unit}")
        return _scaled(v, s.scale)

    def value_or_error(self):
        try:
            v = self.get()
        except (ValueError, yaml.YAMLError) as e:
            msg = f"{self.spec.key}: cannot parse {self.widget.text()!r}"
            self.set_issue(msg + (f" [{self.spec.unit}]" if self.spec.unit else ""))   # red frame on the field
            self._parse_bad = True
            return UNSET, f"{msg} ({e})"
        if getattr(self, "_parse_bad", False):
            self._parse_bad = False
            self.set_issue(None)
        return v, None

    def is_default(self, v: Any) -> bool:
        return v is UNSET or v == self.spec.default

    def set_issue(self, text: Optional[str], level: str = "error"):
        w = self.widget
        if text:
            color = "#d9534f" if level == "error" else "#f0ad4e"
            w.setStyleSheet(f"border: 2px solid {color};")
            w.setToolTip(f"<span style='color:{color}'>{text}</span><br>{self.spec.tooltip()}")
        else:
            w.setStyleSheet(self._base_style)
            w.setToolTip(self.spec.tooltip())


def _label(spec: FieldSpec) -> QLabel:
    txt = spec.label.replace("_", " ")
    if spec.unit and len(str(spec.unit)) <= 28:
        txt += f" [{spec.unit}]"
    lab = QLabel(txt)
    lab.setToolTip(spec.tooltip())
    return lab


class MethodSelector(QWidget):
    """Method combobox + parameter form generated from describe(kind:method)."""

    def __init__(self, spec: FieldSpec, on_change: Optional[Callable] = None,
                 param_key: Optional[Callable[[str, str], str]] = None):
        super().__init__()
        self.spec = spec
        self.kind = spec.method_kind
        self._on_change = on_change
        self._param_key = param_key           # (method, pname) -> config key (algorithm)
        self.params: Dict[str, FieldWidget] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.combo = QComboBox()
        summaries = TB.method_summaries(self.kind)
        for c in spec.choices:
            self.combo.addItem(str(c), c)
            if summaries.get(c):
                self.combo.setItemData(self.combo.count() - 1, summaries[c], Qt.ToolTipRole)
        self.combo.setToolTip(spec.tooltip())
        row.addWidget(self.combo, 1)
        lay.addLayout(row)
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet("QLabel { color: gray; font-size: 9pt; }")
        lay.addWidget(self.summary)
        self.form_host = QWidget()
        self.form = QFormLayout(self.form_host)
        self.form.setContentsMargins(12, 0, 0, 0)
        lay.addWidget(self.form_host)
        self.combo.currentIndexChanged.connect(self._rebuild)
        idx = self.combo.findData(spec.default)
        self.combo.setCurrentIndex(max(idx, 0))
        self._rebuild()

    def method(self) -> Any:
        return self.combo.currentData()

    def _rebuild(self, *_):
        while self.form.rowCount():
            self.form.removeRow(0)
        self.params = {}
        m = self.method()
        d = TB.describe(self.kind, m) if m not in (None, "none") else {}
        self.summary.setText(d.get("summary", "") or TB.method_summaries(self.kind).get(m, ""))
        for p in d.get("params", []) or []:
            default = UNSET
            if self._param_key is not None:
                key = self._param_key(m, p["name"])
                sd = TB.schema_default(key)
                if sd is not None or key.split(".")[-1] in TB.section_props(key.split(".")[0]):
                    default = sd
            else:
                key = p["name"]
            spec = TB.field_from_param(p, key=key, default_override=default)
            fw = FieldWidget(spec)
            self.params[p["name"]] = fw
            self.form.addRow(_label(spec), fw.widget)
        self.form_host.setVisible(bool(self.params))
        if self._on_change:
            self._on_change()

    def set_value(self, method: Any, params: Dict[str, Any]):
        idx = self.combo.findData(method)
        if idx < 0 and method is not None:
            self.combo.addItem(str(method), method)
            idx = self.combo.count() - 1
        if idx != self.combo.currentIndex():
            self.combo.setCurrentIndex(max(idx, 0))     # rebuilds
        for name, fw in self.params.items():
            fw.set(params.get(name, UNSET))

    def param_values(self, errors: List[str]) -> Dict[str, Any]:
        out = {}
        for name, fw in self.params.items():
            v, err = fw.value_or_error()
            if err:
                errors.append(err)
                continue
            if not fw.is_default(v):
                out[name] = v
        return out


# ---------------------------------------------------------------------------
# Background worker for the in-process tool calls
# ---------------------------------------------------------------------------

class ToolWorker(QThread):
    done = pyqtSignal(object)

    def __init__(self, fn, *a, **kw):
        super().__init__()
        self.fn, self.a, self.kw = fn, a, kw

    def run(self):
        try:
            r = self.fn(*self.a, **self.kw)
        except Exception as e:                      # tools never raise; be safe anyway
            r = {"ok": False, "error": {"code": "runtime_error", "message": str(e), "hint": ""}}
        finally:
            _release_gpu_memory()
        self.done.emit(r)


def _release_gpu_memory():
    """Give the GPU memory cached by PyTorch back to the driver after an in-GUI tomograd call: the
    reconstructions run as separate processes on the same GPU and otherwise find it full (TomoGUI held
    ~32 GB after an Auto COR with Paganin)."""
    try:
        import gc
        import sys as _sys
        torch = _sys.modules.get("torch")
        if torch is None or not torch.cuda.is_available():
            return
        gc.collect()
        for i in range(torch.cuda.device_count()):
            if torch.cuda.memory_reserved(i) > 0:      # only GPUs this process used (no new contexts)
                with torch.cuda.device(i):
                    torch.cuda.empty_cache()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# The panel
# ---------------------------------------------------------------------------

class TomogradPanel:
    """Builds the tomograd tabs. ``host`` provides the TomoGUI hooks:

    ``current_file() -> str|None``, ``current_cor() -> float|None``, ``set_cor(float)``,
    ``log(html)``, ``show_images(paths, title)``, ``device() -> str|None``,
    ``recon_folder(file) -> str``, ``config_dir() -> str``.
    """

    def __init__(self, host):
        self.host = host
        self.tabs: Dict[str, QWidget] = {}
        self._forms: Dict[str, QFormLayout] = {}
        self._adv: Dict[str, QFormLayout] = {}
        self.fields: Dict[str, FieldWidget] = {}          # dotted key -> widget
        self.methods: Dict[str, MethodSelector] = {}      # dotted key -> selector
        self.algorithm: Optional[MethodSelector] = None
        self._rows: Dict[str, tuple] = {}                 # key -> (form, label, widget)
        self._workers: List[ToolWorker] = []
        self.last_center: Optional[float] = None
        self._build()

    # ------------------------------------------------------------ building
    def _tab(self, name: str) -> QVBoxLayout:
        if name not in self.tabs:
            page = QWidget()
            outer = QVBoxLayout(page)
            outer.setContentsMargins(0, 0, 0, 0)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            inner = QWidget()
            v = QVBoxLayout(inner)
            v.setSpacing(6)
            scroll.setWidget(inner)
            outer.addWidget(scroll)
            self.tabs[name] = page
            page._tg_layout = v
        return self.tabs[name]._tg_layout

    def _form(self, tab: str, advanced: bool = False) -> QFormLayout:
        store = self._adv if advanced else self._forms
        if tab not in store:
            box = QGroupBox("Advanced" if advanced else "Parameters")
            if advanced:
                box.setCheckable(True)
                box.setChecked(False)
            f = QFormLayout()
            host = QWidget()
            host.setLayout(f)
            bl = QVBoxLayout(box)
            bl.addWidget(host)
            if advanced:
                box.toggled.connect(host.setVisible)
                host.setVisible(False)
            store[tab] = f
            self._tab(tab).addWidget(box)
        return store[tab]

    def _add_field(self, spec: FieldSpec, tab: str, form: Optional[QFormLayout] = None):
        if spec.key in EXCLUDE:
            return
        adv = any(spec.key == a or spec.key.startswith(a + ".") for a in ADVANCED)
        if form is None:
            form = self._form(tab, advanced=adv)
        if spec.kind == "group":
            box = QGroupBox(spec.label.replace("_", " "))
            box.setToolTip(spec.tooltip())
            f = QFormLayout(box)
            for c in spec.children:
                self._add_field(c, tab, form=f)
            form.addRow(box)
            return
        if spec.kind == "method":
            sel = MethodSelector(spec)
            self.methods[spec.key] = sel
            lab = _label(spec)
            form.addRow(lab, sel)
            self._rows[spec.key] = (form, lab, sel)
            return
        fw = FieldWidget(spec)
        self.fields[spec.key] = fw
        lab = _label(spec)
        form.addRow(lab, fw.widget)
        self._rows[spec.key] = (form, lab, fw.widget)

    def _build(self):
        sch = TB.schema().get("properties", {})
        for t in TAB_ORDER:
            self._tab(t)
        self._build_input_extras()
        # algorithm selector first on the Reconstruction tab
        rec = TB.section_props("reconstruction")
        algo_names = list((rec.get("algorithm") or {}).get("enum", []))
        algo_param_keys = set()
        for a in algo_names:
            d = TB.describe("algorithm", a)
            for p in d.get("params", []) or []:
                k = TB.algorithm_param_key(d, p["name"])
                if k.count(".") == 1:
                    algo_param_keys.add(k)
        if algo_names:
            spec = FieldSpec("reconstruction.algorithm", "algorithm", "method",
                             default=rec["algorithm"].get("default", "fbp"), choices=algo_names,
                             description=rec["algorithm"].get("description", ""), method_kind="algorithm")
            self.algorithm = MethodSelector(
                spec, param_key=lambda m, n: TB.algorithm_param_key(TB.describe("algorithm", m), n))
            box = QGroupBox("Algorithm")
            QVBoxLayout(box).addWidget(self.algorithm)
            self._tab("Reconstruction").addWidget(box)
        self._build_geometry_extras()
        for section, sp in sch.items():
            if section in SKIP_SECTIONS:
                continue
            tab = SECTION_TAB.get(section, "Run")
            props = sp.get("properties") or {}
            if not props:
                f = TB.field_from_schema(section, sp)
                if f is not None:
                    self._add_field(f, tab)
                continue
            for k, p in props.items():
                key = f"{section}.{k}"
                if key in ("reconstruction.algorithm",) or key in algo_param_keys:
                    continue
                f = TB.field_from_schema(key, p)
                if f is None:
                    continue
                if key == "preprocessing.phase_retrieval":
                    self._add_field(f, "Phase")
                    continue
                self._add_field(f, tab)
        self._build_phase_note()
        self._build_output_extras()
        self._build_run_extras()
        gt = self.fields.get("geometry.type")
        if gt is not None:
            gt.widget.currentIndexChanged.connect(self._update_geometry_visibility)
            self._update_geometry_visibility()
        for t in TAB_ORDER:
            self._tab(t).addStretch(1)

    # -- Input -------------------------------------------------------------
    def _build_input_extras(self):
        v = self._tab("Input")
        box = QGroupBox("Dataset (selected in the file list on the Main tab)")
        bl = QVBoxLayout(box)
        row = QHBoxLayout()
        self.input_file_label = QLabel("(no file selected)")
        self.input_file_label.setWordWrap(True)
        row.addWidget(self.input_file_label, 1)
        self.inspect_btn = QPushButton("Inspect")
        self.inspect_btn.setToolTip("tomograd inspect_dataset: shape, angles, flats/darks, "
                                    "stored energy / pixel size / lamino angle, hints")
        self.inspect_btn.clicked.connect(self.inspect_current)
        row.addWidget(self.inspect_btn)
        bl.addLayout(row)
        self.inspect_text = QPlainTextEdit()
        self.inspect_text.setReadOnly(True)
        self.inspect_text.setMinimumHeight(150)
        bl.addWidget(self.inspect_text)
        v.addWidget(box)

    def inspect_current(self):
        f = self.host.current_file()
        self.input_file_label.setText(f or "(no file selected)")
        if not f:
            self.inspect_text.setPlainText("Select a file in the Main tab first.")
            return
        self.inspect_text.setPlainText("inspecting ...")
        self._run(TB.tools().inspect_dataset, f, done=self._show_inspect)

    def _show_inspect(self, r):
        self.inspect_text.setPlainText(format_inspect(r))
        if r.get("ok") and r.get("synthetic"):
            self.host.log('<span style="color:orange;">tomograd: this file is SYNTHETIC '
                          '(attribute synthetic=true), not experimental data.</span>')

    # -- Phase -------------------------------------------------------------
    def _build_phase_note(self):
        lab = QLabel("Units: distance [m], energy [keV], pixel size [m] (default: "
                     "geometry.detector_pixel_size_um or the value stored in the file), "
                     "delta/beta dimensionless. Phase retrieval runs only in the tomograd pipeline "
                     "(both Try and Full). Holotomography (multi-distance joint reconstruction) "
                     "is available from tomograd's Python API only.")
        lab.setWordWrap(True)
        lab.setStyleSheet("QLabel { color: gray; font-size: 9pt; }")
        self._tab("Phase").addWidget(lab)

    # -- Geometry / centre ------------------------------------------------
    def _build_geometry_extras(self):
        v = self._tab("Geometry")
        box = QGroupBox("Rotation centre (the value is the COR field on the Main tab)")
        g = QVBoxLayout(box)
        r1 = QHBoxLayout()
        self.fc_btn = QPushButton("Find centre")
        self.fc_btn.setToolTip("tomograd find_center with the selected method, cross-checked with phase "
                               "correlation and repeated on several rows (tilt check)")
        self.fc_btn.clicked.connect(self.find_center)
        r1.addWidget(self.fc_btn)
        self.fc_method = QComboBox()
        for m, tip in CENTER_METHODS:
            self.fc_method.addItem(m, m)
            self.fc_method.setItemData(self.fc_method.count() - 1, tip, Qt.ToolTipRole)
        self.fc_method.setToolTip("centre method of Find centre and of the automatic COR (Try / Full with "
                                  "COR 'auto'): cpr = conjugate-ray prediction (default), vo = Vo et al. "
                                  "2014, pc = 0/180 phase correlation")
        r1.addWidget(self.fc_method)
        r1.addWidget(QLabel("row"))
        self.fc_row = QSpinBox()
        self.fc_row.setRange(-1, 100000)
        self.fc_row.setValue(-1)
        self.fc_row.setSpecialValueText("middle")
        r1.addWidget(self.fc_row)
        r1.addWidget(QLabel("range"))
        self.fc_range = QLineEdit()
        self.fc_range.setPlaceholderText("auto, or  start, stop")
        self.fc_range.setToolTip("search range in detector pixels, e.g. 900, 1100 (axis far from the middle)")
        r1.addWidget(self.fc_range, 1)
        g.addLayout(r1)
        self.fc_result = QLabel("")
        self.fc_result.setWordWrap(True)
        self.fc_result.setTextInteractionFlags(Qt.TextSelectableByMouse)
        g.addWidget(self.fc_result)
        r2 = QHBoxLayout()
        self.fc_use = QPushButton("Use as COR")
        self.fc_use.setEnabled(False)
        self.fc_use.clicked.connect(lambda: self.last_center is not None and self.host.set_cor(self.last_center))
        r2.addWidget(self.fc_use)
        r2.addStretch(1)
        g.addLayout(r2)
        # centre sweep + preview
        r3 = QHBoxLayout()
        self.sweep_btn = QPushButton("Centre sweep")
        self.sweep_btn.setToolTip("tomograd center_sweep: one slice for every listed centre, shown in "
                                  "the viewer (slider = centre)")
        self.sweep_btn.clicked.connect(self.center_sweep)
        r3.addWidget(self.sweep_btn)
        self.sweep_centers = QLineEdit()
        self.sweep_centers.setPlaceholderText("e.g. 1020, 1022, 1024  or  1010:1030:2  (empty: COR +-5 px)")
        r3.addWidget(self.sweep_centers, 1)
        g.addLayout(r3)
        r4 = QHBoxLayout()
        self.preview_btn = QPushButton("Preview slice")
        self.preview_btn.setToolTip("tomograd preview_slice: one row through the real pipeline at the "
                                    "Main-tab COR, shown in the viewer")
        self.preview_btn.clicked.connect(self.preview)
        r4.addWidget(self.preview_btn)
        r4.addWidget(QLabel("row"))
        self.preview_row = QSpinBox()
        self.preview_row.setRange(-1, 100000)
        self.preview_row.setValue(-1)
        self.preview_row.setSpecialValueText("middle")
        r4.addWidget(self.preview_row)
        r4.addStretch(1)
        g.addLayout(r4)
        v.addWidget(box)
        tbox = QGroupBox("Try (centre search of the Try button)")
        tf = QFormLayout(tbox)
        self.try_width = QDoubleSpinBox()
        self.try_width.setRange(0, 10000)
        self.try_width.setDecimals(2)
        self.try_width.setToolTip("half width of the centre search [px]: centres COR-w ... COR+w-step")
        self.try_step = QDoubleSpinBox()
        self.try_step.setRange(0.01, 1000)
        self.try_step.setDecimals(2)
        self.try_step.setToolTip("centre step [px]")
        self.try_nsino = QLineEdit()
        self.try_nsino.setToolTip("slice position as a fraction of the height (0..1), or a list [0.2, 0.8]")
        tf.addRow("search width [px]", self.try_width)
        tf.addRow("search step [px]", self.try_step)
        tf.addRow("slice (nsino, 0..1)", self.try_nsino)
        self._set_try(TRY_DEFAULTS)
        v.addWidget(tbox)
        self.geom_note = QLabel("geometry.type left at its default: a laminography angle stored in "
                                "the file switches to laminography automatically (see Input > Inspect).")
        self.geom_note.setWordWrap(True)
        self.geom_note.setStyleSheet("QLabel { color: gray; font-size: 9pt; }")
        v.addWidget(self.geom_note)

    def _set_try(self, d):
        self.try_width.setValue(float(d.get("center_search_width", TRY_DEFAULTS["center_search_width"])))
        self.try_step.setValue(float(d.get("center_search_step", TRY_DEFAULTS["center_search_step"])))
        self.try_nsino.setText(str(d.get("nsino", TRY_DEFAULTS["nsino"])))
        if hasattr(self, "fc_method"):
            i = self.fc_method.findData(d.get("center_method", TRY_DEFAULTS.get("center_method", "cpr")))
            self.fc_method.setCurrentIndex(max(i, 0))

    def try_settings(self) -> Dict[str, Any]:
        return {"center_search_width": self.try_width.value(),
                "center_search_step": self.try_step.value(),
                "nsino": self.try_nsino.text().strip() or "0.5",
                "center_method": self.fc_method.currentData() or "cpr"}

    def _update_geometry_visibility(self, *_):
        gt = self.fields["geometry.type"].get()
        for key, types in GEOM_TYPE_KEYS.items():
            if key in self._rows:
                form, lab, w = self._rows[key]
                vis = gt in types
                lab.setVisible(vis)
                w.setVisible(vis)

    def _tool_config(self, f: str) -> Optional[Dict[str, Any]]:
        ov, errs = self.overrides_checked()
        if errs:
            self.host.log("<span style='color:red;'>" + "<br>".join(errs) + "</span>")
            return None
        try:
            return TB.build_config(f, os.path.join(self.host.config_dir(), "preview_unused.h5"), ov)
        except RuntimeError as e:
            self.host.log(f"<span style='color:red;'>tomograd config: {e}</span>")
            return None

    def center_config(self, f: str) -> Optional[Dict[str, Any]]:
        """Config for centre finding: as the tabs, but without phase retrieval. A strong Paganin filter smooths
        away the detail the centre metrics compare (scan with 3.5 m / delta_beta 1000: cpr 2137 px instead of
        1686 px) and, with a halo of the whole detector, reads every projection in full (24 s instead of 2 s)."""
        cfg = self._tool_config(f)
        if cfg is not None:
            cfg.setdefault("preprocessing", {})["phase_retrieval"] = {"method": "none", "params": {}}
        return cfg

    def find_center(self):
        f = self.host.current_file()
        if not f:
            self.host.log("tomograd: select a file first")
            return
        cfg = self.center_config(f)
        if cfg is None:
            return
        kw = dict(method=self.fc_method.currentData() or "cpr", config=cfg, device=self.host.device())
        if self.fc_row.value() >= 0:
            kw["row"] = self.fc_row.value()
        rng = self.fc_range.text().strip()
        if rng:
            try:
                a, b = [float(x) for x in rng.replace(";", ",").split(",")[:2]]
                kw["search_range"] = [a, b]
            except ValueError:
                self.host.log("<span style='color:red;'>range must be 'start, stop'</span>")
                return
        self.fc_result.setText("searching ...")
        self.fc_btn.setEnabled(False)
        self._run(TB.tools().find_center, f, done=self._show_center, **kw)

    def _show_center(self, r):
        self.fc_btn.setEnabled(True)
        txt = TB.format_find_center(r)
        if r.get("ok"):
            self.last_center = round(float(r["center"]), 2)
            self.fc_use.setEnabled(True)
            conf = r.get("confidence", "?")
            color = {"high": "green", "medium": "orange"}.get(conf, "red")
            html = txt.replace("\n", "<br>")
            self.fc_result.setText(f"<span style='color:{color}'><b>{html}</b></span>")
            self.host.log(f"tomograd find_center: {html}")
        else:
            self.fc_result.setText(f"<span style='color:red'>{txt}</span>")
            self.host.log(f"<span style='color:red;'>{txt}</span>")

    def _parse_centers(self, txt: str, cor: Optional[float]) -> Optional[List[float]]:
        import numpy as np
        txt = txt.strip()
        if not txt:
            if cor is None:
                return None
            return [round(cor + d, 2) for d in range(-5, 6)]
        if ":" in txt:
            a, b, *s = [float(x) for x in txt.split(":")]
            step = s[0] if s else 1.0
            return [round(float(c), 3) for c in np.arange(a, b + step / 2, step)]
        return [float(x) for x in txt.replace(";", ",").split(",") if x.strip()]

    def center_sweep(self):
        f = self.host.current_file()
        if not f:
            self.host.log("tomograd: select a file first")
            return
        try:
            centers = self._parse_centers(self.sweep_centers.text(), self.host.current_cor())
        except ValueError:
            centers = None
        if not centers:
            self.host.log("<span style='color:red;'>centre sweep: give centres or set the COR</span>")
            return
        cfg = self._tool_config(f)
        if cfg is None:
            return
        rec = cfg.get("reconstruction", {})
        rows = None if self.preview_row.value() < 0 else [self.preview_row.value()]
        outdir = os.path.join(self.host.config_dir(), "sweeps")
        os.makedirs(outdir, exist_ok=True)
        self.sweep_btn.setEnabled(False)
        self.host.log(f"tomograd centre sweep: {len(centers)} centres {centers[0]} .. {centers[-1]}")
        self._run(TB.tools().center_sweep, f, centers=centers, rows=rows,
                  algorithm=rec.get("algorithm", "fbp"), filter=rec.get("filter", "ramp"),
                  iterations=rec.get("iterations"), config=cfg, output_dir=outdir,
                  device=self.host.device(), png=False, done=self._show_sweep, _roots=self.host.config_dir())

    def _show_sweep(self, r):
        self.sweep_btn.setEnabled(True)
        if not r.get("ok"):
            e = r.get("error", {})
            self.host.log(f"<span style='color:red;'>centre sweep failed: {e.get('message')} - {e.get('hint')}</span>")
            return
        import numpy as np
        import tifffile
        paths = []
        for st in r.get("stacks", []):
            stack = np.load(st["npy"])
            d = os.path.dirname(st["npy"])
            for i, c in enumerate(r["centers"]):
                p = os.path.join(d, f"row{st['row']:05d}_center{c:08.2f}.tiff")
                tifffile.imwrite(p, np.asarray(stack[i], dtype=np.float32))
                paths.append(p)
        self.host.log(f"tomograd centre sweep: {len(paths)} slice(s) in {r.get('elapsed_s')} s; "
                      f"{r.get('hint', '')}")
        self.host.show_images(paths, "centre sweep")

    def preview(self):
        f = self.host.current_file()
        if not f:
            self.host.log("tomograd: select a file first")
            return
        cfg = self._tool_config(f)
        if cfg is None:
            return
        rec = cfg.get("reconstruction", {})
        cor = self.host.current_cor()
        outdir = os.path.join(self.host.config_dir(), "previews")
        os.makedirs(outdir, exist_ok=True)
        self.preview_btn.setEnabled(False)
        self._run(TB.tools().preview_slice, f,
                  row=None if self.preview_row.value() < 0 else self.preview_row.value(),
                  center=cor, algorithm=rec.get("algorithm", "fbp"), filter=rec.get("filter", "ramp"),
                  iterations=rec.get("iterations"), config=cfg, output_dir=outdir,
                  device=self.host.device(), done=self._show_preview, _roots=self.host.config_dir())

    def _show_preview(self, r):
        self.preview_btn.setEnabled(True)
        if not r.get("ok"):
            e = r.get("error", {})
            self.host.log(f"<span style='color:red;'>preview failed: {e.get('message')} - {e.get('hint')}</span>")
            return
        import numpy as np
        import tifffile
        p = os.path.splitext(r["npy"])[0] + ".tiff"
        tifffile.imwrite(p, np.load(r["npy"]).astype(np.float32))
        st = r.get("stats", {})
        bad = st.get("nan_or_inf", 0)
        self.host.log(f"tomograd preview: row {r.get('row')}, centre {r.get('center_used')}, "
                      f"{r.get('algorithm')}/{r.get('filter')}, {r.get('elapsed_s')} s"
                      + (f" <span style='color:red;'>{bad} NaN/Inf pixels</span>" if bad else ""))
        for w in r.get("warnings") or []:
            self.host.log(f"<span style='color:orange;'>preview: {w}</span>")
        self.host.show_images([p], "preview")

    # -- Output ------------------------------------------------------------
    def _build_output_extras(self):
        v = self._tab("Output")
        self.overwrite_box = QCheckBox("Overwrite existing outputs (as TomoCuPy does)")
        self.overwrite_box.setToolTip("On (default, as in TomoCuPy mode): Full replaces the existing "
                                      "reconstruction of the scan. Off: Full refuses to replace it. "
                                      "The raw data are never touched. Not saved with the parameters.")
        self.overwrite_box.setChecked(True)
        self.overwrite_box.toggled.connect(self._confirm_overwrite)
        v.addWidget(self.overwrite_box)
        lab = QLabel("Full writes &lt;Recon Folder&gt;/&lt;scan&gt;_rec.h5 (/exchange/data; hdf5), "
                     "&lt;scan&gt;_rec.zarr (zarr / ome-zarr) or &lt;scan&gt;_rec/ (tiff), so View Full "
                     "finds it; the complete tomograd config is saved next to it as "
                     "&lt;scan&gt;_rec.tomograd.yaml.")
        lab.setWordWrap(True)
        lab.setStyleSheet("QLabel { color: gray; font-size: 9pt; }")
        v.addWidget(lab)

    def _confirm_overwrite(self, on):
        if not on:
            return
        ans = QMessageBox.question(
            self.tabs["Output"], "Overwrite outputs?",
            "Existing tomograd output volumes will be replaced by Full reconstructions "
            "(the raw data are never touched). Continue?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ans != QMessageBox.Yes:
            self.overwrite_box.blockSignals(True)
            self.overwrite_box.setChecked(False)
            self.overwrite_box.blockSignals(False)

    # -- Run ---------------------------------------------------------------
    def _build_run_extras(self):
        v = self._tab("Run")
        lab = QLabel("Try / Full / batch on the Main tab run tomograd with these tabs "
                     "(executable tomogui-tomograd). Check the configuration here first.")
        lab.setWordWrap(True)
        v.addWidget(lab)
        r = QHBoxLayout()
        for text, slot, tip in (
            ("Validate", self.validate, "tomograd validate_config for the selected file"),
            ("Estimate resources", self.estimate, "memory per chunk, disk, rough time"),
            ("Show YAML", self.show_yaml, "the complete config that Full would run"),
            ("Save YAML...", self.save_yaml, "save the complete tomograd config"),
            ("Load YAML...", self.load_yaml, "load a tomograd config into the tabs"),
        ):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            r.addWidget(b)
        v.addLayout(r)
        self.issue_list = QListWidget()
        self.issue_list.setMinimumHeight(110)
        v.addWidget(self.issue_list)
        self.run_text = QPlainTextEdit()
        self.run_text.setReadOnly(True)
        self.run_text.setMinimumHeight(140)
        v.addWidget(self.run_text)

    def full_config(self, f: Optional[str] = None) -> Optional[Dict[str, Any]]:
        f = f or self.host.current_file()
        if not f:
            self.issue_list.clear()
            self.issue_list.addItem("select a file in the Main tab first")
            return None
        ov, errs = self.overrides_checked()
        if errs:
            self._show_issues(errs, [])
            return None
        out = self.host.output_path(f, self.output_format())
        try:
            cfg = TB.build_config(f, out, ov)
        except RuntimeError as e:
            self._show_issues([str(e)], [])
            return None
        cor = self.host.current_cor()
        if cor is not None:
            cfg["geometry"]["rotation_center"] = cor
        if cfg["output"].get("format") in ("hdf5",):
            cfg["output"]["dataset"] = "/exchange/data"
        return cfg

    def output_format(self) -> str:
        fw = self.fields.get("output.format")
        v = fw.get() if fw else "auto"
        return "hdf5" if v in (UNSET, None, "auto") else v

    def validate(self):
        cfg = self.full_config()
        if cfg is None:
            return
        _with_roots(os.path.dirname(os.path.dirname(os.path.abspath(cfg["output"]["path"]))))
        r = TB.tools().validate_config(cfg, overwrite=self.overwrite_box.isChecked())
        if not r.get("ok"):
            e = r.get("error", {})
            self._show_issues([f"{e.get('message')} - {e.get('hint')}"], [])
            return
        errs = list(r.get("errors") or []) + list(r.get("safety_errors") or [])
        self._show_issues(errs, list(r.get("warnings") or []))
        if not errs:
            self.issue_list.insertItem(0, QListWidgetItem("config valid"))
        return r

    def _show_issues(self, errors: List[str], warnings: List[str]):
        self.issue_list.clear()
        for fw in self.fields.values():
            fw.set_issue(None)
        keys = list(self.fields) + list(self.methods) + ["reconstruction.algorithm"]
        for level, items in (("error", errors), ("warning", warnings)):
            for msg in items:
                it = QListWidgetItem(f"{level}: {msg}")
                it.setForeground(Qt.red if level == "error" else Qt.darkYellow)
                self.issue_list.addItem(it)
                k = TB.match_issue_key(msg, keys)
                if k and k in self.fields:
                    self.fields[k].set_issue(msg, level)
                elif k and k in self.methods:
                    self.methods[k].combo.setStyleSheet(
                        f"border: 2px solid {'#d9534f' if level == 'error' else '#f0ad4e'};")
                    self.methods[k].combo.setToolTip(msg)

    def estimate(self):
        cfg = self.full_config()
        if cfg is None:
            return
        self.run_text.setPlainText("estimating ...")
        self._run(TB.tools().estimate_resources, cfg,
                  done=lambda r: self.run_text.setPlainText(TB.format_estimate(r)))

    def show_yaml(self):
        cfg = self.full_config()
        if cfg is not None:
            self.run_text.setPlainText(yaml.safe_dump(cfg, sort_keys=False))

    def save_yaml(self, path: Optional[str] = None):
        cfg = self.full_config()
        if cfg is None:
            return None
        if not path:
            start = self.host.params_dir() or os.getcwd()
            path, _ = QFileDialog.getSaveFileName(
                self.tabs["Run"], "Save tomograd config",
                os.path.join(start, f"tomograd_config_{datetime.now():%Y%m%d_%H%M%S}.yaml"),
                "YAML (*.yaml *.yml)")
        if not path:
            return None
        with open(path, "w") as fh:
            fh.write("# tomograd config written by TomoGUI (run: tomograd recon <this file>)\n")
            yaml.safe_dump(cfg, fh, sort_keys=False)
        self.host.log(f"tomograd config saved: {path}")
        return path

    def load_yaml(self, path: Optional[str] = None):
        if not path:
            start = self.host.params_dir() or os.getcwd()
            path, _ = QFileDialog.getOpenFileName(self.tabs["Run"], "Load tomograd config", start,
                                                  "YAML (*.yaml *.yml);;All files (*)")
        if not path:
            return False
        with open(path) as fh:
            cfg = yaml.safe_load(fh) or {}
        self.set_from_config(cfg)
        c = TB.get_path(cfg, "geometry.rotation_center", None)
        if isinstance(c, (int, float)):
            self.host.set_cor(float(c))
        self.host.log(f"tomograd config loaded: {path}")
        return True

    # ------------------------------------------------------------ state
    def overrides_checked(self):
        """(flat overrides of the non-default values, parse errors)."""
        errors: List[str] = []
        ov: Dict[str, Any] = {}
        for key, fw in self.fields.items():
            v, err = fw.value_or_error()
            if err:
                errors.append(err)
                continue
            if not fw.is_default(v):
                ov[key] = v
        for key, sel in self.methods.items():
            m = sel.method()
            params = sel.param_values(errors)
            if m != sel.spec.default or params:
                ov[key] = {"method": m, "params": params}
        if self.algorithm is not None:
            m = self.algorithm.method()
            if m != self.algorithm.spec.default:
                ov["reconstruction.algorithm"] = m
            for name, val in self.algorithm.param_values(errors).items():
                ov[TB.algorithm_param_key(TB.describe("algorithm", m), name)] = val
        return ov, errors

    def overrides(self) -> Dict[str, Any]:
        return self.overrides_checked()[0]

    def set_from_config(self, cfg: Dict[str, Any]):
        """Set every widget from a (partial or complete) config; missing keys -> default."""
        for key, fw in self.fields.items():
            fw.set(TB.get_path(cfg, key, UNSET))
        for key, sel in self.methods.items():
            v = TB.get_path(cfg, key, UNSET)
            v = TB.normalize_method(None if v is UNSET else v)
            sel.set_value(v["method"], v["params"])
        if self.algorithm is not None:
            m = TB.get_path(cfg, "reconstruction.algorithm", self.algorithm.spec.default)
            idx = self.algorithm.combo.findData(m)
            if idx >= 0:
                self.algorithm.combo.setCurrentIndex(idx)
            d = TB.describe("algorithm", self.algorithm.method())
            vals = {}
            for name in self.algorithm.params:
                vals[name] = TB.get_path(cfg, TB.algorithm_param_key(d, name), UNSET)
            for name, fw in self.algorithm.params.items():
                fw.set(vals[name])
        if "geometry.type" in self.fields:
            self._update_geometry_visibility()

    def get_state(self) -> Dict[str, Any]:
        """JSON-serialisable state for TomoGUI's params files."""
        return {"overrides": self.overrides(), "try": self.try_settings()}

    def set_state(self, state: Dict[str, Any]):
        state = state or {}
        self.set_from_config(TB.expand(state.get("overrides") or {}))
        self._set_try(state.get("try") or TRY_DEFAULTS)

    # ------------------------------------------------------------ runner
    def write_runner_config(self) -> Optional[str]:
        """Partial config (non-default values) for tomogui-tomograd; returns the path."""
        ov, errs = self.overrides_checked()
        if errs:
            self.host.log("<span style='color:red;'>tomograd parameters: " + "; ".join(errs) + "</span>")
            return None
        d = self.host.config_dir()
        path = os.path.join(d, f"tomogui_{datetime.now():%Y%m%d_%H%M%S_%f}.yaml")
        try:
            os.makedirs(d, exist_ok=True)
            with open(path, "w") as fh:
                fh.write("# partial tomograd config from TomoGUI (non-default values); "
                         "tomogui-tomograd completes it per file with tomograd's default_config\n")
                yaml.safe_dump(TB.expand(ov), fh, sort_keys=False)
        except OSError as e:
            self.host.log(f"<span style='color:red;'>Cannot write the tomograd config to {d}: {e.strerror}. "
                          "Choose a writable Recon Folder.</span>")
            return None
        return path

    def runner_args(self) -> List[str]:
        """Flags appended to the Try / Full command in tomograd mode."""
        path = self.write_runner_config()
        if path is None:
            return ["--tomograd-config-error"]
        t = self.try_settings()
        args = ["--tomograd-config", path,
                "--center-search-width", str(t["center_search_width"]),
                "--center-search-step", str(t["center_search_step"]),
                "--center-method", str(t.get("center_method", "cpr"))]
        auto = getattr(self.host, "auto_nsino", None)
        if not (auto and auto()):          # Main-tab "Auto nsino" injects --nsino itself
            args += ["--nsino", str(t["nsino"])]
        if self.overwrite_box.isChecked():
            args.append("--overwrite")
        return args

    # ------------------------------------------------------------ worker
    def _run(self, fn, *a, done=None, _roots=None, **kw):
        if _roots:
            _with_roots(_roots)
        w = ToolWorker(fn, *a, **kw)
        self._workers.append(w)

        def _fin(r, w=w):
            try:
                if done:
                    done(r)
            finally:
                if w in self._workers:
                    self._workers.remove(w)
        w.done.connect(_fin)
        w.start()
        return w


def _with_roots(path: str):
    """Allow tomograd's agent tools to write below ``path`` (TOMOGRAD_AGENT_OUTPUT_ROOTS)."""
    path = os.path.abspath(path)
    cur = [p for p in os.environ.get("TOMOGRAD_AGENT_OUTPUT_ROOTS", "").split(os.pathsep) if p]
    if path not in cur:
        os.environ["TOMOGRAD_AGENT_OUTPUT_ROOTS"] = os.pathsep.join(cur + [path])


def format_inspect(r: Dict[str, Any]) -> str:
    if not r.get("ok"):
        e = r.get("error", {})
        return f"inspect_dataset failed: {e.get('message')}\nhint: {e.get('hint')}"
    sh = r.get("shape", {})
    rd = r.get("reader", {}) or {}
    acq = rd.get("acquisition", {}) or {}
    ang = r.get("angles", {}) or {}
    lines = [
        f"file: {r.get('path')}  ({r.get('format')}, {r.get('dtype')})",
        f"shape [view, row, col]: {sh.get('views')} x {sh.get('rows')} x {sh.get('cols')}",
        f"angles: {ang.get('count')} ({ang.get('unit_in_file')}), {ang.get('first_deg')} .. "
        f"{ang.get('last_deg')} deg, step {ang.get('step_deg_median')}, range ~{ang.get('likely_range_deg')} deg"
        + ("" if ang.get("uniform", True) else ", NON-UNIFORM"),
        f"flats: {'yes (%s)' % r.get('flats', {}).get('count') if r.get('flats', {}).get('present') else 'no'}   "
        f"darks: {'yes (%s)' % r.get('darks', {}).get('count') if r.get('darks', {}).get('present') else 'no'}",
        f"energy: {acq.get('energy_keV')} keV   pixel size: {acq.get('pixel_size_m')} m   "
        f"propagation distance: {acq.get('propagation_distance_m')} m",
        f"stored rotation axis: {acq.get('rotation_axis_px')} px   lamino angle: {acq.get('lamino_angle_deg')} deg",
        f"storage chunks: {r.get('storage_chunks')}",
    ]
    if r.get("synthetic"):
        lines.append("SYNTHETIC DATA (attribute synthetic=true) - not experimental")
    for h in r.get("hints") or []:
        lines.append(f"hint: {h}")
    for w in r.get("warnings") or []:
        lines.append(f"warning: {w}")
    return "\n".join(lines)
