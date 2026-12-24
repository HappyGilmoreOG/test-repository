"""Reusable widgets: stepper header, value tiles, cards and trend plots."""

from __future__ import annotations

from collections import deque

import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

PV_COLOR = "#1f6feb"
SP_COLOR = "#d29922"
CV_COLOR = "#2da44e"
ALT_COLOR = "#8c959f"

STYLE = """
QWidget { font-size: 10pt; color: #1f2328; }
QMainWindow, QWidget#page { background: #f6f8fa; }
QFrame#card { background: white; border: 1px solid #d0d7de; border-radius: 8px; }
QLabel#h1 { font-size: 16pt; font-weight: 600; }
QLabel#h2 { font-size: 11pt; font-weight: 600; }
QLabel#muted { color: #59636e; }
QLabel#warn { color: #9a6700; background: #fff8c5; border: 1px solid #d4a72c;
              border-radius: 6px; padding: 6px; }
QLabel#error { color: #d1242f; background: #ffebe9; border: 1px solid #ff818266;
               border-radius: 6px; padding: 6px; }
QLabel#ok { color: #1a7f37; background: #dafbe1; border: 1px solid #4ac26b66;
            border-radius: 6px; padding: 6px; }
QPushButton { padding: 6px 14px; border-radius: 6px; border: 1px solid #d0d7de;
              background: #f6f8fa; }
QPushButton:hover { background: #eef1f4; }
QPushButton:disabled { color: #8c959f; }
QPushButton#primary { background: #1f883d; color: white; border: 1px solid #1a7f37;
                      font-weight: 600; }
QPushButton#primary:hover { background: #1a7f37; }
QPushButton#primary:disabled { background: #94d3a2; border-color: #94d3a2; }
QPushButton#danger { background: #cf222e; color: white; border: 1px solid #a40e26;
                     font-weight: 600; }
QPushButton#danger:disabled { background: #f0a8ae; border-color: #f0a8ae; }
QRadioButton#choice { font-weight: 600; }
QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox { padding: 4px; border: 1px solid #d0d7de;
                      border-radius: 5px; background: white; }
QDialog, QMessageBox, QScrollArea > QWidget > QWidget { background: #f6f8fa; }
QTableWidget, QTableView { background: white; color: #1f2328; border: 1px solid #d0d7de;
               border-radius: 6px; gridline-color: #eaeef2;
               alternate-background-color: #f3f6f9;
               selection-background-color: #1f6feb; selection-color: white; }
QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox { background: white; color: #1f2328; }
QComboBox QAbstractItemView { background: white; color: #1f2328;
               selection-background-color: #1f6feb; selection-color: white; }
QHeaderView::section { background: #f6f8fa; border: none; border-bottom: 1px solid #d0d7de;
                       padding: 4px; font-weight: 600; }
QTreeWidget { background: white; border: 1px solid #d0d7de; border-radius: 6px; }
QGroupBox { font-weight: 600; border: 1px solid #d0d7de; border-radius: 8px;
            margin-top: 10px; background: white; padding-top: 6px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
"""


def card(parent: QWidget | None = None) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame(parent)
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(14, 12, 14, 12)
    return f, lay


def label(text: str, kind: str | None = None, wrap: bool = True) -> QLabel:
    lab = QLabel(text)
    if kind:
        lab.setObjectName(kind)
    lab.setWordWrap(wrap)
    lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return lab


class Stepper(QWidget):
    """Horizontal 1-2-3-4 step indicator. Completed steps are clickable."""

    step_clicked = Signal(int)

    def __init__(self, titles: list[str]):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 10, 16, 10)
        self.buttons: list[QPushButton] = []
        for i, t in enumerate(titles):
            b = QPushButton(f"{i + 1}  {t}")
            b.setFlat(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, i=i: self.step_clicked.emit(i))
            self.buttons.append(b)
            lay.addWidget(b)
            if i < len(titles) - 1:
                line = QFrame()
                line.setFrameShape(QFrame.HLine)
                line.setStyleSheet("color: #d0d7de;")
                line.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                lay.addWidget(line)
        self.set_state(0, 0)

    def set_state(self, current: int, reachable: int):
        for i, b in enumerate(self.buttons):
            if i == current:
                css = "background:#1f6feb; color:white; font-weight:600; border:none;"
            elif i <= reachable:
                css = "background:#ddf4ff; color:#0969da; border:none;"
            else:
                css = "background:transparent; color:#8c959f; border:none;"
            b.setStyleSheet(f"QPushButton {{ {css} border-radius: 14px; padding: 6px 14px; }}")
            b.setEnabled(i <= reachable)


