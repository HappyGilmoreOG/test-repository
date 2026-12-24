"""Tag browsing and the dialogs for custom loops and gain locations.

* :class:`TagCatalog` - every tag in the controller, shared by all pickers.
* :class:`TagBrowserDialog` - searchable list of all tags, filter by type.
* :class:`TagPicker` - a tag field with autocomplete and a Browse… button.
* :class:`GainSourceWidget` - choose where a loop's gains are read/written.
* :class:`CustomLoopDialog` - define a loop from individual tags.
* :class:`GainLocationDialog` - change where a PIDE/PID loop's gains go.
* :class:`ManualControlDialog` - permission bit and output tag used in tests.
"""

from __future__ import annotations

from PySide6.QtCore import QSortFilterProxyModel, QStringListModel, Qt, QTimer
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..logix import LOOP_TYPES, CustomLoopSpec, TagIO
from ..tuning import GAIN_FORMATS
from .widgets import label
from .workers import CallWorker

NUMERIC = {"REAL", "LREAL", "DINT", "INT", "SINT", "LINT", "UDINT", "UINT", "USINT", "ULINT"}
KINDS = {  # picker kind -> (label, allowed types or None for all)
    "all": ("All types", None),
    "numeric": ("Numbers (REAL, DINT, …)", NUMERIC),
    "bool": ("BOOL", {"BOOL"}),
    "number_or_bool": ("Numbers and BOOL", NUMERIC | {"BOOL"}),
    "loop": ("PIDE / PID instructions", set(LOOP_TYPES)),
}


class TagCatalog:
    """All (tag, type) pairs from the controller, plus a lazily built Qt model."""

    def __init__(self, tags: list[tuple[str, str]]):
        self.tags = tags
        self._model: QStandardItemModel | None = None
        self._names: dict[str, list[str]] = {}

    def model(self) -> QStandardItemModel:
        if self._model is None:
            m = QStandardItemModel(len(self.tags), 2)
            m.setHorizontalHeaderLabels(["Tag", "Type"])
            for r, (name, typ) in enumerate(self.tags):
                a = QStandardItem(name)
                a.setEditable(False)
                b = QStandardItem(typ)
                b.setEditable(False)
                m.setItem(r, 0, a)
                m.setItem(r, 1, b)
            self._model = m
        return self._model

    def names(self, kind: str) -> list[str]:
        if kind not in self._names:
            allowed = KINDS[kind][1]
            self._names[kind] = [n for n, t in self.tags if allowed is None or t in allowed]
        return self._names[kind]

    def type_of(self, name: str) -> str | None:
        return dict(self.tags).get(name)


class _TagFilter(QSortFilterProxyModel):
    """Every word typed must appear in the tag name; type must be allowed."""

    def __init__(self):
        super().__init__()
        self.words: list[str] = []
        self.allowed: set[str] | None = None

    def set_filter(self, text: str, allowed: set[str] | None):
        self.words = text.lower().split()
        self.allowed = allowed
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):  # noqa: N802 - Qt API
        m = self.sourceModel()
        if self.allowed is not None and m.index(row, 1, parent).data() not in self.allowed:
            return False
        name = m.index(row, 0, parent).data().lower()
        return all(w in name for w in self.words)


