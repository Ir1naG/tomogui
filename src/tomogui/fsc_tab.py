"""Resolution tab: Fourier shell correlation of a reconstructed volume (see ``fsc.py`` for the method).

Works for TomoCuPy and tomograd reconstructions (TIFF folder, HDF5, Zarr / OME-Zarr, multi-page TIFF, .npy).
Only a cube of ``Region`` voxels is read, so it works on volumes of any size.
"""
from __future__ import annotations

import os
from typing import Any, Dict, Optional

from PyQt5.QtCore import QThread, pyqtSignal
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox,
                             QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QSpinBox, QTableWidget,
                             QTableWidgetItem, QVBoxLayout, QWidget)

from . import fsc as F

# fixed colour per criterion (categorical slots 1-6 of the validated default palette; colour follows the
# criterion, never its position in the selection); thresholds are dashed so they never rely on colour alone
_COL_LIGHT = {"half_bit": "#257de0", "one_bit": "#f47230", "3sigma": "#00b894", "2sigma": "#f2a600",
              "0.143": "#ee7fac", "0.5": "#008a17"}
_COL_DARK = {"half_bit": "#338ced", "one_bit": "#e76624", "3sigma": "#00a888", "2sigma": "#d28e05",
             "0.143": "#e24d8b", "0.5": "#0aac23"}
_DEFAULT_ON = ("half_bit", "one_bit", "3sigma", "0.143", "0.5")


class _Worker(QThread):
    done = pyqtSignal(object)

    def __init__(self, req: Dict[str, Any]):
        super().__init__()
        self.req = req

    def run(self):
        r = self.req
        try:
            va, ca = F.open_volume(r["a"], r.get("dataset") or None)
            try:
                A, sl = F.read_roi(va, r["size"], r["center"], r["two_d"])
            finally:
                ca()
            B = None
            if r.get("b"):
                vb, cb = F.open_volume(r["b"], r.get("dataset") or None)
                try:
                    if tuple(vb.shape) != tuple(va.shape):
                        raise ValueError(f"the volumes differ in shape: {tuple(va.shape)} vs {tuple(vb.shape)}")
                    B = F.read_roi(vb, r["size"], r["center"], r["two_d"])[0]
                finally:
                    cb()
            res = F.evaluate(A, B, r["px"], r["criteria"], r["window"])
            res["roi"] = [[s.start, s.stop] for s in sl]
            res["volume_shape"] = [int(s) for s in va.shape]
            self.done.emit(res)
        except Exception as e:  # noqa: BLE001  shown in the tab
            self.done.emit({"error": f"{type(e).__name__}: {e}"})


