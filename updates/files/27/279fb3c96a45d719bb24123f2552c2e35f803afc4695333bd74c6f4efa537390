"""Company identity dialog: name, welcome line, logo, accent colour and live phone preview."""
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QPixmap
from qgis.PyQt.QtWidgets import (QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                                 QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSplitter,
                                 QVBoxLayout, QWidget)

from ..i18n import tr
from ..seal import core as seal_core
from . import brand, capture_ui
from .phone_preview import PhonePreviewPanel


def brand_error_text(err):
    """Map a BrandError reason code to a plain, translated message."""
    code = str(err or "").strip()
    messages = {
        "url_not_allowed": tr("Web addresses are not allowed in the company name or welcome line."),
        "reserved_name": tr("The company name and welcome line cannot contain \"Biruni\"."),
        "name_too_long": tr("Company name must be at most {n} characters.").format(n=brand.MAX_NAME),
        "welcome_too_long": tr("Welcome line must be at most {n} characters.").format(n=brand.MAX_WELCOME),
        "invalid_accent": tr("Enter a 6-digit hex colour (for example #12A594) or leave it blank."),
        "logo_missing": tr("The selected logo file could not be found."),
        "logo_empty": tr("The selected logo file is empty."),
        "logo_too_large": tr("Logo file must be 5 MB or smaller."),
        "logo_unreadable": tr("Could not read the selected logo file."),
        "unsupported_logo_format": tr("Logo must be a PNG or JPEG image."),
        "logo_invalid_header": tr("The selected file is not a valid PNG or JPEG image."),
        "logo_dimensions_too_large": tr("Logo dimensions must be at most 4096 × 4096 pixels."),
        "logo_decode_failed": tr("Could not decode the selected logo image."),
        "logo_encode_failed": tr("Could not prepare the logo image."),
        "logo_too_complex": tr("This logo is too detailed to fit within the 16 KB phone limit. Try a simpler image."),
        "oversize": tr("Company identity details are too large to send to phones."),
    }
    return messages.get(code) or tr("Invalid company identity ({code}).").format(code=code or "error")


