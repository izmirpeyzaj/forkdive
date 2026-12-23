"""The window where the user chooses who reads the answers, and enters their own key for ElevenLabs or Cartesia."""
import threading
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QPushButton
import i18n, prefs, voice_services as services
from i18n import t


def reason(error):
    if isinstance(error, services.BadKey): return t("voice.bad_key", service=error)
    if isinstance(error, services.NoCredit): return t("voice.no_credit", service=error)
    return t("voice.failed", error=str(error)[:120])


class VoiceWindow(QDialog):
    listed = Signal(int, object)              # (which request, voices or an error)

    def __init__(self, saved=lambda: None):
        super().__init__()
        self.saved, self.asked = saved, 0
        self.setWindowTitle(t("voice.title")); self.setWindowFlag(Qt.WindowStaysOnTopHint); self.setMinimumWidth(440)
        self.service = QComboBox(); self.service.addItem(t("voice.computer"), "")
        for k, name in services.NAMES.items(): self.service.addItem(name, k)
        self.key = QLineEdit(); self.key.setEchoMode(QLineEdit.Password)
        self.link = QLabel(); self.link.setOpenExternalLinks(True)
        self.check = QPushButton(t("voice.check")); self.check.setAutoDefault(False)
        self.voice = QComboBox()
        self.about = QLabel(); self.about.setWordWrap(True)
        self.state = QLabel(); self.state.setWordWrap(True); self.state.setTextFormat(Qt.PlainText)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Save).setText(t("voice.save")); self.buttons.button(QDialogButtonBox.Cancel).setText(t("voice.cancel"))
        self.form = QFormLayout(self)
        self.form.addRow(t("voice.service"), self.service); self.form.addRow(t("voice.key"), self.key)
        self.form.addRow("", self.link); self.form.addRow("", self.check); self.form.addRow(t("voice.voice"), self.voice)
        for w in (self.about, self.state, self.buttons): self.form.addRow(w)
        self.listed.connect(self.on_listed); self.check.clicked.connect(self.ask)
        self.key.textEdited.connect(self.edited); self.service.currentIndexChanged.connect(self.chosen)
        self.buttons.accepted.connect(self.save); self.buttons.rejected.connect(self.reject)
        self.service.setCurrentIndex(max(0, self.service.findData(prefs.load()["voice_service"]))); self.chosen()

    def chosen(self):
        service = self.service.currentData()
        for w in (self.key, self.link, self.check, self.voice): self.form.setRowVisible(w, bool(service))
        self.about.setText(t("voice.about_service", service=services.NAMES[service]) if service else t("voice.about_computer"))
        self.key.setText(services.key(service) if service else "")
        if service: self.link.setText(f'<a href="{services.PAGES[service]}">{t("voice.get_key")}</a>')
        self.edited()
        if self.key.text(): self.ask()

    def edited(self):
        """Voices belong to a key: another key needs another list."""
        self.asked += 1; self.voice.clear(); self.state.setText(""); self.check.setEnabled(True); self.ready()

    def ready(self):
        service = self.service.currentData()
        # an emptied key can be saved too: that forgets it
        self.buttons.button(QDialogButtonBox.Save).setEnabled(not service or self.voice.count() > 0 or not self.key.text().strip())

    def ask(self):
        self.edited()
        n, service, value, lang = self.asked, self.service.currentData(), self.key.text().strip(), i18n.code()
        self.check.setEnabled(False); self.state.setText(t("voice.checking"))
        def work():
            try: found = services.voices(service, value, lang)
            except (OSError, ValueError) as e: found = e
            try: self.listed.emit(n, found)
            except RuntimeError: pass         # the window is gone
        threading.Thread(target=work, daemon=True).start()

    def on_listed(self, n, found):
        if n != self.asked: return
        self.check.setEnabled(True)
        if isinstance(found, Exception): self.state.setText(reason(found)); return
        for k, name in found: self.voice.addItem(name, k)
        self.voice.setCurrentIndex(max(0, self.voice.findData(prefs.load()["voice_id"])))
        self.state.setText(t("voice.ready") if found else t("voice.none")); self.ready()

    def save(self):
        service, value = self.service.currentData(), self.key.text().strip()
        try:
            if service: services.keep(service, value)
            if service and not value: service = ""
            prefs.save({"voice_service": service, "voice_id": self.voice.currentData() or "" if service else ""})
        except OSError as e: self.state.setText(reason(e)); return
        self.accept(); self.saved()