class ValueTile(QFrame):
    """Big number with a caption, e.g. live PV."""

    def __init__(self, caption: str, color: str = "#1f2328"):
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        cap = QLabel(caption)
        cap.setObjectName("muted")
        self.value = QLabel("—")
        self.value.setStyleSheet(f"font-size: 18pt; font-weight: 600; color: {color};")
        lay.addWidget(cap)
        lay.addWidget(self.value)

    def set(self, text: str):
        self.value.setText(text)


class TrendPlot(pg.GraphicsLayoutWidget):
    """Two stacked, x-linked plots: PV & SP (engineering units) above CV (%)."""

    def __init__(self, max_points: int | None = None, pv_units: str = ""):
        super().__init__()
        self.setBackground("w")
        self.max_points = max_points
        self.top = self.addPlot(row=0, col=0)
        self.bottom = self.addPlot(row=1, col=0)
        self.ci.layout.setRowStretchFactor(0, 3)
        self.ci.layout.setRowStretchFactor(1, 2)
        self.bottom.setXLink(self.top)
        for p in (self.top, self.bottom):
            p.showGrid(x=True, y=True, alpha=0.15)
            p.addLegend(offset=(10, 5), labelTextColor="#1f2328")
            for ax in ("left", "bottom"):
                p.getAxis(ax).setPen("#8c959f")
                p.getAxis(ax).setTextPen("#59636e")
        self.top.hideAxis("bottom")
        self.bottom.setLabel("bottom", "Time", "s")
        self.bottom.setLabel("left", "Output", "%")
        self.set_pv_units(pv_units)
        self.sp_curve = self.top.plot(name="SP", pen=pg.mkPen(SP_COLOR, width=2, style=Qt.DashLine))
        self.pv_curve = self.top.plot(name="PV", pen=pg.mkPen(PV_COLOR, width=2))
        self.cv_curve = self.bottom.plot(name="CV", pen=pg.mkPen(CV_COLOR, width=2))
        self.clear_data()

    def set_pv_units(self, units: str):
        self.top.setLabel("left", "PV / SP", units)

    def clear_data(self):
        n = self.max_points
        self.t, self.pv, self.sp, self.cv = (deque(maxlen=n) for _ in range(4))
        self._redraw()

    def add(self, t: float, pv: float, sp: float, cv: float):
        self.t.append(t)
        self.pv.append(pv)
        self.sp.append(sp)
        self.cv.append(cv)
        self._redraw()

    def _redraw(self):
        t = list(self.t)
        self.pv_curve.setData(t, list(self.pv))
        self.sp_curve.setData(t, list(self.sp))
        self.cv_curve.setData(t, list(self.cv))


class ComparePlot(pg.GraphicsLayoutWidget):
    """Plots several named PV/CV traces for comparison (preview / model fit)."""

    def __init__(self, top_label: str = "PV", bottom_label: str | None = "Output"):
        super().__init__()
        self.setBackground("w")
        self.top = self.addPlot(row=0, col=0)
        self.bottom = self.addPlot(row=1, col=0) if bottom_label else None
        plots = [self.top] + ([self.bottom] if self.bottom else [])
        for p in plots:
            p.showGrid(x=True, y=True, alpha=0.15)
            p.addLegend(offset=(10, 5), labelTextColor="#1f2328")
            for ax in ("left", "bottom"):
                p.getAxis(ax).setPen("#8c959f")
                p.getAxis(ax).setTextPen("#59636e")
        self.top.setLabel("left", top_label)
        if self.bottom:
            self.ci.layout.setRowStretchFactor(0, 3)
            self.ci.layout.setRowStretchFactor(1, 2)
            self.bottom.setXLink(self.top)
            self.bottom.setLabel("left", bottom_label, "%")
            self.bottom.setLabel("bottom", "Time", "s")
            self.top.hideAxis("bottom")
        else:
            self.top.setLabel("bottom", "Time", "s")

    def reset(self):
        # NB: not named clear() - GraphicsLayoutWidget binds an instance
        # attribute of that name which removes the plots themselves.
        for p in (self.top, self.bottom):
            if p is None:
                continue
            for item in p.listDataItems():
                p.removeItem(item)
            if p.legend is not None:
                p.legend.clear()
            p.enableAutoRange()

    def plot_top(self, x, y, name, color, width=2, dash=False):
        style = Qt.DashLine if dash else Qt.SolidLine
        self.top.plot(x, y, name=name, pen=pg.mkPen(color, width=width, style=style))

    def plot_bottom(self, x, y, name, color, width=2, dash=False):
        if self.bottom is None:
            return
        style = Qt.DashLine if dash else Qt.SolidLine
        self.bottom.plot(x, y, name=name, pen=pg.mkPen(color, width=width, style=style))