class FSCTab(QWidget):
    """FSC / resolution estimate of a reconstructed volume. ``host`` (the main window, optional) provides
    the pixel size (``pixel_size_input``) and the reconstruction folder (``recon_folder()``)."""

    def __init__(self, host=None, parent=None):
        super().__init__(parent)
        self.host = host
        self.worker: Optional[_Worker] = None
        self.result: Optional[Dict[str, Any]] = None
        lay = QVBoxLayout(self)

        g = QGroupBox("Volumes")
        fl = QFormLayout(g)
        self.path_a = QLineEdit()
        self.path_a.setPlaceholderText("reconstruction: TIFF folder, .h5, .zarr, .tif or .npy")
        fl.addRow("Volume", self._path_row(self.path_a))
        self.path_b = QLineEdit()
        self.path_b.setPlaceholderText("optional: second, independent reconstruction (e.g. odd projections)")
        self.path_b.setToolTip("Two reconstructions of the same sample from independent halves of the data "
                               "(e.g. even / odd projections) give the reportable FSC. Empty: the single "
                               "volume is split by voxel parity (optimistic, max 0.25 cycles/pixel).")
        fl.addRow("Second volume", self._path_row(self.path_b))
        self.dataset = QLineEdit()
        self.dataset.setPlaceholderText("auto (/exchange/data or the first 3-D dataset)")
        fl.addRow("HDF5/Zarr dataset", self.dataset)
        lay.addWidget(g)

        g = QGroupBox("Pixel size and region")
        fl = QFormLayout(g)
        row = QHBoxLayout()
        self.px = QDoubleSpinBox()
        self.px.setDecimals(4)
        self.px.setRange(0.0, 1e6)
        self.px.setSingleStep(0.01)
        self.px.setSuffix(" µm")
        self.px.setToolTip("Sample pixel size of the unbinned projections (0: results in pixels only).")
        self.px.setValue(self._host_px())
        self.binning = QComboBox()
        for b in (1, 2, 4, 8, 16):
            self.binning.addItem(f"× {b}", b)
        self.binning.setToolTip("Reconstruction binning (TomoCuPy --binning 1 = × 2, 2 = × 4, ...).")
        self.eff = QLabel()
        row.addWidget(self.px)
        row.addWidget(QLabel("binning"))
        row.addWidget(self.binning)
        row.addWidget(self.eff, 1)
        fl.addRow("Pixel size", row)
        self.px.valueChanged.connect(self._update_eff)
        self.binning.currentIndexChanged.connect(self._update_eff)
        self.size = QSpinBox()
        self.size.setRange(16, 2048)
        self.size.setSingleStep(32)
        self.size.setValue(256)
        self.size.setSuffix(" voxels")
        self.size.setToolTip("Edge of the analysed cube (only this region is read). Choose a region inside "
                             "the sample: air or a cut edge lowers the curve.")
        fl.addRow("Region", self.size)
        row = QHBoxLayout()
        self.center = []
        for ax in ("z", "y", "x"):
            s = QSpinBox()
            s.setRange(-1, 10 ** 7)
            s.setValue(-1)
            s.setSpecialValueText("middle")
            s.setPrefix(f"{ax} ")
            self.center.append(s)
            row.addWidget(s)
        fl.addRow("Region centre", row)
        row = QHBoxLayout()
        self.two_d = QCheckBox("one slice (FRC)")
        self.two_d.setToolTip("Fourier ring correlation of the central slice of the region instead of a 3-D FSC.")
        self.window = QComboBox()
        self.window.addItems(["tukey", "hann", "none"])
        self.window.setToolTip("Apodisation of the region edges (tukey keeps the central 75 % flat).")
        row.addWidget(self.two_d)
        row.addWidget(QLabel("window"))
        row.addWidget(self.window)
        row.addStretch(1)
        fl.addRow("Options", row)
        lay.addWidget(g)

        g = QGroupBox("Criteria")
        row = QHBoxLayout(g)
        self.crit = {}
        tips = {"half_bit": "½-bit information (van Heel & Schatz 2005)",
                "one_bit": "1-bit information (van Heel & Schatz 2005)",
                "3sigma": "3σ above noise correlation (van Heel 1987)", "2sigma": "2σ above noise correlation",
                "0.143": "resolution of the full-data map from two half-data maps (Rosenthal & Henderson 2003)",
                "0.5": "fixed 0.5 (conservative)"}
        for k, lab in F.CRITERIA.items():
            c = QCheckBox(lab)
            c.setChecked(k in _DEFAULT_ON)
            c.setToolTip(tips[k])
            self.crit[k] = c
            row.addWidget(c)
        row.addStretch(1)
        lay.addWidget(g)

        row = QHBoxLayout()
        self.run_btn = QPushButton("Compute FSC")
        self.run_btn.clicked.connect(self.compute)
        self.csv_btn = QPushButton("Save CSV…")
        self.csv_btn.setEnabled(False)
        self.csv_btn.clicked.connect(self.save_csv)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        row.addWidget(self.run_btn)
        row.addWidget(self.csv_btn)
        row.addWidget(self.status, 1)
        lay.addLayout(row)

        self.canvas = None
        try:
            from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg
            from matplotlib.figure import Figure
            self.fig = Figure(figsize=(6, 3.4), tight_layout=True)
            self.canvas = FigureCanvasQTAgg(self.fig)
            self.canvas.setMinimumHeight(260)
            lay.addWidget(self.canvas, 3)
        except Exception:  # noqa: BLE001  no matplotlib Qt backend: table only
            self.fig = None
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Criterion", "Frequency", "Resolution (period)", "Half period",
                                              "Period [px]"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setMinimumHeight(7 * self.table.verticalHeader().defaultSectionSize() + 4)
        lay.addWidget(self.table, 1)
        self.notes = QLabel("")
        self.notes.setWordWrap(True)
        lay.addWidget(self.notes)
        self._update_eff()

    # ------------------------------------------------------------------------------------------ helpers
    def _path_row(self, edit: QLineEdit) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(edit, 1)
        bf = QPushButton("File…")
        bf.clicked.connect(lambda: self._browse(edit, folder=False))
        bd = QPushButton("Folder…")
        bd.setToolTip("TIFF slice folder or .zarr store")
        bd.clicked.connect(lambda: self._browse(edit, folder=True))
        h.addWidget(bf)
        h.addWidget(bd)
        return w

    def _start_dir(self) -> str:
        cur = self.path_a.text().strip()
        if cur:
            return os.path.dirname(cur.rstrip("/"))
        try:
            return self.host.recon_folder() or ""
        except Exception:  # noqa: BLE001
            return ""

    def _browse(self, edit: QLineEdit, folder: bool):
        if folder:
            p = QFileDialog.getExistingDirectory(self, "Reconstruction folder / Zarr store", self._start_dir())
        else:
            p, _ = QFileDialog.getOpenFileName(self, "Reconstruction", self._start_dir(),
                                               "Volumes (*.h5 *.hdf5 *.tif *.tiff *.npy *.zarr);;All files (*)")
        if p:
            edit.setText(p)

    def _host_px(self) -> float:
        try:
            return float(self.host.pixel_size_input.value())
        except Exception:  # noqa: BLE001
            return 0.0

    def pixel_size_um(self) -> Optional[float]:
        v = self.px.value() * int(self.binning.currentData())
        return v if v > 0 else None

    def _update_eff(self, *_):
        p = self.pixel_size_um()
        self.eff.setText(f"volume voxel {p:.4g} µm" if p else "results in pixels")

    def request(self) -> Dict[str, Any]:
        return {"a": self.path_a.text().strip(), "b": self.path_b.text().strip(),
                "dataset": self.dataset.text().strip(), "size": int(self.size.value()),
                "center": [None if s.value() < 0 else int(s.value()) for s in self.center],
                "two_d": self.two_d.isChecked(), "window": self.window.currentText(),
                "criteria": [k for k, c in self.crit.items() if c.isChecked()], "px": self.pixel_size_um()}

    # ------------------------------------------------------------------------------------------ actions
    def compute(self):
        r = self.request()
        if not r["a"]:
            self.status.setText("Choose a reconstructed volume.")
            return
        if not r["criteria"]:
            self.status.setText("Tick at least one criterion.")
            return
        if self.worker is not None and self.worker.isRunning():
            return
        self.run_btn.setEnabled(False)
        self.status.setText("Reading the region and computing…")
        self.worker = _Worker(r)
        self.worker.done.connect(self._done)
        self.worker.start()

    def _done(self, res: Dict[str, Any]):
        self.run_btn.setEnabled(True)
        if "error" in res:
            self.status.setText(f"<span style='color:#dc3c3d'>✖ {res['error']}</span>")
            return
        self.result = res
        self.csv_btn.setEnabled(True)
        z = res["roi"]
        self.status.setText(f"{'pair' if res['mode'] == 'pair' else 'single volume (split)'} · region "
                            + " × ".join(f"[{a}, {b})" for a, b in z) + f" of {res['volume_shape']}")
        self.notes.setText(" ".join(res["notes"]))
        self._fill_table(res)
        self._plot(res)
        log = getattr(self.host, "log_output", None)
        if log is not None:
            best = ", ".join(f"{r['label']} {self._res_txt(r)}" for r in res["results"])
            log.append(f"FSC {os.path.basename(self.request()['a'].rstrip('/'))}: {best}")

    @staticmethod
    def _res_txt(r: Dict[str, Any]) -> str:
        lim = "≤ " if r["limited"] else ""
        if r["period_um"]:
            return f"{lim}{r['period_um']:.3g} µm"
        return f"{lim}{r['period_px']:.3g} px"

    def _fill_table(self, res: Dict[str, Any]):
        px = res["pixel_size_um"]
        self.table.setRowCount(len(res["results"]))
        for i, r in enumerate(res["results"]):
            lim = "≤ " if r["limited"] else ""
            vals = [r["label"] + (" (Nyquist limit)" if r["limited"] else ""),
                    f"{r['freq_per_um']:.4g} µm⁻¹" if px else f"{r['freq']:.4g} cycles/px",
                    f"{lim}{r['period_um']:.4g} µm" if px else "-",
                    f"{lim}{r['half_period_um']:.4g} µm" if px else "-",
                    f"{lim}{r['period_px']:.3g}"]
            for j, v in enumerate(vals):
                self.table.setItem(i, j, QTableWidgetItem(v))

    def _dark(self) -> bool:
        return self.palette().window().color().lightness() < 128

    def _plot(self, res: Dict[str, Any]):
        if self.fig is None:
            return
        dark = self._dark()
        surf, ink, ink2, grid = (("#191919", "#efefef", "#9c9c9c", "#383838") if dark
                                 else ("#ffffff", "#191919", "#666666", "#e6e6e6"))
        cols = _COL_DARK if dark else _COL_LIGHT
        self.fig.clear()
        self.fig.set_facecolor(surf)
        ax = self.fig.add_subplot(111)
        ax.set_facecolor(surf)
        px = res["pixel_size_um"]
        x = res["freq_per_um"] if px else res["freq"]
        for r in res["results"]:
            k = r["criterion"]
            ax.plot(x, res["thresholds"][k], ls="--", lw=1.5, color=cols[k], label=r["label"])
            if not r["limited"]:
                fx = r["freq_per_um"] if px else r["freq"]
                yv = float(F.np.interp(r["freq"], res["freq"], res["thresholds"][k]))
                ax.plot([fx], [yv], "o", ms=7, color=cols[k], mec=surf, mew=2, zorder=5)
        ax.plot(x, res["fsc"], lw=2, color=ink, label="FSC" if res["mode"] == "pair" else "FSC (split)", zorder=4)
        ax.set_ylim(-0.1, 1.05)
        ax.set_xlim(0, x[-1] * 1.02)
        ax.set_xlabel("spatial frequency [µm⁻¹]" if px else "spatial frequency [cycles/pixel]", color=ink2)
        ax.set_ylabel("correlation", color=ink2)
        ax.tick_params(colors=ink2, labelsize=8)
        for s in ax.spines.values():
            s.set_color(grid)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.grid(True, color=grid, lw=0.6)
        ax.axhline(0, color=ink2, lw=0.6)
        leg = ax.legend(fontsize=8, frameon=False, ncol=2, loc="upper right")
        for t in leg.get_texts():
            t.set_color(ink)
        if px:  # labels on top: the period of a few round frequencies (same scale, no second axis)
            fmax = float(x[-1])
            cand = [p * 10.0 ** e for e in range(-3, 5) for p in (1, 2, 5)]
            per = [d for d in cand if 1.0 / d <= fmax and 1.0 / d >= fmax * 0.08][-6:]
            top = ax.twiny()
            top.set_xlim(ax.get_xlim())
            top.set_xticks([1.0 / d for d in per])
            top.set_xticklabels([f"{d:g}" for d in per])
            top.set_xlabel("period [µm]", color=ink2, fontsize=8)
            top.tick_params(colors=ink2, labelsize=7)
            for s_ in top.spines.values():
                s_.set_visible(False)
        self.canvas.draw_idle()

    def save_csv(self):
        if not self.result:
            return
        base = os.path.splitext(os.path.basename(self.path_a.text().strip().rstrip("/")))[0] or "volume"
        p, _ = QFileDialog.getSaveFileName(self, "Save FSC curve", os.path.join(self._start_dir(),
                                                                                f"{base}_fsc.csv"), "CSV (*.csv)")
        if p:
            try:
                F.to_csv(self.result, p)
                self.status.setText(f"saved {p}")
            except Exception as e:  # noqa: BLE001
                self.status.setText(f"<span style='color:#dc3c3d'>✖ {e}</span>")
