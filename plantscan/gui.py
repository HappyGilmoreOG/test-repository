"""The window."""

from __future__ import annotations

import csv
import ctypes
import ipaddress
import sys
import threading
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from PySide6.QtCore import QSettings, QSortFilterProxyModel, QStandardPaths, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon, QStandardItem, QStandardItemModel
from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
    QLineEdit, QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton, QSplitter, QTableView,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import __version__, connect, storage, updates
from .engine import Options, scan
from .model import PLC, SERVER, UNKNOWN, WINDOWS, Device
from .net import parse_targets

COLUMNS = [("IP address", "ip"), ("Type", "kind"), ("Name", "name"), ("Model", "model"),
           ("Project", "project"), ("Manufacturer", "vendor"), ("Firmware", "firmware"),
           ("Serial", "serial"), ("MAC address", "mac")]
WIDTHS = [115, 155, 160, 250, 170, 190, 95, 95, 130]
KIND_COLORS = {PLC: "#1b7f3b", "Remote I/O rack": "#1b7f3b", "I/O": "#1b7f3b", "IO-Link master": "#1b7f3b", "HMI": "#7a3fb0",
               SERVER: "#1a5fb4", WINDOWS: "#1a5fb4", UNKNOWN: "#888888"}
SPEEDS = {"Gentle": 6, "Normal": 32, "Fast": 96}
SORT_ROLE = Qt.ItemDataRole.UserRole + 1


@dataclass
class LocalNetwork:
    adapter: str
    address: str  # this computer's own
    range: str
    partial: bool  # the network is bigger than what we offer to scan


def nearby(address: str, prefix: int) -> tuple[str, bool] | None:
    """The range to scan around an address, at most 1022 addresses of it."""
    ip = ipaddress.IPv4Address(address)
    if ip.is_link_local or ip.is_loopback or not 0 < prefix <= 30:
        return None  # no real network, or a one-to-one link such as some VPNs
    return str(ipaddress.IPv4Network(f"{address}/{max(prefix, 22)}", strict=False)), prefix < 22


def local_networks() -> list[LocalNetwork]:
    """The networks this computer is connected to right now."""
    networks = []
    for nic in QNetworkInterface.allInterfaces():
        if not nic.flags() & QNetworkInterface.InterfaceFlag.IsRunning:
            continue
        for entry in nic.addressEntries():
            if entry.ip().protocol() != QAbstractSocket.NetworkLayerProtocol.IPv4Protocol:
                continue
            address = entry.ip().toString()
            if (found := nearby(address, entry.prefixLength())) and found[0] not in [n.range for n in networks]:
                networks.append(LocalNetwork(nic.humanReadableName(), address, *found))
    return networks


def csv_safe(value: str) -> str:
    """Names come from devices; stop Excel from running one as a formula."""
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value


class ScanThread(QThread):
    device = Signal(object)
    progress = Signal(str, int, int)
    failed = Signal(str)

    def __init__(self, targets: list[str], options: Options, parent=None):
        super().__init__(parent)
        self.targets, self.options, self.stop = targets, options, threading.Event()

    def run(self):
        try:
            scan(self.targets, self.options, self.stop, self.device.emit, self.progress.emit)
        except Exception as err:  # noqa: BLE001 - show it rather than vanish
            self.failed.emit(f"{type(err).__name__}: {err}")


class Filter(QSortFilterProxyModel):
    def __init__(self):
        super().__init__()
        self.text = ""
        self.kind = ""
        self.setSortRole(SORT_ROLE)

    def update(self, text: str, kind: str):
        self.text, self.kind = text.lower(), kind
        self.invalidate()

    def filterAcceptsRow(self, row, parent):
        dev = self.sourceModel().item(row, 0).data(Qt.ItemDataRole.UserRole)
        if self.kind and dev.kind != self.kind:
            return False
        everything = " ".join([*(getattr(dev, f) for _, f in COLUMNS), *(v for _, v in dev.details)])
        return self.text in everything.lower()


