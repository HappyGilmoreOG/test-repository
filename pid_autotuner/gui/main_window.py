"""Main window: a four-step wizard (Connect → Select loop → Test → Tune & apply)."""

from __future__ import annotations

import json
import math
from datetime import datetime

import numpy as np
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..experiments import (
    RelayParams,
    SafetyLimits,
    StabilityCriteria,
    StepParams,
    TestOutcome,
    suggest_limits,
)
from .. import __version__, history, profiles, updates
from ..logix import CustomLoop, CustomLoopSpec, LogixConnection, LoopAdapter, make_loop
from ..simulator import SimulatedController
from ..tuning import (
    FOPDT,
    PIDGains,
    TuningProposal,
    all_rules,
    lambda_from_speed,
    dead_time_advice,
    simulate_closed_loop,
    simulate_fopdt,
    stability_margins,
)
from .widgets import (
    ALT_COLOR,
    CV_COLOR,
    PV_COLOR,
    SP_COLOR,
    STYLE,
    ComparePlot,
    Stepper,
    TrendPlot,
    TrendScaleBar,
    ValueTile,
    card,
    label,
)
from .tag_dialogs import (
    CustomLoopDialog,
    GainLocationDialog,
    ManualControlDialog,
    TagBrowserDialog,
    TagCatalog,
)
from .workers import CallWorker, StatusPoller, TestWorker

STEPS = ["Connect", "Select loop", "Run test", "Tune && apply"]


def fmt(v: float, digits: int = 3) -> str:
    if v is None:
        return "—"
    if math.isinf(v):
        return "∞ (off)"
    return f"{v:.{digits}g}" if abs(v) < 1e4 else f"{v:.0f}"


def use_light_theme(app: QApplication) -> None:
    """Always use the app's light colours, even when Windows is in dark mode
    (otherwise dialogs mix Windows' dark backgrounds with our dark text)."""
    from PySide6.QtGui import QPalette

    try:  # Qt 6.8+: tell Qt to ignore the system colour scheme
        app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    except AttributeError:
        pass
    app.setStyle("Fusion")
    pal = QPalette()
    for role, colour in (
        (QPalette.Window, "#f6f8fa"), (QPalette.WindowText, "#1f2328"),
        (QPalette.Base, "#ffffff"), (QPalette.AlternateBase, "#f3f6f9"),
        (QPalette.Text, "#1f2328"), (QPalette.Button, "#f6f8fa"),
        (QPalette.ButtonText, "#1f2328"), (QPalette.ToolTipBase, "#ffffff"),
        (QPalette.ToolTipText, "#1f2328"), (QPalette.Highlight, "#1f6feb"),
        (QPalette.HighlightedText, "#ffffff"), (QPalette.PlaceholderText, "#6e7781"),
        (QPalette.Link, "#0969da"),
    ):
        pal.setColor(role, QColor(colour))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor("#8c959f"))
    app.setPalette(pal)
    app.setStyleSheet(STYLE)  # dialogs get the same look as the main window


def open_loop(io, kind: str, ident, typ: str | None, key: str):
    """(background) Open a loop and read its gains, so problems with any of its
    tags show up straight away. -> (loop, gain values)"""
    if kind == "custom":
        loop = CustomLoop(io, ident)
    else:
        loop = make_loop(io, ident, typ, profiles.gain_override(key, ident))
    mc = profiles.manual_control(key, loop_id(loop))
    extra = [t for t in (mc.get("permit_tag"), mc.get("cv_tag")) if t]
    if extra:
        io.read(extra)  # fail now, not mid-test, if a tag can't be read
    if mc.get("permit_tag"):
        loop.set_manual_permit(mc["permit_tag"], mc.get("permit_value", 1))
    if mc.get("cv_tag") and kind != "custom":
        loop.set_manual_output_tag(mc["cv_tag"])
    loop.read_status()
    return loop, loop.gain_store.read_values()


def loop_id(loop: LoopAdapter) -> str:
    """Key for per-loop saved settings."""
    return f"custom:{loop.tag}" if loop.instruction == "Custom" else loop.tag


def write_and_read(loop: LoopAdapter, gains: PIDGains | None, values: dict | None = None):
    """(background) Write gains (or raw values), then read back what's stored."""
    if gains is not None:
        loop.write_gains(gains)
    else:
        loop.write_native_gains(values)
    return loop.gain_store.read_values()


def short(tag: str) -> str:
    """Member name for instruction members (Tag.KP -> KP), full name otherwise."""
    return tag.rsplit(".", 1)[-1] if tag.count(".") and tag.rsplit(".", 1)[-1] in (
        "PGain", "IGain", "DGain", "KP", "KI", "KD") else tag