class BrandDialog(QDialog):
    """Configure the office's company identity (name, welcome line, logo, accent) with a live phone preview."""

    def __init__(self, dock=None, parent=None, folder=None):
        if parent is None and isinstance(dock, QWidget):
            parent = dock
        super().__init__(parent)
        self._dock = dock
        if folder is not None:
            self._folder = folder
        elif dock is not None and hasattr(dock, "_cert_folder"):
            self._folder = dock._cert_folder()
        else:
            self._folder = None

        self.setWindowTitle(tr("Company name and logo"))
        self.resize(920, 560)

        self._doc = brand.load(self._folder)
        self._picked_logo_path = None
        self._remove_logo = False
        self._preview_logo_png = brand.load_logo(self._folder) if self._doc.get("lg") else None
        self._updating = False

        root = QVBoxLayout(self)
        intro = QLabel(tr("Show your company's name, welcome line, logo and accent colour on the phone page and "
                          "in job reports. Biruni GIS stays in the byline and report footer."))
        intro.setWordWrap(True)
        root.addWidget(intro)

        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()

        self.name_edit = QLineEdit(self._doc.get("n") or "")
        self.name_edit.setMaxLength(brand.MAX_NAME)
        self.name_edit.setPlaceholderText(tr("e.g. Al-Waha Distribution Co."))
        self.name_edit.textChanged.connect(self._on_draft_changed)
        form.addRow(tr("Company name:"), self.name_edit)

        self.welcome_edit = QLineEdit(self._doc.get("w") or "")
        self.welcome_edit.setMaxLength(brand.MAX_WELCOME)
        self.welcome_edit.setPlaceholderText(tr("Short line shown on the phone welcome screen"))
        self.welcome_edit.textChanged.connect(self._on_draft_changed)
        form.addRow(tr("Welcome line:"), self.welcome_edit)

        logo_row = QHBoxLayout()
        self.logo_thumb = QLabel()
        self.logo_thumb.setFixedSize(64, 64)
        self.logo_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.logo_thumb.setFrameShape(QFrame.Shape.StyledPanel)
        logo_row.addWidget(self.logo_thumb)

        logo_btns = QVBoxLayout()
        self.pick_logo_btn = QPushButton(tr("Choose logo…"))
        self.pick_logo_btn.clicked.connect(self._choose_logo)
        self.remove_logo_btn = QPushButton(tr("Remove logo"))
        self.remove_logo_btn.clicked.connect(self._clear_logo)
        logo_btns.addWidget(self.pick_logo_btn)
        logo_btns.addWidget(self.remove_logo_btn)
        logo_btns.addStretch(1)
        logo_row.addLayout(logo_btns)
        logo_row.addStretch(1)
        form.addRow(tr("Logo (PNG / JPEG):"), logo_row)

        accent_row = QHBoxLayout()
        ac_init = f"#{self._doc['ac']}" if self._doc.get("ac") else ""
        self.accent_edit = QLineEdit(ac_init)
        self.accent_edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.accent_edit.setMaxLength(7)
        self.accent_edit.setMaximumWidth(110)
        self.accent_edit.setPlaceholderText(f"#{brand.DEFAULT_ACCENT}")
        self.accent_edit.textChanged.connect(self._on_draft_changed)
        self.swatch = QLabel()
        self.swatch.setFixedSize(28, 24)
        self.swatch.setFrameShape(QFrame.Shape.StyledPanel)
        self.pick_color_btn = QPushButton(tr("Pick colour…"))
        self.pick_color_btn.clicked.connect(self._pick_color)
        accent_row.addWidget(self.accent_edit)
        accent_row.addWidget(self.swatch)
        accent_row.addWidget(self.pick_color_btn)
        accent_row.addStretch(1)
        form.addRow(tr("Accent colour:"), accent_row)

        lv.addLayout(form)

        self.adjusted_lbl = QLabel()
        self.adjusted_lbl.setObjectName("GpsHint")
        self.adjusted_lbl.setWordWrap(True)
        self.adjusted_lbl.hide()
        lv.addWidget(self.adjusted_lbl)

        self.error_lbl = QLabel()
        self.error_lbl.setWordWrap(True)
        self.error_lbl.setStyleSheet(f"color: {capture_ui.tokens(self)['danger']};")
        self.error_lbl.hide()
        lv.addWidget(self.error_lbl)

        lv.addStretch(1)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        phdr = QHBoxLayout()
        phdr.addWidget(QLabel(tr("Phone preview")))
        phdr.addStretch(1)
        self.screen_combo = QComboBox()
        self.screen_combo.addItem(tr("Welcome screen"), "intro")
        self.screen_combo.addItem(tr("Work screen"), "work")
        self.screen_combo.currentIndexChanged.connect(self._on_screen_changed)
        phdr.addWidget(self.screen_combo)
        self.preview_dark_btn = QPushButton(tr("Dark"))
        self.preview_dark_btn.setCheckable(True)
        phdr.addWidget(self.preview_dark_btn)
        rv.addLayout(phdr)

        self.preview = PhonePreviewPanel(self)
        self.preview_dark_btn.toggled.connect(self.preview.set_theme)
        rv.addWidget(self.preview, 1)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(left)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 2)
        self.splitter.setSizes([520, 360])
        root.addWidget(self.splitter, 1)

        foot = QHBoxLayout()
        self.remove_btn = QPushButton(tr("Remove identity"))
        self.remove_btn.clicked.connect(self._confirm_remove)
        foot.addWidget(self.remove_btn)
        foot.addStretch(1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.save)
        self.buttons.rejected.connect(self.reject)
        foot.addWidget(self.buttons)
        root.addLayout(foot)

        self._refresh_logo_thumb()
        self._on_screen_changed()
        self._on_draft_changed()

    # ---- logo & colour helpers --------------------------------------------------------------------
    def _refresh_logo_thumb(self):
        if self._preview_logo_png:
            pm = QPixmap()
            if pm.loadFromData(self._preview_logo_png, "PNG"):
                self.logo_thumb.setPixmap(pm.scaled(56, 56, Qt.AspectRatioMode.KeepAspectRatio,
                                                    Qt.TransformationMode.SmoothTransformation))
                self.logo_thumb.setText("")
                self.remove_logo_btn.setEnabled(True)
                return
        self.logo_thumb.setPixmap(QPixmap())
        self.logo_thumb.setText(tr("No logo"))
        self.remove_logo_btn.setEnabled(False)

    def set_logo_file(self, path):
        """Validate and stage a PNG/JPEG logo file for live preview and saving."""
        try:
            phone_png, _src_png, _meta = brand.prepare_logo(path)
        except brand.BrandError as e:
            self._show_error(brand_error_text(e))
            return False
        self._picked_logo_path = path
        self._remove_logo = False
        self._preview_logo_png = phone_png
        self._clear_error()
        self._refresh_logo_thumb()
        self._on_draft_changed()
        return True

    def _choose_logo(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Choose company logo"), "", tr("Images (*.png *.jpg *.jpeg)")
        )
        if path:
            self.set_logo_file(path)

    def _clear_logo(self):
        self._picked_logo_path = None
        self._remove_logo = True
        self._preview_logo_png = None
        self._refresh_logo_thumb()
        self._on_draft_changed()

    def _pick_color(self):
        raw = self.accent_edit.text().strip()
        try:
            hex6 = brand.clean({"ac": raw})["ac"] or brand.DEFAULT_ACCENT
        except brand.BrandError:
            hex6 = brand.DEFAULT_ACCENT
        picked = QColorDialog.getColor(QColor("#" + hex6), self, tr("Choose accent colour"))
        if picked.isValid():
            self.accent_edit.setText(picked.name().upper())

    def _update_swatch(self, hex_color):
        b = capture_ui.tokens(self)["control_border"]
        self.swatch.setStyleSheet(f"background-color: {hex_color}; border: 1px solid {b}; border-radius: 3px;")

    def _show_error(self, msg):
        self.error_lbl.setText(msg)
        self.error_lbl.setVisible(bool(msg))

    def _clear_error(self):
        self.error_lbl.clear()
        self.error_lbl.hide()

    # ---- preview & validation ---------------------------------------------------------------------
    def _sample_form(self):
        if self._dock is not None and hasattr(self._dock, "form"):
            try:
                f = self._dock.form()
                if f:
                    return f
            except Exception:  # noqa: BLE001
                pass
        return [
            {"label": tr("Location"), "type": "text", "req": True},
            {"label": tr("Condition"), "type": "choice", "choices": [tr("Good"), tr("Needs repair")]},
        ]

    def _on_screen_changed(self, *_a):
        if self.screen_combo.currentData() == "work":
            self.preview.set_screen(None)
            self.preview.set_form(self._sample_form())
        else:
            self.preview.set_form(self._sample_form())
            self.preview.set_screen("intro")

    def _update_remove_btn(self):
        has_any = (
            brand.has_brand(self._doc)
            or bool(self.name_edit.text().strip())
            or bool(self.welcome_edit.text().strip())
            or bool(self.accent_edit.text().strip())
            or bool(self._preview_logo_png)
        )
        self.remove_btn.setEnabled(has_any)

    def _on_draft_changed(self, *_a):
        if self._updating:
            return
        self._update_remove_btn()
        raw_ac = self.accent_edit.text().strip()
        try:
            cleaned = brand.clean({
                "n": self.name_edit.text(),
                "w": self.welcome_edit.text(),
                "ac": raw_ac,
            })
        except brand.BrandError as e:
            self._show_error(brand_error_text(e))
            try:
                info = brand.derive(raw_ac)
                self._update_swatch(info["light"])
                self._show_adjusted(raw_ac, info)
            except brand.BrandError:
                self._update_swatch("#" + brand.DEFAULT_ACCENT)
                self.adjusted_lbl.hide()
            return

        self._clear_error()
        info = brand.derive(cleaned["ac"])
        self._update_swatch("#" + (cleaned["ac"] or brand.DEFAULT_ACCENT))
        self._show_adjusted(cleaned["ac"], info)

        if cleaned["n"] or cleaned["w"] or cleaned["ac"] or self._preview_logo_png:
            self.preview.set_brand(cleaned, self._preview_logo_png)
        else:
            self.preview.set_brand(None, None)

    def _show_adjusted(self, raw_ac, info):
        if raw_ac and info.get("adjusted"):
            self.adjusted_lbl.setText(
                tr("Adjusted slightly for readability on light and dark screens (light {light}, dark {dark}).").format(
                    light=info["light"], dark=info["dark"]
                )
            )
            self.adjusted_lbl.show()
        else:
            self.adjusted_lbl.clear()
            self.adjusted_lbl.hide()

    # ---- save / remove ----------------------------------------------------------------------------
    def _notify_dock(self):
        if self._dock is None:
            return
        srv = getattr(self._dock, "server", None)
        if srv is not None and hasattr(srv, "refresh_brand"):
            try:
                srv.refresh_brand()
            except Exception:  # noqa: BLE001
                pass
        refresh_link = getattr(self._dock, "_refresh_drive_link", None)
        if callable(refresh_link):
            try:
                refresh_link()
            except Exception:  # noqa: BLE001
                pass

    def save(self):
        """Validate, save brand.json (and logo files), sync empty seal office name, and notify the dock."""
        try:
            doc = brand.set_brand(
                name=self.name_edit.text(),
                welcome=self.welcome_edit.text(),
                accent=self.accent_edit.text(),
                logo_path_or_none=self._picked_logo_path,
                remove_logo=self._remove_logo,
                folder=self._folder,
            )
        except brand.BrandError as e:
            self._show_error(brand_error_text(e))
            return False

        self._doc = doc
        self._picked_logo_path = None
        self._remove_logo = False
        if doc.get("n") and not seal_core.office():
            try:
                seal_core.set_office(doc["n"])
            except Exception:  # noqa: BLE001
                pass
        self._notify_dock()
        self.accept()
        return True

    def _ask_remove(self):
        return QMessageBox.question(
            self, tr("Remove identity"),
            tr("Remove the company name, welcome text, colour and logo now? Cancel does not bring them back."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def _confirm_remove(self):
        if self._ask_remove():
            self.remove_identity()

    def remove_identity(self):
        """Clear company identity and logo files, refresh live preview and dock."""
        self._doc = brand.clear_brand(folder=self._folder)
        self._picked_logo_path = None
        self._remove_logo = False
        self._preview_logo_png = None
        self._updating = True
        try:
            self.name_edit.clear()
            self.welcome_edit.clear()
            self.accent_edit.clear()
        finally:
            self._updating = False
        self._clear_error()
        self._refresh_logo_thumb()
        self._on_draft_changed()
        self._notify_dock()
        return self._doc