class TagBrowserDialog(QDialog):
    def __init__(self, catalog: TagCatalog, kind: str = "all", title: str = "Choose a tag",
                 initial: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(720, 560)
        self.catalog = catalog
        v = QVBoxLayout(self)
        v.addWidget(label(
            "Every tag in the controller, including members of UDTs and AOIs and "
            "program tags (Program:Name.Tag). Type any part of the name - several words "
            "narrow it down, e.g. <i>tic420 pv</i>. Double-click to choose.", "muted"))
        row = QHBoxLayout()
        self.search = QLineEdit(initial)
        self.search.setPlaceholderText("🔍  Search tags…")
        self.search.setClearButtonEnabled(True)
        self.type_combo = QComboBox()
        for k, (lab, _) in KINDS.items():
            if k != "number_or_bool":
                self.type_combo.addItem(lab, k)
        idx = self.type_combo.findData(kind if kind != "number_or_bool" else "all")
        self.type_combo.setCurrentIndex(max(idx, 0))
        row.addWidget(self.search, 1)
        row.addWidget(self.type_combo)
        v.addLayout(row)

        self.proxy = _TagFilter()
        self.proxy.setSourceModel(catalog.model())
        self.view = QTableView()
        self.view.setModel(self.proxy)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.SingleSelection)
        self.view.verticalHeader().setVisible(False)
        self.view.verticalHeader().setDefaultSectionSize(24)  # compact rows
        self.view.setAlternatingRowColors(True)
        self.view.setShowGrid(False)
        self.view.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.view.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.view.doubleClicked.connect(lambda _i: self.accept())
        v.addWidget(self.view, 1)
        self.count = label("", "muted")
        v.addWidget(self.count)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Use this tag")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

        self._timer = QTimer(self, singleShot=True, interval=200)  # debounce typing
        self._timer.timeout.connect(self._apply)
        self.search.textChanged.connect(lambda _t: self._timer.start())
        self.type_combo.currentIndexChanged.connect(lambda _i: self._apply())
        self._apply()
        self.search.setFocus()

    def _apply(self):
        allowed = KINDS[self.type_combo.currentData()][1]
        self.proxy.set_filter(self.search.text(), allowed)
        self.count.setText(f"{self.proxy.rowCount():,} of {len(self.catalog.tags):,} tags")
        if self.proxy.rowCount():
            self.view.selectRow(0)

    def selected(self) -> str | None:
        idx = self.view.currentIndex()
        if not idx.isValid():
            return None
        return self.proxy.index(idx.row(), 0).data()


class TagPicker(QWidget):
    """Tag name field with autocomplete (matches anywhere in the name) and Browse…."""

    def __init__(self, catalog: TagCatalog, kind: str = "numeric", placeholder: str = "",
                 title: str = "Choose a tag"):
        super().__init__()
        self.catalog, self.kind, self.title = catalog, kind, title
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(placeholder or "Start typing a tag name…")
        comp = QCompleter(QStringListModel(catalog.names(kind)), self)
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        comp.setFilterMode(Qt.MatchContains)
        comp.setMaxVisibleItems(15)
        self.edit.setCompleter(comp)
        self.type_label = QLabel("")
        self.type_label.setObjectName("muted")
        self.type_label.setMinimumWidth(48)
        btn = QPushButton("Browse…")
        btn.clicked.connect(self._browse)
        h.addWidget(self.edit, 1)
        h.addWidget(self.type_label)
        h.addWidget(btn)
        self.edit.textChanged.connect(self._update_type)

    def _update_type(self, text: str):
        t = self.catalog.type_of(text.strip())
        self.type_label.setText(t or ("?" if text.strip() else ""))
        self.type_label.setToolTip("" if t else "Not found in the tag list (array element "
                                   "or alias?) – use 'Check tags' to confirm it can be read.")

    def _browse(self):
        dlg = TagBrowserDialog(self.catalog, self.kind, self.title, self.text(), self)
        if dlg.exec() == QDialog.Accepted and dlg.selected():
            self.setText(dlg.selected())

    def text(self) -> str:
        return self.edit.text().strip()

    def setText(self, t: str):  # noqa: N802 - Qt naming
        self.edit.setText(t or "")


