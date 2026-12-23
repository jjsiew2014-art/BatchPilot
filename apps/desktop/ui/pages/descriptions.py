"""Description Template page — Premium Dark/Light layout aligned with Batch Upload & Channel Management."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from services.core_client import CoreClient
from services.worker_manager import WorkerManager
from ui.components.quick_upload_widgets import make_icon, make_page_title_icon, make_vdivider
from ui.i18n import tr
from ui.pages.description_studio import TemplateManagerView
from ui.styles.theme_manager import is_light_theme


class DescriptionsPage(QWidget):
    """Description Template workspace hosting the unified Template Manager."""

    def __init__(
        self, core: CoreClient, workers: WorkerManager, notify_fn, parent=None
    ) -> None:
        super().__init__(parent)
        self.setObjectName("DescriptionTemplatePage")
        self._core = core
        self._workers = workers
        self._notify = notify_fn

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Unified Header Bar (matches QuickUploadPage & ChannelsPage)
        header_bar = QFrame()
        header_bar.setObjectName("DescHeaderBar")
        header = QHBoxLayout(header_bar)
        header.setContentsMargins(20, 14, 20, 12)
        header.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setSpacing(10)

        self.title_label = QLabel(tr("Description Template"))
        self.title_label.setObjectName("PageTitle")
        self._count_badge = QLabel(tr("0 templates"))
        self._count_badge.setObjectName("ChipBadge")
        title_row.addWidget(make_page_title_icon("nav_template"), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(self.title_label)
        title_row.addWidget(self._count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)

        self._subtitle_label = QLabel(
            tr("Manage reusable Jinja2 description templates with live validation, preview, and version history")
        )
        self._subtitle_label.setObjectName("PageSubtitle")
        title_col.addLayout(title_row)
        title_col.addWidget(self._subtitle_label)
        header.addLayout(title_col, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)

        self._import_btn = QPushButton(tr("Import JSON"))
        self._import_btn.setObjectName("SecondaryButton")
        self._import_btn.setFixedHeight(34)

        self._export_btn = QPushButton(tr("Export JSON"))
        self._export_btn.setObjectName("SecondaryButton")
        self._export_btn.setFixedHeight(34)

        self._refresh_btn = QPushButton(tr("Refresh"))
        self._refresh_btn.setObjectName("SecondaryButton")
        self._refresh_btn.setFixedHeight(34)

        self._new_btn = QPushButton(tr("New Template"))
        self._new_btn.setObjectName("PrimaryButton")
        self._new_btn.setFixedHeight(34)
        self._new_btn.setIcon(make_icon("plus", "#FFFFFF", 14))

        actions.addWidget(self._import_btn)
        actions.addWidget(self._export_btn)
        actions.addWidget(self._refresh_btn)
        actions.addWidget(make_vdivider())
        actions.addWidget(self._new_btn)
        header.addLayout(actions)
        root.addWidget(header_bar)

        self.template_manager_view = TemplateManagerView(
            core,
            workers,
            notify_fn,
            on_count_changed=self._update_count,
        )
        self._import_btn.clicked.connect(self.template_manager_view._import_json)
        self._export_btn.clicked.connect(self.template_manager_view._export_json)
        self._refresh_btn.clicked.connect(self.template_manager_view.refresh_with_guard)
        self._new_btn.clicked.connect(self.template_manager_view._new_blank)
        root.addWidget(self.template_manager_view, 1)

        self._sync_header_icons()

    def _sync_header_icons(self) -> None:
        fg = "#475569" if is_light_theme() else "#CBD5E1"
        self._import_btn.setIcon(make_icon("import", fg, 14))
        self._export_btn.setIcon(make_icon("export", fg, 14))
        self._refresh_btn.setIcon(make_icon("refresh", fg, 14))
        self._new_btn.setIcon(make_icon("plus", "#FFFFFF", 14))

    def _update_count(self, count: int) -> None:
        noun = "template" if count == 1 else "templates"
        self._count_badge.setText(tr(f"{count} {noun}"))

    def refresh_theme(self) -> None:
        self._sync_header_icons()
        self.template_manager_view.refresh_theme()

    def refresh(self) -> None:
        self.template_manager_view.refresh()
