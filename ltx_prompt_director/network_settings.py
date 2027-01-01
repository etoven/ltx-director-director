"""Saved routed render destinations, independent of multicast discovery."""
from .director_controls import ActionButton
import ipaddress
import json

from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QSpinBox, QTableWidget, QTableWidgetItem, QHeaderView, QPushButton)

HOSTS_KEY = 'networkRender/hosts'
PORT_KEY = 'networkRender/port'
DEFAULT_PORT = 48765


def saved_hosts(settings):
    try:
        rows = json.loads(settings.value(HOSTS_KEY, '[]'))
        return rows if isinstance(rows, list) else []
    except (TypeError, ValueError):
        return []


def host_url(address, port):
    address = str(ipaddress.ip_address(address.strip()))
    port = int(port)
    if not 1 <= port <= 65535:
        raise ValueError('Port must be between 1 and 65535.')
    return f'ws://[{address}]:{port}' if ':' in address else f'ws://{address}:{port}'


class NetworkSettingsPanel(QWidget):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        layout = QVBoxLayout(self)
        note = QLabel('Add render hosts by IP when automatic discovery cannot cross your routers. '
                      'Only reachable hosts appear in the destination picker. Offline entries stay saved.')
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(int(settings.value(PORT_KEY, DEFAULT_PORT)))
        self.port.setToolTip('Listening port on this machine. Restart Director after changing it.')
        form.addRow('This machine’s render port', self.port)
        layout.addLayout(form)
        self.hosts = QTableWidget(0, 3)
        self.hosts.setHorizontalHeaderLabels(['Friendly name', 'IP address', 'Port'])
        self.hosts.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.hosts.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.hosts.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.hosts.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        for row in saved_hosts(settings):
            self.add_host(row)
        layout.addWidget(self.hosts)
        buttons = QHBoxLayout()
        add = ActionButton('Add host'); add.clicked.connect(lambda: self.add_host())
        remove = ActionButton('Remove selected'); remove.clicked.connect(self.remove_selected)
        buttons.addWidget(add); buttons.addWidget(remove); buttons.addStretch()
        layout.addLayout(buttons)
        hint = QLabel(f'The destination must run Director on the entered TCP port (default {DEFAULT_PORT}). '
                      'Use reachable addresses on your private routed network or VPN. '
                      'Friendly names are local to this machine. Saving Settings refreshes connections.')
        hint.setWordWrap(True); layout.addWidget(hint)

    def add_host(self, value=None):
        value = value or {}
        row = self.hosts.rowCount(); self.hosts.insertRow(row)
        for column, key in enumerate(('name', 'address', 'port')):
            self.hosts.setItem(row, column, QTableWidgetItem(str(value.get(key, DEFAULT_PORT if key == 'port' else ''))))

    def remove_selected(self):
        for row in sorted({index.row() for index in self.hosts.selectedIndexes()}, reverse=True):
            self.hosts.removeRow(row)

    def value(self):
        result = []
        seen = set()
        for row in range(self.hosts.rowCount()):
            name, address, port = [self.hosts.item(row, column).text().strip() for column in range(3)]
            if not name and not address:
                continue
            try:
                url = host_url(address, port)
            except ValueError as error:
                raise ValueError(f'Render host row {row + 1}: enter a valid IP address and port. {error}') from error
            if url in seen:
                raise ValueError(f'Render host row {row + 1}: this IP address and port are already listed.')
            seen.add(url)
            result.append(dict(name=name, address=str(ipaddress.ip_address(address)), port=int(port)))
        return result

    def save(self, hosts):
        self.settings.setValue(HOSTS_KEY, json.dumps(hosts))
        self.settings.setValue(PORT_KEY, self.port.value())