class GainSourceWidget(QWidget):
    """Where gains are read from / written to: a PIDE/PID instruction's own gain
    members, or three separate tags in a chosen format."""

    def __init__(self, catalog: TagCatalog, default_pid_tag: str = ""):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.rb_native = QRadioButton("The PIDE / PID instruction's own gains")
        self.rb_tags = QRadioButton("Separate gain tags elsewhere in the PLC")
        grp = QButtonGroup(self)
        grp.addButton(self.rb_native)
        grp.addButton(self.rb_tags)

        v.addWidget(self.rb_native)
        self.native_box = QWidget()
        nf = QFormLayout(self.native_box)
        nf.setContentsMargins(24, 0, 0, 0)
        self.pid_tag = TagPicker(catalog, "loop", "PIDE or PID tag",
                                 "Choose the PIDE / PID instruction")
        self.pid_tag.setText(default_pid_tag)
        self.pid_tag.edit.setToolTip("The gain form (dependent / independent) is read from "
                                     "the instruction automatically.")
        nf.addRow("Instruction tag", self.pid_tag)
        v.addWidget(self.native_box)

        v.addWidget(self.rb_tags)
        self.tags_box = QWidget()
        tv = QVBoxLayout(self.tags_box)
        tv.setContentsMargins(24, 0, 0, 0)
        tv.addWidget(label(
            "Use this when your logic copies HMI / recipe gain tags into the PID every "
            "scan – gains written straight to the PID would be overwritten.", "muted"))
        tf = QFormLayout()
        tv.addLayout(tf)
        self.format = QComboBox()
        for f in GAIN_FORMATS.values():
            self.format.addItem(f.label, f.key)
        self.p_tag = TagPicker(catalog, "numeric", title="Choose the proportional gain tag")
        self.i_tag = TagPicker(catalog, "numeric", title="Choose the integral gain tag")
        self.d_tag = TagPicker(catalog, "numeric", "Optional – leave empty if none",
                               title="Choose the derivative gain tag")
        self.p_lab, self.i_lab, self.d_lab = QLabel(), QLabel(), QLabel()
        tf.addRow("Units", self.format)
        tf.addRow(self.p_lab, self.p_tag)
        tf.addRow(self.i_lab, self.i_tag)
        tf.addRow(self.d_lab, self.d_tag)
        v.addWidget(self.tags_box)

        self.format.currentIndexChanged.connect(self._update_labels)
        self.rb_native.toggled.connect(self._update_enabled)
        self.rb_native.setChecked(True)
        self._update_labels()
        self._update_enabled()

    def _update_labels(self):
        f = GAIN_FORMATS[self.format.currentData()]
        names = ("Gain (Kc)", "Reset", "Derivative (Td)") if f.reset else (
            ("Gain (Kc)", "Integral time (Ti)", "Derivative time (Td)") if f.dependent
            else ("Kp", "Ki", "Kd"))
        for lab, n, u in zip((self.p_lab, self.i_lab, self.d_lab), names, f.units):
            lab.setText(f"{n} [{u}]" if u else n)

    def _update_enabled(self):
        native = self.rb_native.isChecked()
        self.native_box.setEnabled(native)
        self.tags_box.setEnabled(not native)

    def set_spec(self, spec: dict | None):
        if not spec or spec.get("kind") == "native":
            self.rb_native.setChecked(True)
            if spec:
                self.pid_tag.setText(spec.get("tag", ""))
            return
        self.rb_tags.setChecked(True)
        self.p_tag.setText(spec.get("p", ""))
        self.i_tag.setText(spec.get("i", ""))
        self.d_tag.setText(spec.get("d", ""))
        i = self.format.findData(spec.get("format", "DEP_MIN"))
        self.format.setCurrentIndex(max(i, 0))

    def spec(self) -> dict:
        """Raises ValueError with a user-facing message if incomplete."""
        if self.rb_native.isChecked():
            if not self.pid_tag.text():
                raise ValueError("Choose the PIDE / PID instruction that holds the gains.")
            t = self.pid_tag.catalog.type_of(self.pid_tag.text())
            return {"kind": "native", "tag": self.pid_tag.text(),
                    **({"instruction": t} if t in LOOP_TYPES else {})}
        if not self.p_tag.text() or not self.i_tag.text():
            raise ValueError("Choose at least the proportional and integral gain tags.")
        return {"kind": "tags", "p": self.p_tag.text(), "i": self.i_tag.text(),
                "d": self.d_tag.text(), "format": self.format.currentData()}

    def tags(self) -> list[str]:
        try:
            s = self.spec()
        except ValueError:
            return []
        if s["kind"] == "native":
            return []  # members are checked when the loop is opened
        return [t for t in (s["p"], s["i"], s["d"]) if t]


