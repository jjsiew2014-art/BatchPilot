"""Description Template page styled in the unified V3 dark desktop design system."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from services.core_client import CoreClient
from services.worker_manager import WorkerManager
from ui.components.quick_upload_widgets import make_icon, make_page_title_icon, make_vdivider
from ui.i18n import tr
from ui.pages.description_studio import TemplateManagerView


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

        # Unified V3 Header Bar (matches QuickUploadPage & PublishingCalendarPage)
        header_bar = QFrame()
        header_bar.setObjectName("DescHeaderBar")
        header = QHBoxLayout(header_bar)
        header.setContentsMargins(20, 14, 20, 12)
        header.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setSpacing(10)

        self.title_label = QLabel("Description Template")
        self.title_label.setObjectName("PageTitle")
        self._count_badge = QLabel("0 templates")
        self._count_badge.setObjectName("ChipBadge")
        title_row.addWidget(make_page_title_icon("nav_template"), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(self.title_label)
        title_row.addWidget(self._count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)

        sub = QLabel(
            "Manage reusable Jinja2 description templates with live validation, preview, and version history"
        )
        sub.setObjectName("PageSubtitle")
        title_col.addLayout(title_row)
        title_col.addWidget(sub)
        header.addLayout(title_col, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)

        import_btn = QPushButton("Import JSON")
        import_btn.setObjectName("SecondaryButton")
        import_btn.setIcon(make_icon("import", "#CBD5E1", 14))
        export_btn = QPushButton("Export JSON")
        export_btn.setObjectName("SecondaryButton")
        export_btn.setIcon(make_icon("export", "#CBD5E1", 14))
        refresh_btn = QPushButton("Refresh")
        refresh_btn.setObjectName("SecondaryButton")
        refresh_btn.setIcon(make_icon("refresh", "#CBD5E1", 14))
        new_btn = QPushButton("New Template")
        new_btn.setObjectName("PrimaryButton")
        new_btn.setIcon(make_icon("plus", "#FFFFFF", 14))

        actions.addWidget(import_btn)
        actions.addWidget(export_btn)
        actions.addWidget(refresh_btn)
        actions.addWidget(make_vdivider())
        actions.addWidget(new_btn)
        header.addLayout(actions)
        root.addWidget(header_bar)

        self.template_manager_view = TemplateManagerView(
            core,
            workers,
            notify_fn,
            on_count_changed=self._update_count,
        )
        import_btn.clicked.connect(self.template_manager_view._import_json)
        export_btn.clicked.connect(self.template_manager_view._export_json)
        refresh_btn.clicked.connect(self.template_manager_view.refresh_with_guard)
        new_btn.clicked.connect(self.template_manager_view._new_blank)
        root.addWidget(self.template_manager_view, 1)

    def _update_count(self, count: int) -> None:
        noun = "template" if count == 1 else "templates"
        self._count_badge.setText(tr(f"{count} {noun}"))

    def refresh(self) -> None:
        self.template_manager_view.refresh()
