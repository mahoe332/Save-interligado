from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QPushButton, QTableWidget,
                               QTableWidgetItem, QWidget)


def table(headers: list[str]) -> QTableWidget:
    widget = QTableWidget(0, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.setSelectionBehavior(QAbstractItemView.SelectRows)
    widget.setSelectionMode(QAbstractItemView.SingleSelection)
    widget.setEditTriggers(QAbstractItemView.NoEditTriggers)
    widget.verticalHeader().setVisible(False)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    widget.horizontalHeader().setStretchLastSection(True)
    return widget


def fill(widget: QTableWidget, rows: list[list], data: list | None = None):
    widget.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            item = QTableWidgetItem(str(value))
            item.setToolTip(str(value).replace("<", "‹"))
            if c == 0 and data:
                item.setData(Qt.UserRole, data[r])
            widget.setItem(r, c, item)
    widget.resizeColumnsToContents()


def selected(widget: QTableWidget):
    row = widget.currentRow()
    return widget.item(row, 0).data(Qt.UserRole) if row >= 0 and widget.item(row, 0) else None


def buttons(*specs) -> QWidget:
    holder = QWidget()
    layout = QHBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    for text, callback in specs:
        button = QPushButton(text)
        button.clicked.connect(lambda _=False, f=callback: f())
        layout.addWidget(button)
    layout.addStretch()
    return holder
