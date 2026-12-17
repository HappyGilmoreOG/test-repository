"""Main window: a four-step wizard (Connect → Select loop → Test → Tune & apply)."""

from __future__ import annotations

import json
import math
from datetime import datetime

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont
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

from ..experiments import RelayParams, SafetyLimits, StepParams, TestOutcome, suggest_limits
from ..logix import LogixConnection, LoopAdapter, make_loop
from ..simulator import SimulatedController
from ..tuning import (
    FOPDT,
    PIDGains,
    TuningProposal,
    all_rules,
    lambda_from_speed,
    simulate_closed_loop,
    simulate_fopdt,
    to_logix,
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
    ValueTile,
    card,
    label,
)
from .workers import CallWorker, StatusPoller, TestWorker

STEPS = ["Connect", "Select loop", "Run test", "Tune && apply"]


def fmt(v: float, digits: int = 3) -> str:
    if v is None:
        return "—"
    if math.isinf(v):
        return "∞ (off)"
    return f"{v:.{digits}g}" if abs(v) < 1e4 else f"{v:.0f}"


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
        self.setWindowTitle("Logix PID Autotuner")
        self.resize(1320, 860)
        self.setStyleSheet(STYLE)

        self.io = None
        self.loop: LoopAdapter | None = None
        self.original_gains: dict[str, float] | None = None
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
            "Three simulated loops – a slow temperature loop that oscillates, a sluggish "
            "flow loop, and a direct-acting pressure loop on a ladder PID.", "muted"))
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

        lay.addStretch(1)
        return w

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
        self._populate_loops()
        self.unlock(1)
        self.go(1)

    def _connect_failed(self, msg):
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
        self.loop_tree.setHeaderLabels(["Tag", "Instruction"])
        self.loop_tree.setRootIsDecorated(False)
        self.loop_tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.loop_tree.itemSelectionChanged.connect(self._loop_selected)
        ll.addWidget(self.loop_tree, 1)
        manual = QHBoxLayout()
        self.manual_tag = QLineEdit()
        self.manual_tag.setPlaceholderText("Or type a tag, e.g. Program:Boiler.FIC101")
        b = QPushButton("Use tag")
        b.clicked.connect(self._use_manual_tag)
        manual.addWidget(self.manual_tag, 1)
        manual.addWidget(b)
        ll.addLayout(manual)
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
        rl.addWidget(info_card)
        self.live_trend = TrendPlot(max_points=600)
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

    def _populate_loops(self):
        self.loop_tree.clear()
        for name, typ in self.io.list_loops():
            QTreeWidgetItem(self.loop_tree, [name, typ])
        if self.loop_tree.topLevelItemCount() == 0:
            QTreeWidgetItem(self.loop_tree, ["(no PIDE/PID tags found – type one below)", ""])

    def _filter_loops(self, text: str):
        text = text.lower()
        for i in range(self.loop_tree.topLevelItemCount()):
            it = self.loop_tree.topLevelItem(i)
            it.setHidden(text not in it.text(0).lower())

    def _loop_selected(self):
        items = self.loop_tree.selectedItems()
        if not items or not items[0].text(1):
            return
        self._open_loop(items[0].text(0), items[0].text(1))

    def _use_manual_tag(self):
        tag = self.manual_tag.text().strip()
        if tag:
            self._open_loop(tag, None)

    def _open_loop(self, tag: str, typ: str | None):
        self.poller.set_loop(None)
        self.btn_to_test.setEnabled(False)
        self.loop_info.setText(f"Reading {tag}…")
        self._run_bg(make_loop, self._loop_opened,
                     lambda m: self.loop_info.setText(f"⚠ Could not open {tag}: {m}"),
                     self.io, tag, typ)

    def _loop_opened(self, loop: LoopAdapter):
        self.loop = loop
        self.outcome = None
        self.reachable = min(self.reachable, 1)
        self.original_gains = dict(loop.config.native_gains)
        self.live_trend.clear_data()
        self.live_trend.set_pv_units("")
        self._show_loop_info()
        self.loop_label.setText(f"Loop: {loop.tag} ({loop.instruction})")
        self.btn_to_test.setEnabled(True)
        self.poller.set_loop(loop)
        self.stepper.set_state(self.stack.currentIndex(), self.reachable)

    def _show_loop_info(self):
        c = self.loop.config
        g = c.gains
        native = "   ".join(f"{k} = {fmt(v, 4)}" for k, v in c.native_gains.items())
        action = "Reverse (E = SP − PV)" if c.reverse_acting else "Direct (E = PV − SP)"
        self.loop_info.setText(
            f"<b>{self.loop.tag}</b> &nbsp;·&nbsp; {c.instruction} instruction &nbsp;·&nbsp; "
            f"{c.form_name} gains &nbsp;·&nbsp; {action}<br>"
            f"PV range {c.pv_min:g} … {c.pv_max:g} &nbsp;·&nbsp; output limits "
            f"{c.cv_min:g} … {c.cv_max:g} %<br>"
            f"Current gains: {native}<br>"
            f"<span style='color:#59636e'>Standard form: Kc = {fmt(g.Kc)}, "
            f"Ti = {fmt(g.Ti)} s, Td = {fmt(g.Td)} s</span>"
        )
        self.loop_info.setTextFormat(Qt.RichText)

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
        for s in (self.relay_amp, self.relay_asym, self.step_size, self.pv_lo, self.pv_hi):
            s.valueChanged.connect(self._update_plan)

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
        if self.outcome is None:
            self.test_trend.clear_data()
        self._update_plan()

    def _update_plan(self):
        if self.loop is None:
            return
        st = getattr(self, "_last_status", None)
        cv = st.cv_pct if st else None
        c = self.loop.config
        cvs = f"{cv:.1f} %" if cv is not None else "its current value"
        mode = "its original mode"
        if self.rb_relay.isChecked():
            up = self.relay_amp.value()
            dn = up * self.relay_asym.value()
            levels = (f"{min(cv + up, c.cv_max):.1f} % and {max(cv - dn, c.cv_min):.1f} %"
                      if cv is not None else f"+{up:.1f} % and −{dn:.1f} %")
            text = (
                f"1. Watch the loop in its current mode for 10 s to measure noise.<br>"
                f"2. Switch <b>{self.loop.tag}</b> to manual at {cvs}.<br>"
                f"3. Switch the output between {levels} each time the PV crosses the "
                f"setpoint, for {self.relay_cycles.value()} full cycles.<br>"
            )
        else:
            stp = self.step_size.value()
            to = f"{cv + stp:.1f} %" if cv is not None else f"{stp:+.1f} %"
            text = (
                f"1. Switch <b>{self.loop.tag}</b> to manual at {cvs} and hold for "
                f"{self.step_base.value()} s.<br>"
                f"2. Step the output to {to} and wait for the PV to settle "
                f"(max {self.step_max.value()} s).<br>"
                f"3. Return the output to {cvs}.<br>"
            )
        text += (
            f"4. Return the loop to {mode}.<br><br>"
            f"The test stops immediately and the loop is restored if the PV goes outside "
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
            "Confirm that operations has agreed, the process is steady and safe to "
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
            )
        else:
            kind = "step"
            params = StepParams(
                step_pct=self.step_size.value(),
                baseline_s=float(self.step_base.value()),
                max_after_step_s=float(self.step_max.value()),
                stop_when_settled=self.step_auto_stop.isChecked(),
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
        self._set_test_running(True)
        self.test_status.setText("Starting…")
        self.test_worker.start()

    def _set_test_running(self, running: bool):
        self.btn_start.setEnabled(not running)
        self.btn_abort.setEnabled(running)
        self.btn_test_back.setEnabled(not running)
        self.btn_save_data.setEnabled(not running and len(self.test_trend.t) > 0)
        for wdg in (self.rb_relay, self.rb_step, self.param_stack, self.pv_lo, self.pv_hi,
                    self.max_dur):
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
        self.rules_table.setHorizontalHeaderLabels(["Method", "Kc", "Ti (s)", "Td (s)", "Logix values"])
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
        return self.outcome.model if self.outcome else None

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
        m = self.model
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
        rows = [("Current (in controller)", self.loop.config.gains, False)]
        rows += [(p.method, p.gains, p.recommended) for p in self.proposals]
        for r, (name, g, rec) in enumerate(rows):
            native = to_logix(g, self.loop.instruction, self.loop.config.dependent)
            cells = [
                ("★ " if rec else "") + name, fmt(g.Kc), fmt(g.Ti), fmt(g.Td),
                "  ".join(f"{k} {fmt(v, 4)}" for k, v in native.items()),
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
            g = self.loop.config.gains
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
        native = to_logix(g, self.loop.instruction, self.loop.config.dependent)
        units = self._native_units()
        self.native_label.setText(
            "Will write: " + ",  ".join(f"{self.loop.tag}.{k} = {fmt(v, 5)} {units[k]}"
                                        for k, v in native.items()))
        self._preview(g)

    def _native_units(self) -> dict[str, str]:
        c = self.loop.config
        if c.instruction == "PIDE":
            return ({"PGain": "", "IGain": "min", "DGain": "min"} if c.dependent
                    else {"PGain": "", "IGain": "1/min", "DGain": "min"})
        return ({"KP": "", "KI": "min/repeat", "KD": "min"} if c.dependent
                else {"KP": "", "KI": "1/s", "KD": "s"})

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
        cur = simulate_closed_loop(m, self.loop.config.gains, cv0=cv0, duration=dur)
        new = simulate_closed_loop(m, g, cv0=cv0, duration=dur)
        self.preview_plot.plot_top(new.t, new.sp, "Setpoint", SP_COLOR, dash=True)
        self.preview_plot.plot_top(cur.t, cur.pv, "Current gains", ALT_COLOR)
        self.preview_plot.plot_top(new.t, new.pv, "Selected gains", PV_COLOR, width=3)
        self.preview_plot.plot_bottom(cur.t, cur.cv, "Current", ALT_COLOR)
        self.preview_plot.plot_bottom(new.t, new.cv, "Selected", CV_COLOR, width=3)

        def desc(s):
            st_ = "never" if math.isinf(s.settling_time) else f"{s.settling_time:.0f} s"
            return f"overshoot {s.overshoot_pct:.0f} %, settles in {st_}, IAE {s.iae:.0f}"

        unstable = lambda s: np.max(np.abs(s.pv)) > 50 or math.isinf(s.settling_time)  # noqa: E731
        warn = (" <b style='color:#cf222e'>– looks unstable!</b>" if unstable(new) else "")
        self.metrics_label.setText(
            f"<b style='color:{PV_COLOR}'>Selected:</b> {desc(new)}{warn}<br>"
            f"<span style='color:{ALT_COLOR}'><b>Current:</b> {desc(cur)}</span>")

    def _write_gains(self):
        if self.loop is None:
            return
        g = self.final_gains()
        new = to_logix(g, self.loop.instruction, self.loop.config.dependent)
        old = self.loop.read_config().native_gains
        dlg = QDialog(self)
        dlg.setWindowTitle("Confirm gain change")
        v = QVBoxLayout(dlg)
        v.addWidget(label(f"Write new gains to <b>{self.loop.tag}</b>?", "h2"))
        tbl = QTableWidget(len(new), 3)
        tbl.setHorizontalHeaderLabels(["Member", "Current", "New"])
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
        self._run_bg(self.loop.write_gains, self._gains_written,
                     lambda m: self._set_msg(self.apply_msg, f"Write failed: {m}", "error"), g)

    def _gains_written(self, native):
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
        self._run_bg(self.loop.write_native_gains,
                     lambda _: (self._set_msg(self.apply_msg, "Original gains restored.", "ok"),
                                self._show_loop_info(), self._recompute()),
                     lambda m: self._set_msg(self.apply_msg, f"Restore failed: {m}", "error"),
                     dict(self.original_gains))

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
            "gain_form": self.loop.config.form_name,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "test": self.outcome.kind,
            "model": None if m is None else {"K": m.K, "tau_s": m.tau, "theta_s": m.theta,
                                             "fit_r2": m.fit_quality, "source": m.source},
            "relay": None if self.outcome.relay is None else {
                "Ku": self.outcome.relay.Ku, "period_s": self.outcome.relay.Pu},
            "original_gains": self.original_gains,
            "selected_gains_logix": to_logix(self.final_gains(), self.loop.instruction,
                                             self.loop.config.dependent),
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
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(os.path.join(os.path.dirname(__file__), "icon.png")))
    win = MainWindow()
    win.show()
    QTimer.singleShot(0, win.raise_)
    sys.exit(app.exec())