def check_tags(io: TagIO, tags: list[str]) -> list[tuple[str, str, bool]]:
    """Read each tag on its own so every problem is reported. -> (tag, text, ok)."""
    out = []
    for t in dict.fromkeys(tags):  # unique, keep order
        try:
            v = io.read([t])[t]
            out.append((t, f"{v:.4g}" if isinstance(v, float) else str(v), True))
        except Exception as exc:  # noqa: BLE001 - shown to the user
            out.append((t, str(exc), False))
    return out


class _CheckMixin:
    """'Check tags' button: reads the chosen tags in the background."""

    def _start_check(self, tags: list[str], out: QLabel):
        if not tags:
            out.setText("Fill in the tags first.")
            return
        out.setText("Reading…")
        w = CallWorker(check_tags, self.io, tags)
        w.done.connect(lambda res: out.setText(self._format_check(res)))
        w.failed.connect(lambda m: out.setText(f"⚠ {m}"))
        w.finished.connect(w.deleteLater)
        self._check_worker = w  # keep a reference while it runs
        w.start()

    @staticmethod
    def _format_check(res) -> str:
        rows = []
        for tag, text, ok in res:
            colour = "#1a7f37" if ok else "#cf222e"
            mark = "✔" if ok else "✖"
            rows.append(f"<span style='color:{colour}'>{mark}</span> {tag} = <b>{text}</b>"
                        if ok else f"<span style='color:{colour}'>{mark} {tag}: {text}</span>")
        bad = sum(1 for r in res if not r[2])
        head = "All tags read OK." if not bad else f"{bad} tag(s) could not be read."
        return f"<b>{head}</b><br>" + "<br>".join(rows)