class MainWindow(QMainWindow):
    update_checked = Signal(object, str, bool)  # Update or None, error, asked by the user
    update_progress = Signal(int, int)
    update_ready = Signal(str, str)  # installer path, error

    def __init__(self, scans: Path | None = None, last_scan: Path | None = None):
        super().__init__()
        places = QStandardPaths.StandardLocation
        self.scans = scans or Path(
            QStandardPaths.writableLocation(places.DocumentsLocation)) / "Plant Network Scanner"
        self.last_scan = last_scan or Path(
            QStandardPaths.writableLocation(places.GenericDataLocation)) / "PlantNetworkScanner" / "last scan.json"
        self.taken = ""
        self.scanned_range = ""
        self.setWindowTitle(f"Plant Network Scanner {__version__}")
        self.resize(1400, 760)
        self.settings = QSettings("PlantNetworkScanner", "PlantNetworkScanner")
        self.thread: ScanThread | None = None
        self.rows: dict[str, QStandardItem] = {}

        self.range = QComboBox(editable=True)
        self.range.addItems([n.range for n in local_networks()])
        if saved := self.settings.value("range", ""):
            self.range.setEditText(saved)
        self.range.lineEdit().setPlaceholderText("192.168.1.0/24, 10.0.0.10-50")
        self.range.setToolTip("Networks, ranges or single addresses, separated by commas")
        self.range.lineEdit().returnPressed.connect(self.start)
        self.speed = QComboBox()
        self.speed.addItems(SPEEDS)
        self.speed.setCurrentText(self.settings.value("speed", "Normal"))
        self.speed.setToolTip("How many devices to talk to at once. Use Gentle on busy control networks.")
        self.community = QLineEdit(self.settings.value("community", "public"))
        self.community.setMaximumWidth(110)
        self.community.setToolTip("SNMP read community for switches, printers and UPSes. Blank turns SNMP off.")
        self.button = QPushButton("Scan")
        self.button.setMinimumWidth(100)
        self.button.clicked.connect(self.toggle)
        self.mine = QPushButton("My network")
        self.mine.setToolTip("Find the network this computer is on and scan it")
        self.mine_menu = QMenu(self.mine)
        self.mine_menu.aboutToShow.connect(self.fill_network_menu)
        self.mine.setMenu(self.mine_menu)
        self.export = QPushButton("Export…")
        self.export.clicked.connect(self.export_csv)
        self.connector = QPushButton("Connect", enabled=False)
        self.connector.setToolTip("Select a device in the list, then choose how to connect to it")
        self.connect_menu = QMenu(self.connector)
        self.connect_menu.aboutToShow.connect(self.fill_connect_menu)
        self.connector.setMenu(self.connect_menu)
        self.saved = QPushButton("Saved scans")
        self.saved_menu = QMenu(self.saved)
        self.saved_menu.aboutToShow.connect(self.fill_saved_menu)
        self.saved.setMenu(self.saved_menu)
        top = QHBoxLayout()
        top.addWidget(self.mine)
        top.addWidget(QLabel("Scan range"))
        top.addWidget(self.range, 1)
        for label, widget in (("Speed", self.speed), ("SNMP", self.community)):
            top.addWidget(QLabel(label))
            top.addWidget(widget)
        top.addWidget(self.button)
        top.addWidget(self.saved)
        top.addWidget(self.export)

        self.search = QLineEdit(placeholderText="Filter by anything: name, model, project, serial…",
                                clearButtonEnabled=True)
        self.search.textChanged.connect(self.refilter)
        self.kinds = QComboBox()
        self.kinds.addItem("All types", "")
        self.kinds.setMinimumWidth(180)
        self.kinds.currentIndexChanged.connect(self.refilter)
        second = QHBoxLayout()
        second.addWidget(self.search, 1)
        second.addWidget(self.kinds)
        second.addWidget(self.connector)

        self.model = QStandardItemModel(0, len(COLUMNS))
        self.model.setHorizontalHeaderLabels([title for title, _ in COLUMNS])
        self.filter = Filter()
        self.filter.setSourceModel(self.model)
        self.table = QTableView(sortingEnabled=True, alternatingRowColors=True, showGrid=False, wordWrap=False)
        self.table.setModel(self.filter)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.menu)
        self.table.selectionModel().selectionChanged.connect(self.show_details)
        for column, width in enumerate(WIDTHS):
            self.table.setColumnWidth(column, width)

        self.details = QTreeWidget(rootIsDecorated=False, alternatingRowColors=True, wordWrap=True)
        self.details.setHeaderLabels(["Detail", "Value"])
        self.details.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.table)
        split.addWidget(self.details)
        split.setSizes([470, 200])

        self.banner = QLabel(textFormat=Qt.TextFormat.PlainText)
        self.banner.setStyleSheet("background: #fff3cd; color: #5c4400; padding: 6px; border-radius: 4px;")
        self.banner.hide()

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.addLayout(top)
        layout.addLayout(second)
        layout.addWidget(self.banner)
        layout.addWidget(split, 1)
        self.setCentralWidget(body)
        self.bar = QProgressBar(maximumWidth=260)
        self.bar.hide()
        self.statusBar().addPermanentWidget(self.bar)
        self.available: updates.Update | None = None
        self.updater = QPushButton("Check for updates")
        self.updater.clicked.connect(self.update_clicked)
        self.statusBar().addPermanentWidget(self.updater)
        self.update_checked.connect(self.on_update_checked)
        self.update_progress.connect(self.on_update_progress)
        self.update_ready.connect(self.on_update_ready)
        self.statusBar().showMessage("Ready. Only scan networks you are responsible for.")
        if self.last_scan.exists():
            try:
                self.show_scan(storage.load(self.last_scan), "Your last scan")
            except (OSError, ValueError):
                pass  # a convenience only; never stop the app from opening

    # ---------------------------------------------------------- scanning
    def toggle(self):
        if self.thread:
            self.thread.stop.set()
            self.button.setEnabled(False)
            self.statusBar().showMessage("Stopping…")
        else:
            self.start()

    def start(self):
        if self.thread:
            return
        try:
            targets = parse_targets(self.range.currentText())
        except ValueError as err:
            QMessageBox.warning(self, "Scan range", str(err))
            return
        for key, value in (("range", self.range.currentText()), ("speed", self.speed.currentText()),
                           ("community", self.community.text())):
            self.settings.setValue(key, value)
        self.clear()
        self.taken, self.scanned_range = storage.now(), self.range.currentText()
        self.saved.setEnabled(False)
        self.mine.setEnabled(False)
        wanted = set(targets)
        own = tuple(n.address for n in local_networks()
                    if wanted & {str(ip) for ip in ipaddress.IPv4Network(n.range)})
        options = Options(workers=SPEEDS[self.speed.currentText()], snmp_community=self.community.text().strip(),
                          own_addresses=own)
        self.scanned_own, self.scanned_count = bool(own), len(targets)
        self.thread = ScanThread(targets, options, self)
        self.thread.device.connect(self.put)
        self.thread.progress.connect(self.on_progress)
        self.thread.failed.connect(lambda text: QMessageBox.critical(self, "Scan failed", text))
        self.thread.finished.connect(self.finished)
        self.button.setText("Stop")
        self.bar.show()
        self.thread.start()

    def fill_network_menu(self):
        """Looked up each time: the cable or Wi-Fi may have changed since."""
        menu = self.mine_menu
        menu.clear()
        networks = local_networks()
        for n in networks:
            text = f"Scan {n.adapter}: {n.range}  (this PC is {n.address})" + ("  nearby part only" if n.partial else "")
            menu.addAction(text.replace("&", "&&"), lambda n=n: self.scan_range(n.range))
        if len(networks) > 1:
            menu.addSeparator()
            menu.addAction("Scan all of them", lambda: self.scan_range(", ".join(n.range for n in networks)))
        if not networks:
            menu.addAction("Not connected to a network").setEnabled(False)

    def scan_range(self, text: str):
        self.range.setEditText(text)
        self.start()

    def clear(self):
        self.model.removeRows(0, self.model.rowCount())
        self.rows.clear()
        self.details.clear()
        self.banner.hide()
        while self.kinds.count() > 1:
            self.kinds.removeItem(1)

    def on_progress(self, label: str, done: int, total: int):
        self.bar.setMaximum(total)
        self.bar.setValue(done)
        if self.button.isEnabled():
            self.statusBar().showMessage(f"{label}: {done} of {total}   |   {len(self.rows)} devices found")

    def finished(self):
        stopped = self.thread.stop.is_set()
        self.thread = None
        self.button.setText("Scan")
        self.button.setEnabled(True)
        self.bar.hide()
        self.saved.setEnabled(True)
        self.mine.setEnabled(True)
        if self.rows and not stopped:
            try:
                storage.save(self.last_scan, self.current_scan())
            except OSError:
                pass
        known = sum(item.data(Qt.ItemDataRole.UserRole).kind != UNKNOWN for item in self.rows.values())
        self.statusBar().showMessage(
            f"{'Stopped' if stopped else 'Done'}: {len(self.rows)} devices found, {known} identified")
        if not stopped and self.scanned_own and self.scanned_count >= 100 and len(self.rows) <= 2:
            self.banner.setText("Almost nothing answered. If this is Wi-Fi, it may be set to keep devices from seeing "
                                "each other (common on guest networks). Try the main Wi-Fi or a network cable.")
            self.banner.show()

    def put(self, dev: Device):
        first = self.rows.get(dev.ip)
        if first is None:
            items = [QStandardItem() for _ in COLUMNS]
            self.rows[dev.ip] = first = items[0]
            first.setData(dev, Qt.ItemDataRole.UserRole)
            self.model.appendRow(items)
        first.setData(dev, Qt.ItemDataRole.UserRole)
        for column, (_, attribute) in enumerate(COLUMNS):
            item, value = self.model.item(first.row(), column), getattr(dev, attribute)
            item.setText(value)
            item.setToolTip(value)
            item.setData(int(ipaddress.IPv4Address(value)) if attribute == "ip" else value.lower(), SORT_ROLE)
            if attribute == "kind":
                item.setForeground(QColor(KIND_COLORS.get(value, "#b35c00")))
        if self.kinds.findData(dev.kind) < 0:
            self.kinds.addItem(dev.kind, dev.kind)
        if (current := self.selected()) and current.ip == dev.ip:
            self.show_details()

    # ----------------------------------------------------------- updates
    def in_background(self, work):
        def run():
            try:
                work()
            except RuntimeError:
                pass  # the window was closed meanwhile
        threading.Thread(target=run, daemon=True).start()

    def check_updates(self, asked: bool):
        def work():
            found, error = None, ""
            try:
                found = updates.check()
            except Exception as err:  # noqa: BLE001 - offline, blocked, or an odd reply
                error = str(err) or type(err).__name__
            self.update_checked.emit(found, error, asked)

        self.updater.setEnabled(False)
        self.in_background(work)

    def on_update_checked(self, found, error: str, asked: bool):
        self.updater.setEnabled(True)
        if found:
            self.available = found
            self.updater.setText(f"Update to {found.version}")
            self.updater.setStyleSheet("background: #1b7f3b; color: white; font-weight: bold; padding: 3px 10px;")
            if asked:
                self.update_clicked()
        elif asked and error:
            QMessageBox.information(self, "Updates", "Could not reach GitHub to check. You may be offline, or on a "
                                                     f"network that blocks it.\n\n{error}")
        elif asked:
            QMessageBox.information(self, "Updates", f"You have the newest version, {__version__}.")

    def update_clicked(self):
        if not self.available:
            self.check_updates(asked=True)
        elif not updates.can_install():
            QDesktopServices.openUrl(QUrl(updates.RELEASES_PAGE))
        elif self.thread:
            QMessageBox.information(self, "Updates", "Stop the scan or let it finish, then update.")
        elif QMessageBox.question(
                self, "Updates", f"Version {self.available.version} is available. You have {__version__}.\n\n"
                "Update now? The app closes and reopens by itself. Saved scans are kept."
        ) == QMessageBox.StandardButton.Yes:
            self.download_update(self.available)

    def download_update(self, update: updates.Update):
        def work():
            path, error = "", ""
            try:
                path = updates.download(update, self.update_progress.emit)
            except (OSError, ValueError) as err:
                error = str(err) or type(err).__name__
            self.update_ready.emit(path, error)

        self.updater.setEnabled(False)
        self.mine.setEnabled(False)
        self.button.setEnabled(False)  # no scan while the program is being replaced
        self.in_background(work)

    def on_update_progress(self, done: int, total: int):
        self.updater.setText(f"Downloading {done * 100 // total}%" if total else "Downloading…")

    def on_update_ready(self, path: str, error: str):
        if not error:
            try:
                updates.install(path)
                self.close()
                return
            except OSError as err:
                error = str(err)
        self.updater.setText(f"Update to {self.available.version}")
        self.updater.setEnabled(True)
        self.mine.setEnabled(True)
        self.button.setEnabled(True)
        QMessageBox.warning(self, "Updates", f"The update did not work. Nothing was changed.\n\n{error}")

    # ------------------------------------------------------- saved scans
    def current_scan(self) -> storage.SavedScan:
        """Every device, whatever the filter is showing."""
        devices = [item.data(Qt.ItemDataRole.UserRole) for item in self.rows.values()]
        return storage.SavedScan(self.scanned_range, self.taken, devices)

    def fill_saved_menu(self):
        menu = self.saved_menu
        menu.clear()
        menu.addAction("Save this scan…", self.save_scan).setEnabled(bool(self.rows))
        menu.addSeparator()
        paths = storage.saved(self.scans)
        for path in paths:
            name = path.name.removesuffix(storage.SUFFIX)
            menu.addAction(name.replace("&", "&&"), lambda path=path: self.open_scan(path))
        if not paths:
            menu.addAction("No saved scans yet").setEnabled(False)
        menu.addSeparator()
        menu.addAction("Open a scan file…", self.browse_scan)
        menu.addAction("Show the folder (rename, delete, share)", self.show_folder)

    def save_scan(self):
        name, accepted = QInputDialog.getText(self, "Save this scan", "Name, such as the plant or line:",
                                              text=f"Scan {self.taken.replace(':', '.')}")
        if not accepted:
            return
        try:
            path = self.scans / storage.file_name(name)
            if path.exists() and QMessageBox.question(
                    self, "Save this scan", f"Replace the saved scan “{name}”?") != QMessageBox.StandardButton.Yes:
                return
            storage.save(path, self.current_scan())
        except (OSError, ValueError) as err:
            QMessageBox.warning(self, "Save this scan", f"Could not save it:\n{err}")
            return
        self.statusBar().showMessage(f"Saved. Reopen it any time from Saved scans. File: {path}")

    def browse_scan(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open a scan", str(self.scans), "Saved scans (*.json)")
        if path:
            self.open_scan(Path(path))

    def open_scan(self, path: Path):
        try:
            self.show_scan(storage.load(path), path.name.removesuffix(storage.SUFFIX))
        except (OSError, ValueError) as err:
            QMessageBox.warning(self, "Open a scan", f"Could not open {path.name}:\n{err}")

    def show_scan(self, scan: storage.SavedScan, name: str):
        self.clear()
        self.search.clear()
        self.taken, self.scanned_range = scan.taken, scan.range
        self.range.setEditText(scan.range)
        for dev in scan.devices:
            self.put(dev)
        self.banner.setText(f"{name}: scanned {scan.taken}. This is what was found then, not what is online now. "
                            "Press Scan to check again.")
        self.banner.show()
        self.statusBar().showMessage(f"{len(self.rows)} devices in this saved scan")

    def show_folder(self):
        try:
            self.scans.mkdir(parents=True, exist_ok=True)
        except OSError as err:
            QMessageBox.warning(self, "Saved scans", str(err))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.scans)))

    # ----------------------------------------------------------- viewing
    def refilter(self):
        self.filter.update(self.search.text().strip(), self.kinds.currentData() or "")

    def selected(self) -> Device | None:
        rows = self.table.selectionModel().selectedRows()
        return rows[0].data(Qt.ItemDataRole.UserRole) if rows else None

    def show_details(self, *_):
        self.details.clear()
        self.connector.setEnabled(self.selected() is not None)
        if dev := self.selected():
            pairs = [(title, getattr(dev, field)) for title, field in COLUMNS]
            pairs += [("Network card maker", dev.mac_vendor), *dev.details]
            self.details.addTopLevelItems([QTreeWidgetItem([k, v]) for k, v in pairs if v])

    def fill_connect_menu(self):
        self.connect_menu.clear()
        if dev := self.selected():
            self.add_ways(self.connect_menu, dev)

    def add_ways(self, menu: QMenu, dev: Device):
        found = connect.ways(dev)
        for way in found:
            text = way.label + ("" if way.seen else "  (not seen in the scan)")
            menu.addAction(text.replace("&", "&&"), lambda way=way: self.connect_to(way))
        if not found:
            menu.addAction("This device offers nothing to connect to").setEnabled(False)

    def connect_to(self, way: connect.Way):
        user = ""
        if way.kind == "ssh":
            user, accepted = QInputDialog.getText(self, "Command line (SSH)", f"User name on {way.target}:")
            if not accepted:
                return
        try:
            message = connect.open_way(way, lambda url: QDesktopServices.openUrl(QUrl(url)),
                                       QApplication.clipboard().setText, user.strip())
        except (OSError, ValueError) as err:
            QMessageBox.information(self, "Connect", str(err))
            return
        self.statusBar().showMessage(message)

    def menu(self, position):
        index = self.table.indexAt(position)
        if not index.isValid():
            return
        dev = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)

        def add(text, action):
            item = QAction(text, menu)
            item.triggered.connect(lambda: action())
            menu.addAction(item)

        add(f"Copy “{index.data()}”", lambda: QApplication.clipboard().setText(index.data() or ""))
        add("Copy row", lambda: QApplication.clipboard().setText(
            "\t".join(getattr(dev, field) for _, field in COLUMNS)))
        menu.addSeparator()
        self.add_ways(menu, dev)
        menu.exec(self.table.viewport().mapToGlobal(position))

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export the list", "network devices.csv", "CSV (*.csv)")
        if path:
            try:
                self.write_csv(path)
            except OSError as err:
                QMessageBox.warning(self, "Export", f"Could not save the file:\n{err}")

    def write_csv(self, path: str):
        """What is on screen: filtered, in the shown order."""
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            out = csv.writer(f)
            out.writerow([title for title, _ in COLUMNS] + ["Details"])
            for row in range(self.filter.rowCount()):
                dev = self.filter.index(row, 0).data(Qt.ItemDataRole.UserRole)
                out.writerow([csv_safe(getattr(dev, field)) for _, field in COLUMNS]
                             + [csv_safe("; ".join(f"{k}: {v}" for k, v in dev.details))])

    def closeEvent(self, event):
        if self.thread:
            self.thread.stop.set()
            self.thread.wait(20000)
        event.accept()


def main():
    if sys.platform == "win32":  # show our icon on the taskbar, not Python's
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PlantNetworkScanner")
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(resources.files("plantscan") / "data" / "icon.ico")))
    app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    if "--self-test" in sys.argv:  # used by the build to prove the packaged program runs
        from .net import mac_vendor
        ok = "Rockwell" in mac_vendor("00:00:BC:00:00:01") and not app.windowIcon().pixmap(32, 32).isNull()
        sys.exit(0 if ok else 1)
    window.check_updates(asked=False)  # silent when offline
    sys.exit(app.exec())