def page_widget() -> tuple[QWidget, QVBoxLayout]:
    w = QWidget()
    w.setObjectName("page")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(20, 12, 20, 12)
    lay.setSpacing(10)
    return w, lay


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Logix PID Autotuner  {__version__}")
        self.resize(1320, 860)
        self.setStyleSheet(STYLE)

        self.io = None
        self.loop: LoopAdapter | None = None
        self.original_gains: dict[str, float] | None = None  # stored values at open
        self.cur_values: dict[str, float] = {}  # stored gain values, last read
        self.cur_gains: PIDGains | None = None  # the same, in standard form
        self.catalog: TagCatalog | None = None
        self.custom_specs: dict[str, CustomLoopSpec] = {}
        self.outcome: TestOutcome | None = None
        self.proposals: list[TuningProposal] = []
        self.test_worker: TestWorker | None = None
        self._workers: list = []
        self.reachable = 0

        self.poller = StatusPoller(0.5)
        self.poller.status.connect(self._on_poll)
        self.poller.error.connect(lambda m: self.statusBar().showMessage(f"Read error: {m}", 5000))
        self.poller.start()

        central = QWidget()
        central.setObjectName("page")
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        self.stepper = Stepper(STEPS)
        self.stepper.step_clicked.connect(self.go)
        root.addWidget(self.stepper)
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self.stack.addWidget(self._build_connect())
        self.stack.addWidget(self._build_select())
        self.stack.addWidget(self._build_test())
        self.stack.addWidget(self._build_results())

        self.conn_label = QLabel("Not connected")
        self.loop_label = QLabel("")
        self.statusBar().addWidget(self.conn_label)
        self.statusBar().addPermanentWidget(self.loop_label)
        self.btn_update = QPushButton(f"v{__version__} · Check for updates")
        self.btn_update.setFlat(True)
        self.btn_update.setCursor(Qt.PointingHandCursor)
        self.btn_update.clicked.connect(lambda: self._check_updates(quiet=False))
        self.statusBar().addPermanentWidget(self.btn_update)
        self._update: updates.UpdateInfo | None = None
        self.go(0)

    # ------------------------------------------------------------ navigation
    def go(self, idx: int):
        if self.test_worker is not None and self.test_worker.isRunning() and idx != 2:
            QMessageBox.information(self, "Test running", "Abort the running test first.")
            return
        idx = min(idx, self.reachable)
        self.stack.setCurrentIndex(idx)
        self.stepper.set_state(idx, self.reachable)
        if idx == 2:
            self._prepare_test_page()
        if idx == 3:
            self._refresh_results()

    def unlock(self, idx: int):
        self.reachable = max(self.reachable, idx)
        self.stepper.set_state(self.stack.currentIndex(), self.reachable)

    def _run_bg(self, fn, on_done, on_fail, *args):
        w = CallWorker(fn, *args)
        w.done.connect(on_done)
        w.failed.connect(on_fail)
        w.finished.connect(lambda: self._workers.remove(w))
        self._workers.append(w)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        w.finished.connect(QApplication.restoreOverrideCursor)
        w.start()

    # ============================================================ 1. CONNECT
    def _build_connect(self) -> QWidget:
        w, lay = page_widget()
        lay.addWidget(label("Connect to a controller", "h1"))
        lay.addWidget(label(
            "Choose a ControlLogix / CompactLogix controller on your network, or start the "
            "simulator to practise without touching a real process.", "muted"))

        row = QHBoxLayout()
        self.conn_group = QButtonGroup(self)

        c1, l1 = card()
        self.rb_plc = QRadioButton("Logix controller (EtherNet/IP)")
        self.rb_plc.setObjectName("choice")
        self.rb_plc.setChecked(True)
        l1.addWidget(self.rb_plc)
        form = QFormLayout()
        self.ip_edit = QLineEdit("192.168.1.10")
        self.ip_edit.setPlaceholderText("IP address of the controller or Ethernet module")
        self.slot_spin = QSpinBox()
        self.slot_spin.setRange(0, 16)
        form.addRow("IP address", self.ip_edit)
        form.addRow("Processor slot", self.slot_spin)
        l1.addLayout(form)
        l1.addWidget(label(
            "ControlLogix: the chassis slot of the CPU. CompactLogix: leave at 0. "
            "Routing through other modules: type the full path in the IP box, e.g. "
            "10.0.0.5/bp/2/enet/192.168.1.10/bp/0 and leave slot empty.", "muted"))
        l1.addStretch(1)

        c2, l2 = card()
        self.rb_sim = QRadioButton("Simulator (no hardware)")
        self.rb_sim.setObjectName("choice")
        l2.addWidget(self.rb_sim)
        l2.addWidget(label(
            "Simulated PIDE and PID loops to practise on – fast and slow, noisy, long dead "
            "time, a loop that blocks manual, a wired CVProg and a custom AOI loop.",
            "muted"))
        f2 = QFormLayout()
        self.sim_speed = QComboBox()
        self.sim_speed.addItems(["1× (real time)", "5×", "20×"])
        self.sim_speed.setCurrentIndex(1)
        f2.addRow("Simulation speed", self.sim_speed)
        l2.addLayout(f2)
        l2.addStretch(1)

        for rb in (self.rb_plc, self.rb_sim):
            self.conn_group.addButton(rb)
        c1.mousePressEvent = lambda e: self.rb_plc.setChecked(True)
        c2.mousePressEvent = lambda e: self.rb_sim.setChecked(True)
        row.addWidget(c1, 1)
        row.addWidget(c2, 1)
        lay.addLayout(row)

        hc, hl = card()
        hrow = QHBoxLayout()
        hrow.addWidget(label("Recent tuning", "h2", wrap=False))
        hrow.addStretch(1)
        self.btn_hist_open = QPushButton("Open loop")
        self.btn_hist_open.setToolTip("Connect to that controller (if needed) and open the loop")
        self.btn_hist_open.clicked.connect(self._history_open)
        self.btn_hist_details = QPushButton("Details…")
        self.btn_hist_details.clicked.connect(self._history_details)
        self.btn_hist_clear = QPushButton("Clear history…")
        self.btn_hist_clear.clicked.connect(self._history_clear)
        for b in (self.btn_hist_open, self.btn_hist_details, self.btn_hist_clear):
            hrow.addWidget(b)
        hl.addLayout(hrow)
        self.hist_table = QTableWidget(0, 5)
        self.hist_table.setHorizontalHeaderLabels(
            ["When", "Loop", "Controller", "Gains (before → after)", "Process model"])
        self.hist_table.verticalHeader().setVisible(False)
        self.hist_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.hist_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.hist_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.hist_table.setAlternatingRowColors(True)
        hh = self.hist_table.horizontalHeader()
        for col in (0, 1, 2):
            hh.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.hist_table.setMinimumHeight(170)
        self.hist_table.doubleClicked.connect(lambda _i: self._history_open())
        self.hist_table.itemSelectionChanged.connect(self._history_buttons)
        hl.addWidget(self.hist_table, 1)
        self.hist_empty = label("No tuning yet. Each time you write gains to a loop it's "
                                "listed here.", "muted")
        hl.addWidget(self.hist_empty)
        lay.addWidget(hc, 1)

        safety, sl = card()
        sl.addWidget(label("⚠  Safety", "h2"))
        sl.addWidget(label(
            "Autotuning moves the output of a live process. Only run tests with the "
            "agreement of operations, with the process in a safe, steady state, and with "
            "someone able to intervene. The tool always returns the loop to its original "
            "mode at the end of a test or if anything goes wrong, but it is not a safety "
            "system.", "muted"))
        lay.addWidget(safety)
        self.conn_msg = label("", None)
        lay.addWidget(self.conn_msg)
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.btn_disconnect = QPushButton("Disconnect")
        self.btn_disconnect.clicked.connect(self._disconnect)
        self.btn_disconnect.setEnabled(False)
        self.btn_connect = QPushButton("Connect  →")
        self.btn_connect.setObjectName("primary")
        self.btn_connect.clicked.connect(self._connect)
        btns.addWidget(self.btn_disconnect)
        btns.addWidget(self.btn_connect)
        lay.addLayout(btns)
        self._history_refresh()
        return w

    # ---- tuning history --------------------------------------------------
    def _history_refresh(self):
        self.hist_entries = history.entries()
        t = self.hist_table
        t.setRowCount(len(self.hist_entries))
        for r, e in enumerate(self.hist_entries):
            try:
                when = datetime.fromisoformat(e.get("time", "")).strftime("%Y-%m-%d %H:%M")
            except ValueError:
                when = e.get("time", "?")
            loop = e.get("loop", "?")
            loop = loop[len("custom:"):] + " (custom)" if loop.startswith("custom:") else loop
            if e.get("action") == "restored":
                change = "Original gains restored: " + history.describe_gains(e.get("after"))
            else:
                change = (f"{history.describe_gains(e.get('before'))}  →  "
                          f"{history.describe_gains(e.get('after'))}")
                if e.get("method"):
                    change += f"   [{e['method']}]"
            m = e.get("model") or {}
            model = (f"K {m['K']:.3g} · τ {m['tau_s']:.3g} s · θ {m['theta_s']:.3g} s"
                     if {"K", "tau_s", "theta_s"} <= m.keys() else "")
            for c, text in enumerate([when, loop, history.controller_name(e), change, model]):
                it = QTableWidgetItem(text)
                it.setToolTip(text)
                t.setItem(r, c, it)
        t.setVisible(bool(self.hist_entries))
        self.hist_empty.setVisible(not self.hist_entries)
        self.btn_hist_clear.setEnabled(bool(self.hist_entries))
        self._history_buttons()

    def _history_selected(self) -> dict | None:
        r = self.hist_table.currentRow()
        if r < 0 or not self.hist_table.selectedItems() or r >= len(self.hist_entries):
            return None
        return self.hist_entries[r]

    def _history_buttons(self):
        sel = self._history_selected() is not None
        self.btn_hist_open.setEnabled(sel)
        self.btn_hist_details.setEnabled(sel)

    def _record_history(self, action: str, before_values: dict, after_values: dict):
        lp = self.loop
        store = lp.gain_store
        entry = {
            "action": action,
            "controller": self.io.key,
            "controller_desc": self.io.description,
            "loop": loop_id(lp),
            "instruction": lp.instruction,
            "gains_location": store.describe(),
            "before": history.gains_dict(store.values_to_gains(before_values)),
            "after": history.gains_dict(store.values_to_gains(after_values)),
            "before_values": before_values,
            "after_values": after_values,
        }
        if action == "tuned" and self.outcome is not None:
            entry["test"] = self.outcome.kind
            m = self.model
            if m is not None:
                entry["model"] = {"K": m.K, "tau_s": m.tau, "theta_s": m.theta}
            r = self.rules_table.currentRow()
            if r > 0 and r - 1 < len(self.proposals):
                p = self.proposals[r - 1]
                g = self.final_gains()
                same = (math.isclose(g.Kc, p.gains.Kc, rel_tol=1e-3)
                        and math.isclose(g.Td, p.gains.Td, rel_tol=1e-3, abs_tol=1e-6)
                        and (math.isinf(g.Ti) and math.isinf(p.gains.Ti)
                             or math.isclose(g.Ti, p.gains.Ti, rel_tol=1e-3)))
                entry["method"] = p.method + ("" if same else ", adjusted")
            else:
                entry["method"] = "manual entry"
        try:
            history.add(entry)
        except OSError as exc:  # history is a convenience: never block the write
            self._set_msg(self.apply_msg, f"Gains written, but history not saved: {exc}",
                          "error")
        self._history_refresh()

    def _history_details(self):
        e = self._history_selected()
        if e is None:
            return
        lines = [f"<b>{e.get('loop')}</b> ({e.get('instruction', '?')}) on "
                 f"{e.get('controller_desc') or history.controller_name(e)}",
                 f"When: {e.get('time', '?').replace('T', ' ')}",
                 f"Gains location: {e.get('gains_location', '?')}"]
        if e.get("action") == "restored":
            lines.append("Original gains were restored.")
        else:
            if e.get("test"):
                lines.append(f"Test: {e['test']}")
            if e.get("method"):
                lines.append(f"Tuning: {e['method']}")
            m = e.get("model")
            if m:
                lines.append(f"Model: K = {m['K']:.4g} %/%, τ = {m['tau_s']:.4g} s, "
                             f"θ = {m['theta_s']:.4g} s")
        lines.append(f"Before: {history.describe_gains(e.get('before'))}")
        lines.append(f"After: {history.describe_gains(e.get('after'))}")
        bv, av = e.get("before_values") or {}, e.get("after_values") or {}
        if av:
            rows = "".join(
                f"<tr><td>{k}</td><td align=right>{fmt(bv.get(k, float('nan')), 5)}</td>"
                f"<td align=right>{fmt(v, 5)}</td></tr>" for k, v in av.items())
            lines.append("<table cellspacing=6><tr><th align=left>Tag</th><th>Before</th>"
                         f"<th>After</th></tr>{rows}</table>")
        box = QMessageBox(self)
        box.setWindowTitle("Tuning history")
        box.setTextFormat(Qt.RichText)
        box.setText("<br>".join(lines))
        box.exec()

    def _history_clear(self):
        if QMessageBox.question(self, "Clear history",
                                "Delete the whole tuning history on this PC?") != QMessageBox.Yes:
            return
        history.clear()
        self._history_refresh()

    def _history_open(self):
        """Open the entry's loop: right away if connected to its controller,
        otherwise fill in the connection and connect first."""
        e = self._history_selected()
        if e is None:
            return
        lid = e.get("loop", "")
        target = ("custom", lid[len("custom:"):]) if lid.startswith("custom:") else ("loop", lid)
        key = e.get("controller", "")
        if self.io is not None and self.io.key == key:
            self.go(1)
            self._populate_loops(select=target)
            return
        if key == "simulator":
            self.rb_sim.setChecked(True)
        elif key.startswith("logix:"):
            self.rb_plc.setChecked(True)
            self.ip_edit.setText(key[len("logix:"):])  # full path, slot included
        else:
            return
        self._pending_open = target
        self._connect()

    def _connect(self):
        self._disconnect()
        self.btn_connect.setEnabled(False)
        self.conn_msg.setObjectName("muted")
        self.conn_msg.setText("Connecting…")
        self.conn_msg.setStyleSheet("")
        if self.rb_sim.isChecked():
            speed = [1.0, 5.0, 20.0][self.sim_speed.currentIndex()]
            fn, args = SimulatedController, (speed,)
        else:
            ip = self.ip_edit.text().strip()
            path = ip if "/" in ip else f"{ip}/{self.slot_spin.value()}"
            fn, args = LogixConnection, (path,)
        self._run_bg(fn, self._connected, self._connect_failed, *args)

    def _connected(self, io):
        self.io = io
        self.btn_connect.setEnabled(True)
        self.btn_disconnect.setEnabled(True)
        self._set_msg(self.conn_msg, f"Connected to {io.description}.", "ok")
        self.conn_label.setText(f"● {io.description}")
        self.catalog = TagCatalog(io.browse_tags())
        self._populate_loops(select=getattr(self, "_pending_open", None))
        self._pending_open = None
        self.unlock(1)
        self.go(1)

    def _connect_failed(self, msg):
        self._pending_open = None
        self.btn_connect.setEnabled(True)
        self._set_msg(self.conn_msg, f"Could not connect: {msg}", "error")

    def _disconnect(self):
        self.poller.set_loop(None)
        if self.io is not None:
            self.io.close()
        self.io = None
        self.loop = None
        self.reachable = 0
        self.btn_disconnect.setEnabled(False)
        self.conn_msg.setText("")
        self.conn_msg.setStyleSheet("")
        self.conn_label.setText("Not connected")
        self.loop_label.setText("")
        self.stepper.set_state(0, 0)

    @staticmethod
    def _set_msg(lab: QLabel, text: str, kind: str):
        lab.setObjectName(kind)
        lab.setText(text)
        lab.style().unpolish(lab)
        lab.style().polish(lab)

    # ======================================================== 2. SELECT LOOP
    def _build_select(self) -> QWidget:
        w, lay = page_widget()
        lay.addWidget(label("Select the loop to tune", "h1"))
        split = QSplitter(Qt.Horizontal)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.loop_filter = QLineEdit()
        self.loop_filter.setPlaceholderText("🔍  Filter loops…")
        self.loop_filter.textChanged.connect(self._filter_loops)
        ll.addWidget(self.loop_filter)
        self.loop_tree = QTreeWidget()
        self.loop_tree.setHeaderLabels(["Loop", "Type"])
        self.loop_tree.setRootIsDecorated(False)
        self.loop_tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.loop_tree.itemSelectionChanged.connect(self._loop_selected)
        ll.addWidget(self.loop_tree, 1)
        ll.addWidget(label(
            "PID / PIDE instructions are found automatically, including ones inside UDTs "
            "and AOIs. Loop not listed? Set it up from its tags:", "muted"))
        crow = QHBoxLayout()
        b = QPushButton("＋  New custom loop…")
        b.setToolTip("Pick the PV, setpoint, output and manual tags of any loop")
        b.clicked.connect(lambda: self._edit_custom(None))
        self.btn_edit_custom = QPushButton("Edit…")
        self.btn_edit_custom.clicked.connect(lambda: self._edit_custom(self._selected_custom()))
        self.btn_del_custom = QPushButton("Delete")
        self.btn_del_custom.clicked.connect(self._delete_custom)
        for x in (b, self.btn_edit_custom, self.btn_del_custom):
            crow.addWidget(x)
        crow.addStretch(1)
        ll.addLayout(crow)
        brow = QHBoxLayout()
        b2 = QPushButton("🔍  Browse all tags…")
        b2.setToolTip("Look through every tag in the controller; choose a PID / PIDE to open it")
        b2.clicked.connect(self._browse_all)
        brow.addWidget(b2)
        b3 = QPushButton("Save tag list…")
        b3.setToolTip("Save the controller's tag list and data types to a text file – "
                      "useful for troubleshooting if a loop isn't found")
        b3.clicked.connect(self._save_tag_list)
        brow.addWidget(b3)
        brow.addStretch(1)
        ll.addLayout(brow)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        tiles = QHBoxLayout()
        self.tile_pv = ValueTile("Process value (PV)", PV_COLOR)
        self.tile_sp = ValueTile("Setpoint (SP)", SP_COLOR)
        self.tile_cv = ValueTile("Output (CV)", CV_COLOR)
        self.tile_mode = ValueTile("Mode")
        for t in (self.tile_pv, self.tile_sp, self.tile_cv, self.tile_mode):
            tiles.addWidget(t)
        rl.addLayout(tiles)
        self.loop_info = label("Select a loop on the left.", "muted")
        info_card, icl = card()
        icl.addWidget(label("Loop configuration", "h2"))
        icl.addWidget(self.loop_info)
        grow = QHBoxLayout()
        self.btn_gain_loc = QPushButton("Change where gains are written…")
        self.btn_gain_loc.setToolTip(
            "Choose between the instruction's own gains and separate gain tags "
            "(e.g. HMI tags your logic copies into the PID)")
        self.btn_gain_loc.clicked.connect(self._change_gain_location)
        self.btn_gain_loc.setEnabled(False)
        grow.addWidget(self.btn_gain_loc)
        self.btn_permit = QPushButton("Manual control…")
        self.btn_permit.setToolTip(
            "Which tag the test writes the output to (e.g. the tag wired to a PIDE's "
            "CVProg), and a bit to turn on if your program only allows manual while it's set")
        self.btn_permit.clicked.connect(self._change_permit)
        self.btn_permit.setEnabled(False)
        grow.addWidget(self.btn_permit)
        grow.addStretch(1)
        icl.addLayout(grow)
        rl.addWidget(info_card)
        self.live_trend = TrendPlot(max_points=600)
        self.live_scale = TrendScaleBar(self.live_trend, "live")
        rl.addWidget(self.live_scale)
        rl.addWidget(self.live_trend, 1)
        split.addWidget(right)
        split.setSizes([360, 900])
        lay.addWidget(split, 1)

        nav = QHBoxLayout()
        back = QPushButton("←  Back")
        back.clicked.connect(lambda: self.go(0))
        self.btn_to_test = QPushButton("Next: set up the test  →")
        self.btn_to_test.setObjectName("primary")
        self.btn_to_test.setEnabled(False)
        self.btn_to_test.clicked.connect(lambda: (self.unlock(2), self.go(2)))
        nav.addWidget(back)
        nav.addStretch(1)
        nav.addWidget(self.btn_to_test)
        lay.addLayout(nav)
        return w

    def _populate_loops(self, select: tuple | None = None):
        self.loop_tree.blockSignals(True)
        self.loop_tree.clear()
        self.custom_specs = profiles.custom_loops(self.io.key)
        for name, spec in sorted(self.custom_specs.items()):
            it = QTreeWidgetItem(self.loop_tree, [name, "Custom"])
            it.setData(0, Qt.UserRole, ("custom", name, None))
            it.setToolTip(0, f"PV {spec.pv_tag}\nSP {spec.sp_tag}\nOutput {spec.cv_tag}")
        for name, typ in self.io.list_loops():
            it = QTreeWidgetItem(self.loop_tree, [name, typ])
            it.setData(0, Qt.UserRole, ("loop", name, typ))
        if self.loop_tree.topLevelItemCount() == 0:
            QTreeWidgetItem(self.loop_tree, ["(no PIDE/PID found – set up a custom loop below)", ""])
        self.loop_tree.blockSignals(False)
        self._update_custom_buttons()
        if select:
            for i in range(self.loop_tree.topLevelItemCount()):
                it = self.loop_tree.topLevelItem(i)
                d = it.data(0, Qt.UserRole)
                if d and d[:2] == select:
                    self.loop_tree.setCurrentItem(it)  # opens it
                    break

    def _filter_loops(self, text: str):
        words = text.lower().split()
        for i in range(self.loop_tree.topLevelItemCount()):
            it = self.loop_tree.topLevelItem(i)
            it.setHidden(not all(w in it.text(0).lower() for w in words))

    def _selected_custom(self) -> CustomLoopSpec | None:
        items = self.loop_tree.selectedItems()
        d = items[0].data(0, Qt.UserRole) if items else None
        return self.custom_specs.get(d[1]) if d and d[0] == "custom" else None

    def _update_custom_buttons(self):
        ok = self._selected_custom() is not None
        self.btn_edit_custom.setEnabled(ok)
        self.btn_del_custom.setEnabled(ok)

    def _loop_selected(self):
        self._update_custom_buttons()
        items = self.loop_tree.selectedItems()
        d = items[0].data(0, Qt.UserRole) if items else None
        if not d:
            return
        kind, name, typ = d
        if kind == "custom":
            self._open_loop("custom", self.custom_specs[name], None)
        else:
            self._open_loop("loop", name, typ)

    def _busy(self) -> bool:
        if self.test_worker is not None and self.test_worker.isRunning():
            QMessageBox.information(self, "Test running", "Abort the running test first.")
            return True
        return False

    def _edit_custom(self, spec: CustomLoopSpec | None):
        if self.io is None or self._busy():
            return
        dlg = CustomLoopDialog(self.io, self.catalog, spec, set(self.custom_specs), self)
        if dlg.exec() != QDialog.Accepted:
            return
        new = dlg.result_spec
        profiles.save_custom_loop(self.io.key, new, spec.name if spec else None)
        self.loop = None  # force re-open with the new settings
        self._populate_loops(select=("custom", new.name))

    def _delete_custom(self):
        spec = self._selected_custom()
        if spec is None or self._busy():
            return
        if QMessageBox.question(self, "Delete custom loop",
                                f"Delete the saved setup for '{spec.name}'?\n\n"
                                "Only the setup saved in this program is deleted – nothing "
                                "in the PLC changes.") != QMessageBox.Yes:
            return
        profiles.delete_custom_loop(self.io.key, spec.name)
        if self.loop is not None and self.loop.instruction == "Custom" \
                and self.loop.tag == spec.name:
            self.poller.set_loop(None)
            self.loop = None
            self.btn_to_test.setEnabled(False)
            self.btn_gain_loc.setEnabled(False)
            self.loop_info.setText("Select a loop on the left.")
        self._populate_loops()

    def _browse_all(self):
        if self.catalog is None:
            return
        dlg = TagBrowserDialog(self.catalog, "all", "All controller tags", parent=self)
        if dlg.exec() != QDialog.Accepted or not dlg.selected():
            return
        tag = dlg.selected()
        typ = self.catalog.type_of(tag)
        if typ in ("PIDE", "PID"):
            self._open_loop("loop", tag, typ)
            return
        if QMessageBox.question(
                self, "Not a PID instruction",
                f"{tag} is a {typ}, not a PIDE or PID instruction.\n\n"
                "Set up a custom loop using this tag as its process value?") == QMessageBox.Yes:
            dlg2 = CustomLoopDialog(self.io, self.catalog, None, set(self.custom_specs), self)
            dlg2.pv.setText(tag)
            if dlg2.exec() == QDialog.Accepted:
                profiles.save_custom_loop(self.io.key, dlg2.result_spec)
                self.loop = None
                self._populate_loops(select=("custom", dlg2.result_spec.name))

    def _save_tag_list(self):
        if self.io is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save tag list", f"tag_list_{datetime.now():%Y%m%d_%H%M}.txt",
            "Text (*.txt)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.io.diagnostics())
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Save tag list", f"Could not save: {exc}")
            return
        self.statusBar().showMessage(f"Saved {path}", 6000)

    def _change_permit(self):
        if self.loop is None or self._busy():
            return
        lid = loop_id(self.loop)
        native = (None if self.loop.instruction == "Custom"
                  else f"{self.loop.tag}.{self.loop.native_cv_member}")
        dlg = ManualControlDialog(self.io, self.catalog, self.loop.tag,
                                  profiles.manual_control(self.io.key, lid), native, self)
        if dlg.exec() != QDialog.Accepted:
            return
        profiles.save_manual_control(self.io.key, lid, dlg.result_settings)
        if self.loop.instruction == "Custom":
            self._open_loop("custom", self.custom_specs[self.loop.tag], None)
        else:
            self._open_loop("loop", self.loop.tag, self.loop.instruction)

    def _change_gain_location(self):
        if self.loop is None or self._busy():
            return
        if self.loop.instruction == "Custom":
            self._edit_custom(self.custom_specs.get(self.loop.tag))
            return
        tag = self.loop.tag
        dlg = GainLocationDialog(self.io, self.catalog, tag, self.loop.gain_store.spec(), self)
        if dlg.exec() != QDialog.Accepted:
            return
        profiles.save_gain_override(self.io.key, tag, dlg.result_spec)
        self._open_loop("loop", tag, self.loop.instruction)

    def _open_loop(self, kind: str, ident, typ: str | None):
        if self._busy():
            return
        name = ident.name if kind == "custom" else ident
        self.poller.set_loop(None)
        self.btn_to_test.setEnabled(False)
        self.btn_gain_loc.setEnabled(False)
        self.btn_permit.setEnabled(False)
        self.loop_info.setTextFormat(Qt.PlainText)
        self.loop_info.setMinimumHeight(0)
        self.loop_info.setText(f"Reading {name}…")
        hint = (" Use 'Edit…' to correct the tags." if kind == "custom" else "")
        self._run_bg(open_loop, self._loop_opened,
                     lambda m: self.loop_info.setText(f"⚠ Could not open {name}: {m}{hint}"),
                     self.io, kind, ident, typ, self.io.key)

    def _set_gain_values(self, values: dict[str, float]):
        self.cur_values = dict(values)
        self.cur_gains = self.loop.gain_store.values_to_gains(values)

    def _loop_opened(self, res):
        loop, values = res
        self.loop = loop
        self.outcome = None
        self.reachable = min(self.reachable, 1)
        self._set_gain_values(values)
        self.original_gains = dict(values)
        self.live_trend.clear_data()
        self.live_trend.set_pv_units("")
        c = loop.config
        for bar in (self.live_scale, self.test_scale):
            bar.set_loop_range(c.pv_min, c.pv_max)
        self._show_loop_info()
        self.loop_label.setText(f"Loop: {loop.tag} ({loop.instruction})")
        self.btn_to_test.setEnabled(True)
        self.btn_gain_loc.setEnabled(True)
        self.btn_permit.setEnabled(True)
        self.btn_gain_loc.setText("Edit loop tags and gains…" if loop.instruction == "Custom"
                                  else "Change where gains are written…")
        self.poller.set_loop(loop)
        self.stepper.set_state(self.stack.currentIndex(), self.reachable)

    def _show_loop_info(self):
        lp, c, g = self.loop, self.loop.config, self.cur_gains
        store = lp.gain_store
        units = store.units()
        vals = "   ".join(f"{short(k)} = {fmt(v, 4)} {units.get(k, '')}".rstrip()
                          for k, v in self.cur_values.items())
        action = "Reverse (E = SP − PV)" if c.reverse_acting else "Direct (E = PV − SP)"
        if lp.instruction == "Custom":
            sp = lp.spec
            mode = f"{sp.manual_tag} = {sp.manual_value} means manual"
            head = (f"<b>{lp.tag}</b> &nbsp;·&nbsp; custom loop &nbsp;·&nbsp; {action}<br>"
                    f"PV {sp.pv_tag} ({c.pv_min:g} … {c.pv_max:g}) &nbsp;·&nbsp; "
                    f"SP {sp.sp_tag}<br>Output {sp.cv_tag} ({sp.cv_min:g} … {sp.cv_max:g} = "
                    f"0 … 100 %) &nbsp;·&nbsp; {mode}<br>")
        else:
            head = (f"<b>{lp.tag}</b> &nbsp;·&nbsp; {lp.instruction} instruction "
                    f"&nbsp;·&nbsp; {action}<br>"
                    f"PV range {c.pv_min:g} … {c.pv_max:g} &nbsp;·&nbsp; output limits "
                    f"{c.cv_min:g} … {c.cv_max:g} %<br>")
        permit = ""
        if lp.instruction != "Custom":
            permit += f"During tests the output is written to <b>{lp.manual_output_tag}</b><br>"
        if lp.permit_tag:
            permit += (f"Manual permission: sets <b>{lp.permit_tag} = {lp.permit_value}</b> "
                       "during tests, then puts it back<br>")
        self.loop_info.setText(
            head
            + permit
            + f"Gains are read from and written to: <b>{store.describe()}</b><br>"
            f"Current gains: {vals}<br>"
            f"<span style='color:#59636e'>Standard form: Kc = {fmt(g.Kc)}, "
            f"Ti = {fmt(g.Ti)} s, Td = {fmt(g.Td)} s</span>"
        )
        self.loop_info.setTextFormat(Qt.RichText)
        # the stretching trend below would otherwise squeeze this to one line
        lines = self.loop_info.text().count("<br>") + 2  # +1 spare for wrapping
        self.loop_info.setMinimumHeight(self.loop_info.fontMetrics().lineSpacing() * lines)

    def _on_poll(self, t: float, st):
        if self.loop is None:
            return
        self.tile_pv.set(f"{st.pv_eu:.2f}")
        self.tile_sp.set(f"{st.sp_eu:.2f}")
        self.tile_cv.set(f"{st.cv_pct:.1f} %")
        self.tile_mode.set(st.mode)
        self.live_trend.add(t, st.pv_eu, st.sp_eu, st.cv_pct)
        self._last_status = st

    # ============================================================ 3. TEST
    def _build_test(self) -> QWidget:
        w, lay = page_widget()
        lay.addWidget(label("Run an identification test", "h1"))
        split = QSplitter(Qt.Horizontal)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)

        mcard, ml = card()
        ml.addWidget(label("Test method", "h2"))
        self.rb_relay = QRadioButton("Relay test  (recommended)")
        self.rb_relay.setObjectName("choice")
        self.rb_relay.setChecked(True)
        ml.addWidget(self.rb_relay)
        ml.addWidget(label(
            "The output is switched up and down around its current value whenever the PV "
            "crosses the setpoint. The PV oscillates gently around the setpoint with a "
            "small, bounded amplitude. Fast and low-risk.", "muted"))
        self.rb_step = QRadioButton("Step (bump) test")
        self.rb_step.setObjectName("choice")
        ml.addWidget(self.rb_step)
        ml.addWidget(label(
            "The output is stepped once and held until the PV settles. Gives the most "
            "accurate process gain, but the PV drifts away from setpoint during the test.",
            "muted"))
        ll.addWidget(mcard)

        self.param_stack = QStackedWidget()
        # relay params
        rbox = QGroupBox("Relay settings")
        rf = QFormLayout(rbox)
        self.relay_amp = QDoubleSpinBox()
        self.relay_amp.setRange(0.5, 50)
        self.relay_amp.setValue(5.0)
        self.relay_amp.setSuffix(" %")
        self.relay_amp.setToolTip("How far the output moves up from its current value. "
                                  "Larger = clearer result but bigger PV swings.")
        self.relay_cycles = QSpinBox()
        self.relay_cycles.setRange(2, 20)
        self.relay_cycles.setValue(4)
        self.relay_hyst_auto = QCheckBox("Automatic (from measured noise)")
        self.relay_hyst_auto.setChecked(True)
        self.relay_hyst = QDoubleSpinBox()
        self.relay_hyst.setRange(0.0, 20)
        self.relay_hyst.setDecimals(2)
        self.relay_hyst.setValue(0.5)
        self.relay_hyst.setSuffix(" % of PV span")
        self.relay_hyst.setEnabled(False)
        self.relay_hyst_auto.toggled.connect(lambda c: self.relay_hyst.setEnabled(not c))
        self.relay_asym = QDoubleSpinBox()
        self.relay_asym.setRange(0.2, 1.0)
        self.relay_asym.setSingleStep(0.1)
        self.relay_asym.setValue(0.5)
        self.relay_asym.setToolTip("Down-swing as a fraction of the up-swing. Below 1 helps "
                                   "identify the process gain. 1 = symmetric relay.")
        rf.addRow("Output swing (up)", self.relay_amp)
        rf.addRow("Down-swing ratio", self.relay_asym)
        rf.addRow("Cycles to record", self.relay_cycles)
        rf.addRow("Hysteresis", self.relay_hyst_auto)
        rf.addRow("", self.relay_hyst)
        self.param_stack.addWidget(rbox)
        # step params
        sbox = QGroupBox("Step settings")
        sf = QFormLayout(sbox)
        self.step_size = QDoubleSpinBox()
        self.step_size.setRange(-50, 50)
        self.step_size.setValue(5.0)
        self.step_size.setSuffix(" %")
        self.step_size.setToolTip("Change in output. Negative values step down.")
        self.step_base = QSpinBox()
        self.step_base.setRange(5, 600)
        self.step_base.setValue(20)
        self.step_base.setSuffix(" s")
        self.step_max = QSpinBox()
        self.step_max.setRange(10, 7200)
        self.step_max.setValue(600)
        self.step_max.setSuffix(" s")
        self.step_auto_stop = QCheckBox("Stop automatically when PV has settled")
        self.step_auto_stop.setChecked(True)
        sf.addRow("Step size", self.step_size)
        sf.addRow("Hold before step", self.step_base)
        sf.addRow("Max wait after step", self.step_max)
        sf.addRow("", self.step_auto_stop)
        self.param_stack.addWidget(sbox)
        ll.addWidget(self.param_stack)
        self.rb_relay.toggled.connect(lambda c: self.param_stack.setCurrentIndex(0 if c else 1))
        self.rb_relay.toggled.connect(self._update_plan)

        # start conditions: when is the loop steady enough to start?
        stab = self.stab_box = QGroupBox("Start conditions – when is the loop steady enough?")
        stf = QFormLayout(stab)
        stf.addRow(label(
            "Before touching the loop the test watches it in its current mode. It starts "
            "when all of these hold over the watch time. <i>Automatic</i> = 3× the "
            "measured noise (with a small minimum).", "muted"))
        self.stab_window = QSpinBox()
        self.stab_window.setRange(3, 600)
        self.stab_window.setValue(10)
        self.stab_window.setSuffix(" s")
        self.stab_window.setToolTip("Longer = stricter check, but a longer wait before the test.")
        stf.addRow("Watch the loop for", self.stab_window)

        def limit_row(tip: str):
            auto = QCheckBox("Automatic")
            auto.setChecked(True)
            spin = QDoubleSpinBox()
            spin.setRange(0.0, 1e6)
            spin.setDecimals(3)
            spin.setEnabled(False)
            spin.setToolTip(tip)
            auto.toggled.connect(lambda c: spin.setEnabled(not c))
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(auto)
            h.addWidget(spin, 1)
            return row, auto, spin

        r1, self.stab_sp_auto, self.stab_sp = limit_row(
            "Average distance between PV and setpoint must be below this (loop in auto).")
        r2, self.stab_pv_auto, self.stab_pv = limit_row(
            "How much the PV may change between the first and second half of the watch time.")
        r3, self.stab_cv_auto, self.stab_cv = limit_row(
            "How much the output may change between the first and second half of the "
            "watch time.")
        self.stab_cv.setSuffix(" %")
        db_row = QWidget()
        dh = QHBoxLayout(db_row)
        dh.setContentsMargins(0, 0, 0, 0)
        self.stab_db_on = QCheckBox("Use")
        self.stab_db = QDoubleSpinBox()
        self.stab_db.setRange(0.0, 1e6)
        self.stab_db.setDecimals(3)
        self.stab_db.setValue(1.0)
        self.stab_db.setEnabled(False)
        self.stab_db.setToolTip(
            "Loop in auto: if every PV reading over the watch time is within ± this of "
            "setpoint, the loop counts as steady – wobble inside the band is ignored and "
            "the checks below are skipped. (In manual the checks below apply.)")
        dh.addWidget(self.stab_db_on)
        dh.addWidget(self.stab_db, 1)
        stf.addRow("PV deadband ±", db_row)
        stf.addRow("PV within ± of setpoint", r1)
        stf.addRow("PV drift less than", r2)
        stf.addRow("Output drift less than", r3)

        def deadband_toggled(on):
            self.stab_db.setEnabled(on)
            for wdg in (r1, r2, r3):
                wdg.setEnabled(not on)
        self._stab_rows = (r1, r2, r3)
        self.stab_db_on.toggled.connect(deadband_toggled)
        self.stab_units = label("", "muted")
        stf.addRow(self.stab_units)
        self.stab_wait = QDoubleSpinBox()
        self.stab_wait.setRange(0.0, 240.0)
        self.stab_wait.setDecimals(1)
        self.stab_wait.setValue(3.0)
        self.stab_wait.setSuffix(" min")
        self.stab_wait.setToolTip("0 = don't wait: check once, then act as chosen below.")
        self.stab_action = QComboBox()
        self.stab_action.addItem("Start anyway (with a warning)", True)
        self.stab_action.addItem("Cancel the test", False)
        stf.addRow("Wait up to", self.stab_wait)
        stf.addRow("If not steady by then", self.stab_action)
        ll.addWidget(stab)

        safe = QGroupBox("Safety limits – test aborts if crossed")
        gf = QFormLayout(safe)
        self.pv_lo = QDoubleSpinBox()
        self.pv_hi = QDoubleSpinBox()
        for s in (self.pv_lo, self.pv_hi):
            s.setRange(-1e9, 1e9)
            s.setDecimals(2)
        self.max_dur = QSpinBox()
        self.max_dur.setRange(1, 600)
        self.max_dur.setValue(30)
        self.max_dur.setSuffix(" min")
        gf.addRow("PV low limit", self.pv_lo)
        gf.addRow("PV high limit", self.pv_hi)
        gf.addRow("Max test duration", self.max_dur)
        ll.addWidget(safe)
        for s in (self.relay_amp, self.relay_asym, self.step_size, self.pv_lo, self.pv_hi,
                  self.stab_wait):
            s.valueChanged.connect(self._update_plan)
        self.stab_window.valueChanged.connect(self._update_plan)
        self.stab_db.valueChanged.connect(self._update_plan)
        self.stab_db_on.toggled.connect(self._update_plan)
        self.stab_action.currentIndexChanged.connect(self._update_plan)

        self.plan_label = label("", "muted")
        pc, pl = card()
        pl.addWidget(label("What will happen", "h2"))
        pl.addWidget(self.plan_label)
        ll.addWidget(pc)
        ll.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidget(left)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        split.addWidget(scroll)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.test_status = label("Ready.", "muted")
        rl.addWidget(self.test_status)
        self.test_trend = TrendPlot()
        self.test_scale = TrendScaleBar(self.test_trend, "test")
        rl.addWidget(self.test_scale)
        rl.addWidget(self.test_trend, 1)
        btns = QHBoxLayout()
        self.btn_start = QPushButton("▶  Start test")
        self.btn_start.setObjectName("primary")
        self.btn_start.clicked.connect(self._start_test)
        self.btn_abort = QPushButton("■  Abort && restore loop")
        self.btn_abort.setObjectName("danger")
        self.btn_abort.setEnabled(False)
        self.btn_abort.clicked.connect(self._abort_test)
        self.btn_save_data = QPushButton("Save data (CSV)…")
        self.btn_save_data.setEnabled(False)
        self.btn_save_data.clicked.connect(self._save_csv)
        btns.addWidget(self.btn_start)
        btns.addWidget(self.btn_abort)
        btns.addStretch(1)
        btns.addWidget(self.btn_save_data)
        rl.addLayout(btns)
        split.addWidget(right)
        split.setSizes([470, 810])
        lay.addWidget(split, 1)

        nav = QHBoxLayout()
        self.btn_test_back = QPushButton("←  Back")
        self.btn_test_back.clicked.connect(lambda: self.go(1))
        self.btn_to_results = QPushButton("Next: review tuning  →")
        self.btn_to_results.setObjectName("primary")
        self.btn_to_results.setEnabled(False)
        self.btn_to_results.clicked.connect(lambda: self.go(3))
        nav.addWidget(self.btn_test_back)
        nav.addStretch(1)
        nav.addWidget(self.btn_to_results)
        lay.addLayout(nav)
        return w

    def _prepare_test_page(self):
        if self.loop is None:
            return
        busy = self.test_worker is not None and self.test_worker.isRunning()
        if busy:
            return
        try:
            lim = suggest_limits(self.loop, 15.0)
        except Exception as exc:  # noqa: BLE001
            self.test_status.setText(f"Could not read loop: {exc}")
            return
        c = self.loop.config
        for s in (self.pv_lo, self.pv_hi):
            s.blockSignals(True)
            s.setRange(c.pv_min - c.pv_span, c.pv_max + c.pv_span)
        self.pv_lo.setValue(lim.pv_low_eu)
        self.pv_hi.setValue(lim.pv_high_eu)
        for s in (self.pv_lo, self.pv_hi):
            s.blockSignals(False)
        # start-condition limits are entered in PV engineering units
        self.stab_units.setText(f"PV values are in engineering units (PV range "
                                f"{c.pv_min:g} … {c.pv_max:g}).")
        lid = (self.io.key, loop_id(self.loop))
        if getattr(self, "_stab_loaded_for", None) != lid:
            self._load_start_conditions()
            self._stab_loaded_for = lid
        if self.outcome is None:
            self.test_trend.clear_data()
        self._update_plan()

    def _start_conditions_settings(self) -> dict:
        def user(auto, spin):
            return None if auto.isChecked() else spin.value()
        return {
            "window_s": self.stab_window.value(),
            "deadband": self.stab_db.value() if self.stab_db_on.isChecked() else None,
            "sp_band": user(self.stab_sp_auto, self.stab_sp),
            "pv_drift": user(self.stab_pv_auto, self.stab_pv),
            "cv_drift": user(self.stab_cv_auto, self.stab_cv),
            "max_wait_min": self.stab_wait.value(),
            "start_anyway": bool(self.stab_action.currentData()),
        }

    def _load_start_conditions(self):
        """Put this loop's saved start conditions on the page (defaults if none)."""
        c = self.loop.config
        sc = profiles.start_conditions(self.io.key, loop_id(self.loop))
        self.stab_window.setValue(int(sc.get("window_s", 10)))
        db = sc.get("deadband")
        self.stab_db_on.setChecked(db is not None)
        self.stab_db.setValue(db if db is not None else round(0.5 / 100 * c.pv_span, 3))
        for key, auto, spin, default in (
            ("sp_band", self.stab_sp_auto, self.stab_sp, round(0.005 * c.pv_span, 3)),
            ("pv_drift", self.stab_pv_auto, self.stab_pv, round(0.005 * c.pv_span, 3)),
            ("cv_drift", self.stab_cv_auto, self.stab_cv, 1.0),
        ):
            val = sc.get(key)
            auto.setChecked(val is None)
            spin.setValue(default if val is None else val)
        self.stab_wait.setValue(float(sc.get("max_wait_min", 3.0)))
        self.stab_action.setCurrentIndex(0 if sc.get("start_anyway", True) else 1)

    def _stability_criteria(self) -> StabilityCriteria:
        span = self.loop.config.pv_span

        def pct(auto, spin):
            return None if auto.isChecked() else spin.value() / span * 100.0

        return StabilityCriteria(
            pv_deadband_pct=(self.stab_db.value() / span * 100.0
                             if self.stab_db_on.isChecked() else None),
            window_s=float(self.stab_window.value()),
            sp_band_pct=pct(self.stab_sp_auto, self.stab_sp),
            pv_drift_pct=pct(self.stab_pv_auto, self.stab_pv),
            cv_drift_pct=None if self.stab_cv_auto.isChecked() else self.stab_cv.value(),
            max_wait_s=self.stab_wait.value() * 60.0,
            start_anyway=bool(self.stab_action.currentData()),
        )

    def _update_plan(self):
        if self.loop is None:
            return
        st = getattr(self, "_last_status", None)
        cv = st.cv_pct if st else None
        c = self.loop.config
        cvs = f"{cv:.1f} %" if cv is not None else "its current value"
        mode = "its original mode"
        lp = self.loop
        wait = self.stab_wait.value()
        act = "start anyway" if self.stab_action.currentData() else "cancel"
        how = (f"the PV stays within ±{self.stab_db.value():g} of setpoint"
               if self.stab_db_on.isChecked() else "it's steady (see Start conditions)")
        steps = [
            f"Watch the loop for {self.stab_window.value()} s until {how}; wait up to "
            f"{wait:g} min, then {act}."
        ]
        if lp.permit_tag:
            steps.append(f"Set the permission bit <b>{lp.permit_tag} = {lp.permit_value}</b>.")
        out = f" (writing the output to <b>{lp.manual_output_tag}</b>)"
        if self.rb_relay.isChecked():
            up = self.relay_amp.value()
            dn = up * self.relay_asym.value()
            levels = (f"{min(cv + up, c.cv_max):.1f} % and {max(cv - dn, c.cv_min):.1f} %"
                      if cv is not None else f"+{up:.1f} % and −{dn:.1f} %")
            steps += [
                f"Switch <b>{lp.tag}</b> to manual at {cvs}{out}.",
                f"Switch the output between {levels} each time the PV crosses the setpoint, "
                f"for {self.relay_cycles.value()} full cycles.",
            ]
        else:
            stp = self.step_size.value()
            to = f"{cv + stp:.1f} %" if cv is not None else f"{stp:+.1f} %"
            steps += [
                f"Switch <b>{lp.tag}</b> to manual at {cvs}{out} and hold for "
                f"{self.step_base.value()} s.",
                f"Step the output to {to} and wait for the PV to settle "
                f"(max {self.step_max.value()} s).",
                f"Return the output to {cvs}.",
            ]
        steps.append(f"Return the loop to {mode}"
                     + (" and put the permission bit back." if lp.permit_tag else "."))
        text = "".join(f"{i}. {t}<br>" for i, t in enumerate(steps, 1))
        text += (
            f"<br>The test stops immediately and the loop is restored if the PV goes outside "
            f"<b>{self.pv_lo.value():g} … {self.pv_hi.value():g}</b>, if someone else changes "
            f"the loop mode, if communication fails, or when you press Abort."
        )
        self.plan_label.setTextFormat(Qt.RichText)
        self.plan_label.setText(text)

    def _start_test(self):
        if self.loop is None:
            return
        if self.pv_lo.value() >= self.pv_hi.value():
            QMessageBox.warning(self, "Safety limits", "PV low limit must be below the high limit.")
            return
        ret = QMessageBox.question(
            self, "Start test on live loop?",
            f"This will put {self.loop.tag} in MANUAL and move its output.\n\n"
            + (f"It will first set {self.loop.permit_tag} = {self.loop.permit_value} to allow "
               "manual, and put it back when the test ends.\n\n"
               if self.loop.permit_tag else "")
            + "Confirm that operations has agreed, the process is steady and safe to "
            "disturb, and someone can intervene if needed.",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if ret != QMessageBox.Yes:
            return
        limits = SafetyLimits(self.pv_lo.value(), self.pv_hi.value(), self.max_dur.value() * 60.0)
        if self.rb_relay.isChecked():
            kind = "relay"
            params = RelayParams(
                amplitude_pct=self.relay_amp.value(),
                asymmetry=self.relay_asym.value(),
                cycles=self.relay_cycles.value(),
                hysteresis_pct=None if self.relay_hyst_auto.isChecked() else self.relay_hyst.value(),
                stability=self._stability_criteria(),
            )
        else:
            kind = "step"
            params = StepParams(
                step_pct=self.step_size.value(),
                baseline_s=float(self.step_base.value()),
                max_after_step_s=float(self.step_max.value()),
                stop_when_settled=self.step_auto_stop.isChecked(),
                stability=self._stability_criteria(),
            )
        self.outcome = None
        self.reachable = min(self.reachable, 2)
        self.stepper.set_state(2, self.reachable)
        self.test_trend.clear_data()
        self.poller.pause(True)
        self.test_worker = TestWorker(kind, self.loop, params, limits)
        lp = self.loop
        self.test_worker.sample.connect(
            lambda t, pv, sp, cv: self.test_trend.add(t, lp.to_eu(pv), lp.to_eu(sp), cv))
        self.test_worker.message.connect(self.test_status.setText)
        self.test_worker.finished_ok.connect(self._test_done)
        self.test_worker.aborted.connect(self._test_aborted)
        self.test_worker.finished.connect(self._test_thread_finished)
        profiles.save_start_conditions(self.io.key, loop_id(lp), self._start_conditions_settings())
        self._set_test_running(True)
        self.test_status.setText("Starting…")
        self.test_worker.start()

    def _set_test_running(self, running: bool):
        self.btn_start.setEnabled(not running)
        self.btn_abort.setEnabled(running)
        self.btn_test_back.setEnabled(not running)
        self.btn_save_data.setEnabled(not running and len(self.test_trend.t) > 0)
        for wdg in (self.rb_relay, self.rb_step, self.param_stack, self.pv_lo, self.pv_hi,
                    self.max_dur, self.stab_box):
            wdg.setEnabled(not running)

    def _abort_test(self):
        if self.test_worker:
            self.test_status.setText("Aborting – restoring loop…")
            self.test_worker.abort()

    def _test_done(self, outcome: TestOutcome):
        self.outcome = outcome
        self._last_data = outcome.data
        msg = "Test complete. "
        if outcome.model:
            msg += outcome.model.describe()
        self._set_msg(self.test_status, msg, "ok")
        self.btn_to_results.setEnabled(True)
        self.unlock(3)

    def _test_aborted(self, msg: str):
        self._set_msg(self.test_status, f"Test stopped: {msg}  The loop has been restored.", "error")

    def _test_thread_finished(self):
        self._set_test_running(False)
        self.poller.pause(False)
        if self.test_worker and self.test_worker.loop is self.loop:
            try:
                self.loop.config = self.loop.read_config()
            except Exception:  # noqa: BLE001
                pass

    def _save_csv(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save test data", f"{self.loop.tag.replace(':', '_')}_test.csv", "CSV (*.csv)")
        if not path:
            return
        from ..experiments import TestData

        d = TestData()
        tr = self.test_trend
        for t, pv, sp, cv in zip(tr.t, tr.pv, tr.sp, tr.cv):
            d.add(t, self.loop.to_pct(pv), self.loop.to_pct(sp), cv)
        d.to_csv(path, self.loop)
        self.statusBar().showMessage(f"Saved {path}", 5000)

    # ===================================================== 4. TUNE & APPLY
    def _build_results(self) -> QWidget:
        w, lay = page_widget()
        lay.addWidget(label("Review tuning and apply", "h1"))
        split = QSplitter(Qt.Horizontal)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        mc, mcl = card()
        mcl.addWidget(label("Process model", "h2"))
        self.model_label = label("", None)
        self.model_label.setTextFormat(Qt.RichText)
        mcl.addWidget(self.model_label)
        self.warn_label = label("", "warn")
        self.warn_label.hide()
        mcl.addWidget(self.warn_label)
        drow = QHBoxLayout()
        drow.addWidget(QLabel("Dead time used for tuning"))
        self.theta_spin = QDoubleSpinBox()
        self.theta_spin.setRange(0.0, 1e5)
        self.theta_spin.setDecimals(2)
        self.theta_spin.setSuffix(" s")
        self.theta_spin.setToolTip(
            "Measured by the test. If you know the real transport delay (e.g. pipe volume / "
            "flow), or it gets longer at low flow, enter it here – all tunings and the "
            "preview are recalculated.")
        self.theta_spin.valueChanged.connect(self._theta_changed)
        drow.addWidget(self.theta_spin)
        self.btn_theta_reset = QPushButton("Use measured")
        self.btn_theta_reset.clicked.connect(self._theta_reset)
        drow.addWidget(self.btn_theta_reset)
        drow.addStretch(1)
        mcl.addLayout(drow)
        rrow = QHBoxLayout()
        rrow.addWidget(QLabel("Also preview with dead time"))
        self.theta_extra = QSpinBox()
        self.theta_extra.setRange(0, 300)
        self.theta_extra.setValue(50)
        self.theta_extra.setPrefix("+")
        self.theta_extra.setSuffix(" %")
        self.theta_extra.setToolTip("Shows how the selected tuning behaves if the dead time "
                                    "is longer than expected. 0 = don't show.")
        self.theta_extra.valueChanged.connect(self._final_changed)
        rrow.addWidget(self.theta_extra)
        rrow.addStretch(1)
        mcl.addLayout(rrow)
        self.dt_advice = label("", "muted")
        self.dt_advice.hide()
        mcl.addWidget(self.dt_advice)
        ll.addWidget(mc)

        sc, scl = card()
        hl = QHBoxLayout()
        hl.addWidget(label("Response speed", "h2", wrap=False))
        hl.addStretch(1)
        self.lambda_label = label("", "muted", wrap=False)
        hl.addWidget(self.lambda_label)
        scl.addLayout(hl)
        srow = QHBoxLayout()
        srow.addWidget(QLabel("Conservative"))
        self.speed_slider = QSlider(Qt.Horizontal)
        self.speed_slider.setRange(0, 100)
        self.speed_slider.setValue(50)
        self.speed_slider.valueChanged.connect(self._recompute)
        srow.addWidget(self.speed_slider, 1)
        srow.addWidget(QLabel("Aggressive"))
        scl.addLayout(srow)
        scl.addWidget(label("Middle is a robust default. Move left for noisy or interacting "
                            "loops, right for tight control.", "muted"))
        ll.addWidget(sc)

        ll.addWidget(label("Proposed tunings – click a row to preview", "h2"))
        self.rules_table = QTableWidget(0, 5)
        self.rules_table.setHorizontalHeaderLabels(["Method", "Kc", "Ti (s)", "Td (s)", "Values to write"])
        self.rules_table.verticalHeader().setVisible(False)
        self.rules_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.rules_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.rules_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        hh = self.rules_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.Stretch)
        self.rules_table.itemSelectionChanged.connect(self._rule_selected)
        ll.addWidget(self.rules_table, 1)
        self.rule_desc = label("", "muted")
        ll.addWidget(self.rule_desc)

        fg = QGroupBox("Gains to write (you can fine-tune them)")
        g = QGridLayout(fg)
        self.kc_spin = QDoubleSpinBox()
        self.kc_spin.setRange(0, 1e4)
        self.kc_spin.setDecimals(4)
        self.ti_spin = QDoubleSpinBox()
        self.ti_spin.setRange(0, 1e6)
        self.ti_spin.setDecimals(2)
        self.ti_spin.setSuffix(" s")
        self.ti_spin.setSpecialValueText("off")
        self.td_spin = QDoubleSpinBox()
        self.td_spin.setRange(0, 1e5)
        self.td_spin.setDecimals(2)
        self.td_spin.setSuffix(" s")
        g.addWidget(QLabel("Kc"), 0, 0)
        g.addWidget(self.kc_spin, 0, 1)
        g.addWidget(QLabel("Ti"), 0, 2)
        g.addWidget(self.ti_spin, 0, 3)
        g.addWidget(QLabel("Td"), 0, 4)
        g.addWidget(self.td_spin, 0, 5)
        self.native_label = label("", "muted")
        g.addWidget(self.native_label, 1, 0, 1, 6)
        for s in (self.kc_spin, self.ti_spin, self.td_spin):
            s.valueChanged.connect(self._final_changed)
        ll.addWidget(fg)

        btns = QHBoxLayout()
        self.btn_write = QPushButton("✔  Write gains to controller…")
        self.btn_write.setObjectName("primary")
        self.btn_write.clicked.connect(self._write_gains)
        self.btn_revert = QPushButton("↺  Restore original gains")
        self.btn_revert.clicked.connect(self._revert_gains)
        self.btn_report = QPushButton("Save report…")
        self.btn_report.clicked.connect(self._save_report)
        btns.addWidget(self.btn_write)
        btns.addWidget(self.btn_revert)
        btns.addStretch(1)
        btns.addWidget(self.btn_report)
        ll.addLayout(btns)
        self.apply_msg = label("", None)
        ll.addWidget(self.apply_msg)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(label("Predicted response: setpoint step, then a load disturbance", "h2"))
        self.metrics_label = label("", "muted")
        self.metrics_label.setTextFormat(Qt.RichText)
        rl.addWidget(self.metrics_label)
        self.preview_plot = ComparePlot("PV change", "Output")
        rl.addWidget(self.preview_plot, 3)
        rl.addWidget(label("Model fit: measured PV vs. model", "h2"))
        self.fit_plot = ComparePlot("PV", None)
        rl.addWidget(self.fit_plot, 2)
        split.addWidget(right)
        split.setSizes([620, 680])
        lay.addWidget(split, 1)

        nav = QHBoxLayout()
        back = QPushButton("←  Back to test")
        back.clicked.connect(lambda: self.go(2))
        other = QPushButton("Tune another loop")
        other.clicked.connect(lambda: self.go(1))
        nav.addWidget(back)
        nav.addStretch(1)
        nav.addWidget(other)
        lay.addLayout(nav)
        return w

    @property
    def model(self) -> FOPDT | None:
        """The model used for tuning: measured, with the dead time the user set."""
        m = self.outcome.model if self.outcome else None
        if m is None:
            return None
        theta = self.theta_spin.value()
        if abs(theta - m.theta) < 1e-9:
            return m
        return FOPDT(K=m.K, tau=m.tau, theta=theta, fit_quality=m.fit_quality,
                     source=f"{m.source}, dead time set to {theta:g} s")

    def _theta_changed(self, _v=None):
        m = self.outcome.model if self.outcome else None
        if m is None:
            return
        self.btn_theta_reset.setEnabled(abs(self.theta_spin.value() - m.theta) > 1e-9)
        self._show_dt_advice()
        self._recompute()

    def _theta_reset(self):
        m = self.outcome.model if self.outcome else None
        if m is not None:
            self.theta_spin.setValue(round(m.theta, 2))

    def _show_dt_advice(self):
        m = self.model
        adv = dead_time_advice(m) if m else None
        self.dt_advice.setVisible(bool(adv))
        self.dt_advice.setText(f"💡 {adv}" if adv else "")

    def _refresh_results(self):
        if self.outcome is None or self.loop is None:
            return
        m, rel = self.outcome.model, self.outcome.relay
        lines = []
        if m:
            ratio = m.controllability
            if ratio < 0.3:
                diff = "lag-dominant – easy to control tightly"
            elif ratio < 1.0:
                diff = "moderate dead time"
            else:
                diff = "dead-time dominant – expect slower control"
            q = f" &nbsp;·&nbsp; fit R² {m.fit_quality:.3f}" if m.fit_quality is not None else ""
            lines.append(
                f"Gain <b>K = {m.K:.3g}</b> %/% &nbsp;·&nbsp; lag <b>τ = {m.tau:.3g} s</b> "
                f"&nbsp;·&nbsp; dead time <b>θ = {m.theta:.3g} s</b>{q}")
            lines.append(f"θ/τ = {ratio:.2f} → {diff}. Source: {m.source}.")
            if (m.K > 0) != self.loop.config.reverse_acting:
                self.outcome.warnings.append(
                    "The measured process direction does not match the controller's "
                    "action setting. Check ControlAction / CA before writing gains!")
        if rel:
            lines.append(f"<span style='color:#59636e'>Relay: Ku ≈ {rel.Ku:.3g}, "
                         f"oscillation period {rel.Pu:.3g} s, amplitude ±{rel.amplitude:.2g} %</span>")
        if m is None:
            lines.insert(0,
                "<b style='color:#9a6700'>No reliable process model could be fitted to this "
                "test.</b> The ultimate-gain rules below still work, but there is no "
                "response preview.<br>Usually this means the loop wasn't steady at setpoint "
                "when the test started, or the PV is noisy compared with the swing. Let the "
                "loop settle and test again, increase the output swing, or try a step test.")
        self.model_label.setText("<br>".join(lines))
        for wdg in (self.theta_spin, self.btn_theta_reset, self.theta_extra):
            wdg.setEnabled(m is not None)
        if m is not None:
            self.theta_spin.blockSignals(True)
            self.theta_spin.setValue(round(m.theta, 2))
            self.theta_spin.blockSignals(False)
            self.btn_theta_reset.setEnabled(False)
        self._show_dt_advice()
        warns = list(dict.fromkeys(self.outcome.warnings))
        self.warn_label.setVisible(bool(warns))
        self.warn_label.setText("⚠  " + "\n⚠  ".join(warns))
        self._plot_fit()
        self._recompute()

    def _plot_fit(self):
        self.fit_plot.reset()
        t, pv, _, cv = self.outcome.data.arrays()
        if len(t) == 0:
            return
        lp = self.loop
        self.fit_plot.plot_top(t, [lp.to_eu(v) for v in pv], "Measured", PV_COLOR)
        m = self.outcome.model  # as measured (not the dead time the user may have set)
        if m is None:
            return
        if self.outcome.kind == "step":
            pre = t < self.outcome.step_time
            pv0, cv0 = pv[pre].mean(), cv[pre].mean()
            tt, uu = t, cv
        else:
            base = t < self.outcome.baseline_end
            if base.sum() < 2:
                return
            pv0, cv0 = pv[base].mean(), cv[base].mean()
            sel = ~base
            tt, uu = t[sel], cv[sel]
        y = pv0 + simulate_fopdt(tt, uu, m.K, m.tau, m.theta, cv0)
        self.fit_plot.plot_top(tt, [lp.to_eu(v) for v in y], "Model", SP_COLOR, dash=True)

    def _recompute(self):
        if self.outcome is None:
            return
        m = self.model
        speed = self.speed_slider.value() / 100.0
        lam = lambda_from_speed(m, speed) if m else None
        self.lambda_label.setText(f"closed-loop time constant λ = {lam:.3g} s" if lam else "")
        self.proposals = all_rules(m, self.outcome.relay, lam)
        prev = self.rules_table.currentRow()
        self.rules_table.blockSignals(True)
        self.rules_table.setRowCount(len(self.proposals) + 1)
        rows = [("Current (in controller)", self.cur_gains, False)]
        rows += [(p.method, p.gains, p.recommended) for p in self.proposals]
        for r, (name, g, rec) in enumerate(rows):
            native = self.loop.gain_store.to_values(g)
            cells = [
                ("★ " if rec else "") + name, fmt(g.Kc), fmt(g.Ti), fmt(g.Td),
                "  ".join(f"{short(k)} {fmt(v, 4)}" for k, v in native.items()),
            ]
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                it.setToolTip(text)
                if rec:
                    f = QFont()
                    f.setBold(True)
                    it.setFont(f)
                if r == 0:
                    it.setForeground(QColor("#59636e"))
                self.rules_table.setItem(r, c, it)
        self.rules_table.blockSignals(False)
        if prev < 0:
            prev = 1 + next((i for i, p in enumerate(self.proposals) if p.recommended), 0)
        self.rules_table.selectRow(min(prev, self.rules_table.rowCount() - 1))
        self._rule_selected()

    def _rule_selected(self):
        r = self.rules_table.currentRow()
        if r < 0:
            return
        if r == 0:
            g = self.cur_gains
            self.rule_desc.setText("The gains currently in the controller.")
        else:
            p = self.proposals[r - 1]
            g = p.gains
            self.rule_desc.setText(p.description)
        for s, v in ((self.kc_spin, g.Kc), (self.ti_spin, 0.0 if math.isinf(g.Ti) else g.Ti),
                     (self.td_spin, g.Td)):
            s.blockSignals(True)
            s.setValue(v)
            s.blockSignals(False)
        self._final_changed()

    def final_gains(self) -> PIDGains:
        ti = self.ti_spin.value()
        return PIDGains(self.kc_spin.value(), math.inf if ti <= 0 else ti, self.td_spin.value())

    def _final_changed(self):
        if self.loop is None:
            return
        g = self.final_gains()
        native = self.loop.gain_store.to_values(g)
        units = self.loop.gain_store.units()
        self.native_label.setText(
            "Will write: " + ",  ".join(f"{k} = {fmt(v, 5)} {units[k]}".rstrip()
                                        for k, v in native.items()))
        self._preview(g)

    def _preview(self, g: PIDGains):
        self.preview_plot.reset()
        m = self.model
        if m is None:
            self.metrics_label.setText(
                "No process model, so the response can't be predicted. See the note on the "
                "left for what to try.")
            return
        st = getattr(self, "_last_status", None)
        cv0 = st.cv_pct if st else 50.0
        dur = 12 * (m.tau + m.theta)
        cur = simulate_closed_loop(m, self.cur_gains, cv0=cv0, duration=dur)
        new = simulate_closed_loop(m, g, cv0=cv0, duration=dur)
        self.preview_plot.plot_top(new.t, new.sp, "Setpoint", SP_COLOR, dash=True)
        self.preview_plot.plot_top(cur.t, cur.pv, "Current gains", ALT_COLOR)
        self.preview_plot.plot_top(new.t, new.pv, "Selected gains", PV_COLOR, width=3)
        extra = self.theta_extra.value()
        if extra > 0:  # same gains, longer dead time than expected
            m_long = FOPDT(K=m.K, tau=m.tau, theta=m.theta * (1 + extra / 100.0))
            longer = simulate_closed_loop(m_long, g, cv0=cv0, duration=dur)
            self.preview_plot.plot_top(longer.t, longer.pv, f"Selected, dead time +{extra} %",
                                       "#bc4c00", dash=True)
        self.preview_plot.plot_bottom(cur.t, cur.cv, "Current", ALT_COLOR)
        self.preview_plot.plot_bottom(new.t, new.cv, "Selected", CV_COLOR, width=3)

        def desc(s):
            st_ = "never" if math.isinf(s.settling_time) else f"{s.settling_time:.0f} s"
            return f"overshoot {s.overshoot_pct:.0f} %, settles in {st_}, IAE {s.iae:.0f}"

        unstable = lambda s: np.max(np.abs(s.pv)) > 50 or math.isinf(s.settling_time)  # noqa: E731
        warn = (" <b style='color:#cf222e'>– looks unstable!</b>" if unstable(new) else "")

        def robust(gains, colour):
            mg = stability_margins(m, gains)
            if math.isinf(mg.delay_margin_s):
                return "very robust (no stability limit found)"
            if mg.delay_margin_s <= 0:
                return "<b style='color:#cf222e'>unstable on this model</b>"
            th_max = mg.max_dead_time(m)
            grow = (f" (+{mg.delay_margin_s / m.theta * 100:.0f} %)" if m.theta > 1e-6 else "")
            txt = (f"tolerates dead time up to <b>{th_max:.3g} s</b>{grow} · gain margin "
                   f"{mg.gain_margin:.1f} · phase margin {mg.phase_margin_deg:.0f}°")
            if mg.delay_margin_s < 0.5 * m.theta or mg.gain_margin < 2.0:
                txt += " <b style='color:#9a6700'>– not much safety margin</b>"
            return f"<span style='color:{colour}'>{txt}</span>"

        self.metrics_label.setText(
            f"<b style='color:{PV_COLOR}'>Selected:</b> {desc(new)}{warn}<br>"
            f"&nbsp;&nbsp;&nbsp;Robustness: {robust(g, '#1f2328')}<br>"
            f"<span style='color:{ALT_COLOR}'><b>Current:</b> {desc(cur)}<br>"
            f"&nbsp;&nbsp;&nbsp;Robustness: {robust(self.cur_gains, ALT_COLOR)}</span>")

    def _write_gains(self):
        if self.loop is None:
            return
        g = self.final_gains()
        # read what's in the controller right now (not what it was at open)
        self._run_bg(self.loop.gain_store.read_values, lambda old: self._confirm_write(g, old),
                     lambda m: self._set_msg(self.apply_msg, f"Could not read gains: {m}",
                                             "error"))

    def _confirm_write(self, g: PIDGains, old: dict[str, float]):
        self._set_gain_values(old)
        new = self.loop.gain_store.to_values(g)
        dlg = QDialog(self)
        dlg.setWindowTitle("Confirm gain change")
        v = QVBoxLayout(dlg)
        v.addWidget(label(f"Write new gains for <b>{self.loop.tag}</b>?", "h2"))
        v.addWidget(label(f"Destination: {self.loop.gain_store.describe()}", "muted"))
        tbl = QTableWidget(len(new), 3)
        tbl.setHorizontalHeaderLabels(["Tag", "Current", "New"])
        tbl.verticalHeader().setVisible(False)
        for r, k in enumerate(new):
            for c, text in enumerate([k, fmt(old.get(k, float("nan")), 5), fmt(new[k], 5)]):
                tbl.setItem(r, c, QTableWidgetItem(text))
        tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        tbl.setMaximumHeight(140)
        v.addWidget(tbl)
        v.addWidget(label(
            "If the loop is in Auto the new gains take effect immediately. Watch the loop "
            "after the change; use 'Restore original gains' to go back. Remember to upload "
            "the project in Studio 5000 afterwards so the new gains are saved offline.",
            "muted"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Write gains")
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        if dlg.exec() != QDialog.Accepted:
            return
        self._run_bg(write_and_read, lambda vals: self._gains_written(vals, dict(old)),
                     lambda m: self._set_msg(self.apply_msg, f"Write failed: {m}", "error"),
                     self.loop, g)

    def _gains_written(self, values, before=None):
        if before is not None:
            self._record_history("tuned", before, dict(values))
        self._set_gain_values(values)
        self._set_msg(self.apply_msg,
                      f"✔ Gains written and verified at {datetime.now():%H:%M:%S}. "
                      "Monitor the loop on the 'Select loop' page.", "ok")
        self._show_loop_info()
        self._recompute()

    def _revert_gains(self):
        if self.loop is None or self.original_gains is None:
            return
        txt = ", ".join(f"{k} = {fmt(v, 5)}" for k, v in self.original_gains.items())
        if QMessageBox.question(self, "Restore original gains",
                                f"Write back the gains read when the loop was opened?\n\n{txt}"
                                ) != QMessageBox.Yes:
            return
        before = dict(self.cur_values) if getattr(self, "cur_values", None) else None
        self._run_bg(write_and_read,
                     lambda vals: (before is not None
                                   and self._record_history("restored", before, dict(vals)),
                                   self._set_gain_values(vals),
                                   self._set_msg(self.apply_msg, "Original gains restored.", "ok"),
                                   self._show_loop_info(), self._recompute()),
                     lambda m: self._set_msg(self.apply_msg, f"Restore failed: {m}", "error"),
                     self.loop, None, dict(self.original_gains))

    def _save_report(self):
        if self.outcome is None:
            return
        base = f"{self.loop.tag.replace(':', '_')}_{datetime.now():%Y%m%d_%H%M}"
        path, _ = QFileDialog.getSaveFileName(self, "Save tuning report", base + ".json",
                                              "JSON (*.json)")
        if not path:
            return
        m = self.model
        rep = {
            "tag": self.loop.tag,
            "instruction": self.loop.instruction,
            "gains_location": self.loop.gain_store.describe(),
            "gains_location_spec": self.loop.gain_store.spec(),
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "test": self.outcome.kind,
            "model": None if m is None else {"K": m.K, "tau_s": m.tau, "theta_s": m.theta,
                                             "fit_r2": m.fit_quality, "source": m.source},
            "measured_dead_time_s": None if self.outcome.model is None
            else self.outcome.model.theta,
            "relay": None if self.outcome.relay is None else {
                "Ku": self.outcome.relay.Ku, "period_s": self.outcome.relay.Pu},
            "original_gains": self.original_gains,
            "selected_gain_values": self.loop.gain_store.to_values(self.final_gains()),
            "proposals": [{"method": p.method, "Kc": p.gains.Kc,
                           "Ti_s": None if math.isinf(p.gains.Ti) else p.gains.Ti,
                           "Td_s": p.gains.Td} for p in self.proposals],
            "warnings": self.outcome.warnings,
        }
        with open(path, "w") as f:
            json.dump(rep, f, indent=2)
        csv_path = path.rsplit(".", 1)[0] + "_data.csv"
        self.outcome.data.to_csv(csv_path, self.loop)
        self.statusBar().showMessage(f"Saved {path} and {csv_path}", 6000)

    # -------------------------------------------------------------- updates
    def _check_updates(self, quiet: bool = True):
        """quiet: automatic check at start-up - only speak up if there's an update."""
        if not quiet:
            self.btn_update.setText("Checking for updates…")

        def done(info):
            self._update = info
            if info is None:
                self.btn_update.setText(f"v{__version__} · Check for updates")
                if not quiet:
                    QMessageBox.information(self, "Updates",
                                            f"You have the latest version ({__version__}).")
                return
            self.btn_update.setText(f"⬆ Update available: v{info.version}")
            self.btn_update.setStyleSheet("color:#1a7f37; font-weight:600;")
            busy = self.test_worker is not None and self.test_worker.isRunning()
            if not quiet or not busy:
                self._offer_update()  # at start-up too: ask, don't just change the button

        def failed(msg):
            self.btn_update.setText(f"v{__version__} · Check for updates")
            if not quiet:
                QMessageBox.warning(
                    self, "Updates",
                    f"Couldn't check for updates (no internet, or github.com blocked?).\n\n"
                    f"{msg}\n\nYou can also download the latest version from:\n"
                    f"{updates.RELEASES_PAGE}")

        self._run_bg(updates.check, done, failed)

    def _offer_update(self):
        info = self._update
        if info is None:
            self._check_updates(quiet=False)
            return
        notes = info.notes[:1500] or "(no release notes)"
        box = QMessageBox(self)
        box.setWindowTitle("Update available")
        box.setIcon(QMessageBox.Information)
        box.setText(f"<b>Version {info.version} is available</b> (you have {__version__}).")
        box.setInformativeText(notes)
        can_install = updates.is_installed_build() and info.installer_url
        if can_install:
            install = box.addButton("Update now", QMessageBox.AcceptRole)
        else:
            install = box.addButton("Open download page", QMessageBox.AcceptRole)
        box.addButton("Later", QMessageBox.RejectRole)
        if can_install:
            box.setInformativeText(
                "It downloads and installs by itself, then the app reopens (about a "
                "minute). Your saved loop setups are kept.\n\n" + notes)
        box.exec()
        if box.clickedButton() is not install:
            return
        if not can_install:
            QDesktopServices.openUrl(QUrl(info.page_url))
            return
        if self.test_worker is not None and self.test_worker.isRunning():
            QMessageBox.information(self, "Test running",
                                    "Finish or abort the running test before updating.")
            return
        self.btn_update.setEnabled(False)
        self.btn_update.setText(f"Downloading v{info.version}…")
        self._run_bg(updates.download, self._install_update, self._update_failed, info)

    def _update_failed(self, msg):
        self.btn_update.setEnabled(True)
        self.btn_update.setText(f"⬆ Update available: v{self._update.version}")
        QMessageBox.warning(self, "Update", f"The download failed:\n{msg}\n\n"
                            f"You can download it manually from:\n{updates.RELEASES_PAGE}")

    def _install_update(self, path: str):
        try:
            updates.run_installer(path)
        except Exception as exc:  # noqa: BLE001
            self._update_failed(str(exc))
            return
        # The installer waits for this app to exit, then replaces it and
        # starts the new version.
        self.close()

    # ------------------------------------------------------------- shutdown
    def closeEvent(self, event):
        if self.test_worker is not None and self.test_worker.isRunning():
            if QMessageBox.question(self, "Test running",
                                    "A test is running. Abort it, restore the loop and exit?"
                                    ) != QMessageBox.Yes:
                event.ignore()
                return
            self.test_worker.abort()
            self.test_worker.wait(15000)
        self.poller.stop()
        if self.io is not None:
            self.io.close()
        event.accept()


def main():
    import sys

    import os

    from PySide6.QtGui import QIcon

    if sys.platform == "win32":
        # Own taskbar entry/icon instead of grouping under python.exe
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LogixPIDAutotuner")
    if "--selftest" in sys.argv:
        sys.exit(_selftest())
    app = QApplication(sys.argv)
    use_light_theme(app)
    app.setWindowIcon(QIcon(os.path.join(os.path.dirname(__file__), "icon.png")))
    win = MainWindow()
    win.show()
    QTimer.singleShot(0, win.raise_)
    QTimer.singleShot(4000, win._check_updates)  # quiet check once at start-up
    sys.exit(app.exec())


def _selftest() -> int:
    """Used by the installer build: start the GUI off-screen, connect to the
    simulator and open each loop. Exit code 0 = everything loaded."""
    import os
    import time

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication([])
    win = MainWindow()
    sim = SimulatedController(speed=20.0)
    try:
        win._connected(sim)
        for name, typ in sim.list_loops():
            loop, values = open_loop(sim, "loop", name, typ, sim.key)
            assert values and loop.read_status() is not None
        app.processEvents()
        time.sleep(0.2)
        return 0
    except Exception:  # noqa: BLE001
        import traceback

        with open(os.path.join(os.path.expanduser("~"), "autotuner_selftest.log"), "w") as f:
            traceback.print_exc(file=f)
        return 1
    finally:
        win.poller.stop()
        sim.close()