class CustomLoopDialog(QDialog, _CheckMixin):
    """Define a loop by picking its tags."""

    def __init__(self, io: TagIO, catalog: TagCatalog, spec: CustomLoopSpec | None = None,
                 taken_names: set[str] | None = None, parent=None):
        super().__init__(parent)
        self.io, self.catalog = io, catalog
        self.taken = (taken_names or set()) - ({spec.name} if spec else set())
        self.setWindowTitle("Custom loop" if spec is None else f"Edit {spec.name}")
        self.resize(900, 860)
        outer = QVBoxLayout(self)
        outer.addWidget(label(
            "Use this for loops whose PID isn't listed – e.g. a PID inside an AOI, or "
            "control built another way. Pick the tags the tool needs; they are saved for "
            "this controller.", "muted"))

        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 0, 0)

        f0 = QFormLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("e.g. TIC420 HTST heating")
        f0.addRow("Loop name", self.name)
        v.addLayout(f0)

        g1 = QGroupBox("1.  Measurements")
        f1 = QFormLayout(g1)
        self.pv = TagPicker(catalog, "numeric", title="Choose the process value (PV) tag")
        self.sp = TagPicker(catalog, "numeric", title="Choose the setpoint (SP) tag")
        self.cv = TagPicker(catalog, "numeric", title="Choose the output (CV) tag")
        f1.addRow("Process value (PV)", self.pv)
        f1.addRow("Setpoint (SP)", self.sp)
        f1.addRow("Output (CV)", self.cv)
        self.pv_min, self.pv_max = self._spin(0.0), self._spin(100.0)
        self.cv_min, self.cv_max = self._spin(0.0), self._spin(100.0)
        f1.addRow("PV range", self._pair(self.pv_min, self.pv_max, "engineering units"))
        f1.addRow("Output range", self._pair(self.cv_min, self.cv_max, "= 0 % … 100 %"))
        self.action = QComboBox()
        self.action.addItem("Reverse – more output raises the PV (e.g. heating, filling)", True)
        self.action.addItem("Direct – more output lowers the PV (e.g. cooling, venting)", False)
        f1.addRow("Control action", self.action)
        v.addWidget(g1)

        g2 = QGroupBox("2.  Manual control (used only while a test runs)")
        v2 = QVBoxLayout(g2)
        v2.addWidget(label(
            "During a test the tool switches the loop to manual and writes the output. "
            "Afterwards it puts the manual tag back exactly as it was.", "muted"))
        f2 = QFormLayout()
        v2.addLayout(f2)
        self.manual = TagPicker(catalog, "number_or_bool", "BOOL that selects manual",
                                "Choose the manual / auto mode tag")
        self.polarity = QComboBox()
        self.polarity.addItem("1 = Manual", 1)
        self.polarity.addItem("0 = Manual  (the tag is an 'Auto' bit)", 0)
        self.manual_cv = TagPicker(catalog, "numeric", "Same as the output tag",
                                   "Choose the tag to write the manual output to")
        self.status = TagPicker(catalog, "number_or_bool", "Optional – same as the manual tag",
                                "Choose a tag that confirms manual mode")
        f2.addRow("Manual mode tag", self.manual)
        f2.addRow("Meaning", self.polarity)
        f2.addRow("Write output to", self.manual_cv)
        f2.addRow("Mode feedback", self.status)
        v.addWidget(g2)

        g3 = QGroupBox("3.  Gains – where to read and write them")
        l3 = QVBoxLayout(g3)
        self.gains = GainSourceWidget(catalog)
        l3.addWidget(self.gains)
        v.addWidget(g3)

        g4 = QGroupBox("4.  Check")
        l4 = QVBoxLayout(g4)
        btn = QPushButton("Check tags – read them all now")
        btn.clicked.connect(lambda: self._start_check(self._all_tags(), self.check_out))
        self.check_out = label("Reads every tag above once so you can confirm they're right "
                               "(nothing is written).", "muted")
        self.check_out.setTextFormat(Qt.RichText)
        l4.addWidget(btn)
        l4.addWidget(self.check_out)
        v.addWidget(g4)
        v.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidget(body)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        outer.addWidget(bb)
        if spec:
            self._load(spec)

    @staticmethod
    def _spin(v: float) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(-1e9, 1e9)
        s.setDecimals(3)
        s.setMinimumWidth(110)
        s.setValue(v)
        return s

    @staticmethod
    def _pair(a, b, hint: str) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(QLabel("min"))
        h.addWidget(a)
        h.addWidget(QLabel("max"))
        h.addWidget(b)
        hl = QLabel(hint)
        hl.setObjectName("muted")
        h.addWidget(hl, 1)
        return w

    def _load(self, s: CustomLoopSpec):
        self.name.setText(s.name)
        self.pv.setText(s.pv_tag)
        self.sp.setText(s.sp_tag)
        self.cv.setText(s.cv_tag)
        self.pv_min.setValue(s.pv_min)
        self.pv_max.setValue(s.pv_max)
        self.cv_min.setValue(s.cv_min)
        self.cv_max.setValue(s.cv_max)
        self.action.setCurrentIndex(0 if s.reverse_acting else 1)
        self.manual.setText(s.manual_tag)
        self.polarity.setCurrentIndex(0 if s.manual_value else 1)
        self.manual_cv.setText(s.manual_cv_tag)
        self.status.setText(s.manual_status_tag)
        self.gains.set_spec(s.gains)

    def _all_tags(self) -> list[str]:
        tags = [w.text() for w in (self.pv, self.sp, self.cv, self.manual, self.manual_cv,
                                   self.status) if w.text()]
        return tags + self.gains.tags()

    def spec(self) -> CustomLoopSpec:
        """Raises ValueError with a user-facing message if something is missing."""
        name = self.name.text().strip()
        if not name:
            raise ValueError("Give the loop a name.")
        if name in self.taken:
            raise ValueError(f"There is already a loop called '{name}'.")
        for w, what in ((self.pv, "process value"), (self.sp, "setpoint"),
                        (self.cv, "output"), (self.manual, "manual mode")):
            if not w.text():
                raise ValueError(f"Choose the {what} tag.")
        if self.pv_max.value() == self.pv_min.value():
            raise ValueError("PV range: max must be different from min.")
        if self.cv_max.value() == self.cv_min.value():
            raise ValueError("Output range: max must be different from min.")
        return CustomLoopSpec(
            name=name,
            pv_tag=self.pv.text(),
            sp_tag=self.sp.text(),
            cv_tag=self.cv.text(),
            manual_tag=self.manual.text(),
            manual_value=int(self.polarity.currentData()),
            manual_cv_tag=self.manual_cv.text(),
            manual_status_tag=self.status.text(),
            pv_min=self.pv_min.value(),
            pv_max=self.pv_max.value(),
            cv_min=self.cv_min.value(),
            cv_max=self.cv_max.value(),
            reverse_acting=bool(self.action.currentData()),
            gains=self.gains.spec(),
        )

    def _accept(self):
        try:
            self.result_spec = self.spec()
        except ValueError as exc:
            QMessageBox.warning(self, "Incomplete", str(exc))
            return
        self.accept()


class GainLocationDialog(QDialog, _CheckMixin):
    """Choose where a PIDE / PID loop's gains are written."""

    def __init__(self, io: TagIO, catalog: TagCatalog, loop_tag: str, spec: dict | None,
                 parent=None):
        super().__init__(parent)
        self.io = io
        self.setWindowTitle(f"Where are the gains for {loop_tag}?")
        self.resize(760, 520)
        v = QVBoxLayout(self)
        v.addWidget(label(
            f"Choose where the autotuner reads the current gains of <b>{loop_tag}</b> and "
            "writes new ones. This choice is saved for this controller.", "muted"))
        self.gains = GainSourceWidget(catalog, loop_tag)
        self.gains.set_spec(spec or {"kind": "native", "tag": loop_tag})
        v.addWidget(self.gains)
        btn = QPushButton("Check gain tags – read them now")
        out = label("", "muted")
        out.setTextFormat(Qt.RichText)
        btn.clicked.connect(lambda: self._start_check(self.gains.tags(), out))
        v.addWidget(btn)
        v.addWidget(out)
        v.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _accept(self):
        try:
            self.result_spec = self.gains.spec()
        except ValueError as exc:
            QMessageBox.warning(self, "Incomplete", str(exc))
            return
        self.accept()


class ManualControlDialog(QDialog, _CheckMixin):
    """How the autotuner takes a loop to manual during a test:
    an optional permission bit, and (PIDE / PID) which tag the output is
    written to."""

    def __init__(self, io: TagIO, catalog: TagCatalog, loop_name: str, settings: dict,
                 native_output: str | None, parent=None):
        """native_output: e.g. "TIC101.CVProg"; None for custom loops (their
        output tag is part of the loop setup)."""
        super().__init__(parent)
        self.io = io
        self.native_output = native_output
        self.setWindowTitle(f"Manual control – {loop_name}")
        self.resize(760, 600 if native_output else 400)
        v = QVBoxLayout(self)
        v.addWidget(label(
            f"How the autotuner takes <b>{loop_name}</b> to manual and moves its output "
            "while a test runs. Everything is put back as it was when the test ends – "
            "finished, aborted or failed.", "muted"))

        # -- output tag (PIDE / PID only)
        self.cv_tag = None
        if native_output:
            g1 = QGroupBox("Write the output to")
            l1 = QVBoxLayout(g1)
            self.rb_native = QRadioButton(f"The instruction itself: {native_output}  (default)")
            self.rb_other = QRadioButton("Another tag:")
            grp = QButtonGroup(self)
            grp.addButton(self.rb_native)
            grp.addButton(self.rb_other)
            l1.addWidget(self.rb_native)
            row = QHBoxLayout()
            row.addWidget(self.rb_other)
            self.cv_tag = TagPicker(catalog, "numeric", "e.g. the tag wired to CVProg",
                                    "Choose the tag to write the manual output to")
            row.addWidget(self.cv_tag, 1)
            l1.addLayout(row)
            l1.addWidget(label(
                "Choose another tag when the instruction's output input is driven by logic. "
                "Typical case: in a function block sheet the PIDE's <b>CVProg</b> pin is "
                "wired from a tag (often named like <i>…_SO</i>), so anything written to "
                "CVProg is overwritten every scan and the test stops with \"the output did "
                "not follow\". Pick the tag that feeds the pin. Values are written in % of "
                "output (0–100), the same as CVProg.", "muted"))
            self.rb_other.toggled.connect(self.cv_tag.setEnabled)
            v.addWidget(g1)

        # -- permission bit
        g2 = QGroupBox("Manual permission bit")
        l2 = QVBoxLayout(g2)
        self.enable = QCheckBox("Set a bit before taking manual")
        l2.addWidget(self.enable)
        l2.addWidget(label(
            "For programs that block manual mode unless a bit is on (e.g. "
            "<i>Tuning_Enable</i>). The autotuner sets it, then takes manual; afterwards it "
            "puts the bit back to the value it had before.", "muted"))
        self.box = QWidget()
        f = QFormLayout(self.box)
        f.setContentsMargins(24, 0, 0, 0)
        self.tag = TagPicker(catalog, "number_or_bool", "BOOL that allows manual",
                             "Choose the manual permission bit")
        self.value = QComboBox()
        self.value.addItem("Set it to 1 during the test", 1)
        self.value.addItem("Set it to 0 during the test (bit that blocks manual)", 0)
        f.addRow("Permission bit", self.tag)
        f.addRow("During a test", self.value)
        l2.addWidget(self.box)
        v.addWidget(g2)

        btn = QPushButton("Check tags – read them now")
        out = label("", "muted")
        out.setTextFormat(Qt.RichText)
        btn.clicked.connect(lambda: self._start_check(self._tags(), out))
        v.addWidget(btn)
        v.addWidget(out)
        v.addWidget(label(
            "⚠ These stay in effect for the whole test. If the PC or network fails mid-test "
            "the autotuner can't put them back – make sure your logic handles that safely.",
            "muted"))
        v.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

        self.enable.toggled.connect(self.box.setEnabled)
        if settings.get("permit_tag"):
            self.enable.setChecked(True)
            self.tag.setText(settings["permit_tag"])
            self.value.setCurrentIndex(0 if int(settings.get("permit_value", 1)) else 1)
        self.box.setEnabled(self.enable.isChecked())
        if self.cv_tag is not None:
            other = bool(settings.get("cv_tag"))
            (self.rb_other if other else self.rb_native).setChecked(True)
            self.cv_tag.setText(settings.get("cv_tag", ""))
            self.cv_tag.setEnabled(other)

    def _tags(self) -> list[str]:
        tags = []
        if self.cv_tag is not None:
            tags.append(self.cv_tag.text() if self.rb_other.isChecked() else self.native_output)
        if self.enable.isChecked() and self.tag.text():
            tags.append(self.tag.text())
        return [t for t in tags if t]

    def _accept(self):
        if self.enable.isChecked() and not self.tag.text():
            QMessageBox.warning(self, "Incomplete", "Choose the permission bit, or untick "
                                "'Set a bit before taking manual'.")
            return
        use_other = self.cv_tag is not None and self.rb_other.isChecked()
        if use_other and not self.cv_tag.text():
            QMessageBox.warning(self, "Incomplete", "Choose the tag to write the output to, "
                                "or select the instruction itself.")
            return
        self.result_settings = {
            "permit_tag": self.tag.text() if self.enable.isChecked() else "",
            "permit_value": int(self.value.currentData()),
            "cv_tag": self.cv_tag.text() if use_other else "",
        }
        self.accept()
