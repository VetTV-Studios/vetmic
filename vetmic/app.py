"""Tray app + settings window. Owns all UI and state; no audio code."""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFormLayout, QLabel, QMenu,
    QMessageBox, QSlider, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from . import APP_NAME, APP_SLUG, VIRTUAL_SOURCE_NAME
from .filterchain import FilterChainProcess, generated_config_path, render_config
from .health import (
    HealthAction, HealthState, HealthTracker, PairSample, sample_pair, watchdog_log,
)
from .plugin import find_plugin
from .sources import (
    PendingVolumeFix, get_default_source, get_source_volume_percent,
    list_capture_sources, set_default_source, set_source_volume, source_exists,
)
from .state import (
    MIN_BUFFER_MAX_FRAMES, MIN_BUFFER_MIN_FRAMES,
    MIN_THRESH_MAX_DB, MIN_THRESH_MIN_DB,
    POST_FILTER_MAX_BETA, POST_FILTER_MIN_BETA,
    SLIDER_MAX_DB, SLIDER_MIN_DB, State, autostart_path, setup_logging, state_dir,
)

logger = setup_logging()


HEALTH_TEXT = {
    HealthState.VERIFYING: "on, verifying output…",
    HealthState.PASSING: "on, output passing ✓",
    HealthState.REBUILDING: "rebuilding filter chain…",
    HealthState.FAILED: "FAILED — output silent",
}
_HEALTH_DOT = {
    HealthState.VERIFYING: "#e67e22",
    HealthState.PASSING: "#27ae60",
    HealthState.REBUILDING: "#e67e22",
    HealthState.FAILED: "#c0392b",
}


def make_icon(enabled: bool, health: HealthState = HealthState.PASSING) -> QIcon:
    """Mic icon: measured-state dot on (green/amber/red), grey + slash off."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    body = QColor("#3daee9") if enabled else QColor("#7f8c8d")
    painter.setBrush(body)
    painter.setPen(Qt.NoPen)
    painter.drawRoundedRect(24, 6, 16, 30, 8, 8)          # mic capsule
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(body, 4))
    painter.drawArc(14, 14, 36, 36, 180 * 16, 180 * 16)   # cradle
    painter.drawLine(32, 50, 32, 58)                      # stem
    painter.drawLine(20, 58, 44, 58)                      # base
    if enabled:
        painter.setBrush(QColor(_HEALTH_DOT[health]))
        painter.setPen(QPen(QColor("white"), 2))
        painter.drawEllipse(42, 42, 18, 18)
    else:
        painter.setPen(QPen(QColor("#c0392b"), 5))
        painter.drawLine(12, 52, 52, 12)
    painter.end()
    return QIcon(pixmap)


def _autostart_exec() -> str:
    for installed in (Path(f"/usr/bin/{APP_SLUG}"),
                      Path.home() / ".local" / "bin" / APP_SLUG):
        if installed.exists():
            return str(installed)
    repo_root = Path(__file__).resolve().parent.parent
    return f"env PYTHONPATH={repo_root} {sys.executable} -m {APP_SLUG}"


def set_autostart(enabled: bool) -> None:
    path = autostart_path()
    if enabled:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "[Desktop Entry]\nType=Application\n"
            f"Name={APP_NAME}\n"
            f"Exec={_autostart_exec()}\n"
            f"Icon={APP_SLUG}\n"
            "Comment=AI microphone noise suppression\n"
            "X-GNOME-Autostart-enabled=true\n",
            encoding="utf-8")
    else:
        path.unlink(missing_ok=True)


class SettingsWindow(QWidget):
    def __init__(self, controller: "Controller") -> None:
        super().__init__()
        self.controller = controller
        self.setWindowTitle(f"{APP_NAME} Settings")
        self.setWindowIcon(make_icon(controller.state.enabled))

        self.mic_combo = QComboBox()
        self.mic_combo.currentIndexChanged.connect(controller.on_mic_changed)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(SLIDER_MIN_DB, SLIDER_MAX_DB)
        self.slider.setValue(controller.state.attenuation_db)
        self.slider.valueChanged.connect(self._update_slider_label)
        self.slider.sliderReleased.connect(controller.on_slider_released)
        self.slider_label = QLabel()
        self._update_slider_label(controller.state.attenuation_db)

        self.gate_slider = QSlider(Qt.Horizontal)
        self.gate_slider.setRange(MIN_THRESH_MIN_DB, MIN_THRESH_MAX_DB)
        self.gate_slider.setValue(controller.state.min_threshold_db)
        self.gate_slider.valueChanged.connect(self._update_gate_label)
        self.gate_slider.sliderReleased.connect(controller.on_gate_released)
        self.gate_label = QLabel()
        self._update_gate_label(controller.state.min_threshold_db)

        self.buffer_slider = QSlider(Qt.Horizontal)
        self.buffer_slider.setRange(MIN_BUFFER_MIN_FRAMES, MIN_BUFFER_MAX_FRAMES)
        self.buffer_slider.setValue(controller.state.min_processing_buffer)
        self.buffer_slider.valueChanged.connect(self._update_buffer_label)
        self.buffer_slider.sliderReleased.connect(controller.on_buffer_released)
        self.buffer_label = QLabel()
        self._update_buffer_label(controller.state.min_processing_buffer)

        self.post_filter_slider = QSlider(Qt.Horizontal)
        self.post_filter_slider.setRange(
            int(round(POST_FILTER_MIN_BETA * 1000)),
            int(round(POST_FILTER_MAX_BETA * 1000)))
        self.post_filter_slider.setValue(
            int(round(controller.state.post_filter_beta * 1000)))
        self.post_filter_slider.valueChanged.connect(self._update_post_filter_label)
        self.post_filter_slider.sliderReleased.connect(controller.on_post_filter_released)
        self.post_filter_label = QLabel()
        self._update_post_filter_label(self.post_filter_slider.value())

        hint = QLabel("Applying new settings restarts noise suppression "
                      "and causes a brief (sub-second) audio dropout.\n"
                      "Higher Noise Gate mutes background TV/keyboard noise; "
                      "if your voice clips, lower Noise Gate or raise Gate Buffer.")
        hint.setWordWrap(True)

        self.default_checkbox = QCheckBox(
            f"Set {APP_NAME} as default microphone while enabled")
        self.default_checkbox.setChecked(controller.state.set_default)
        self.default_checkbox.toggled.connect(controller.on_set_default_toggled)

        self.autostart_checkbox = QCheckBox(f"Start {APP_NAME} on login")
        self.autostart_checkbox.setChecked(controller.state.autostart)
        self.autostart_checkbox.toggled.connect(controller.on_autostart_toggled)

        form = QFormLayout()
        form.addRow("Microphone:", self.mic_combo)
        form.addRow(self.slider_label, self.slider)
        form.addRow(self.gate_label, self.gate_slider)
        form.addRow(self.buffer_label, self.buffer_slider)
        form.addRow(self.post_filter_label, self.post_filter_slider)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(hint)
        layout.addWidget(self.default_checkbox)
        layout.addWidget(self.autostart_checkbox)

    def _update_slider_label(self, value: int) -> None:
        self.slider_label.setText(f"Strength (Attenuation Limit): {value} dB")

    def _update_gate_label(self, value: int) -> None:
        suffix = " (off)" if value <= MIN_THRESH_MIN_DB else ""
        self.gate_label.setText(f"Noise Gate (Min SNR): {value:+d} dB{suffix}")

    def _update_buffer_label(self, value: int) -> None:
        self.buffer_label.setText(f"Gate Buffer: {value} frames ({value * 10} ms)")

    def _update_post_filter_label(self, milli_beta: int) -> None:
        beta = milli_beta / 1000.0
        suffix = " (off)" if milli_beta == 0 else ""
        self.post_filter_label.setText(f"Post Filter (Beta): {beta:.3f}{suffix}")

    def refresh_mics(self) -> None:
        selected = self.controller.state.source_name
        self.mic_combo.blockSignals(True)
        self.mic_combo.clear()
        for source in list_capture_sources({VIRTUAL_SOURCE_NAME}):
            self.mic_combo.addItem(source.description, source.name)
            if source.name == selected:
                self.mic_combo.setCurrentIndex(self.mic_combo.count() - 1)
        self.mic_combo.blockSignals(False)


class Controller(QObject):
    _health_sampled = Signal(object)  # PairSample | None, from worker thread

    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self.app = app
        self.state = State.load()
        self.process = FilterChainProcess()
        self._pending_default = False
        self._pending_volume: PendingVolumeFix | None = None
        self._health = HealthTracker()
        self._sampling = False

        self.settings = SettingsWindow(self)
        self.settings.refresh_mics()

        self.tray = QSystemTrayIcon(make_icon(False))
        self.tray.setToolTip(APP_NAME)
        menu = QMenu()
        self.toggle_action = QAction("Noise suppression", self, checkable=True)
        self.toggle_action.triggered.connect(self.on_toggle)
        menu.addAction(self.toggle_action)
        self.default_action = QAction("Set as default mic", self, checkable=True)
        self.default_action.setChecked(self.state.set_default)
        self.default_action.triggered.connect(
            lambda checked: self.settings.default_checkbox.setChecked(checked))
        menu.addAction(self.default_action)
        self.status_action = QAction("Status: off", self, enabled=False)
        menu.addAction(self.status_action)
        self.restore_action = QAction("Restore previous microphone", self)
        self.restore_action.triggered.connect(self.disable)
        self.restore_action.setVisible(False)
        menu.addAction(self.restore_action)
        menu.addSeparator()
        settings_action = QAction("Settings…", self)
        settings_action.triggered.connect(self.show_settings)
        menu.addAction(settings_action)
        quit_action = QAction("Quit", self)
        quit_action.triggered.connect(self.quit)
        menu.addAction(quit_action)
        self.tray.setContextMenu(menu)
        self.tray.show()

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._poll)
        self._timer.start()

        self._health_timer = QTimer(self)
        self._health_timer.setInterval(2500)
        self._health_timer.timeout.connect(self._health_tick)
        self._health_sampled.connect(self._on_health_sample)

    # -- startup / shutdown -------------------------------------------------
    def startup(self) -> None:
        if find_plugin() is None:
            self._show_plugin_missing()
            self.state.enabled = False
            self._restore_stale_default()
            self._sync_ui()
            return
        self._restore_stale_default()
        if self.state.enabled:
            self.enable()
        self._sync_ui()

    def _restore_stale_default(self) -> None:
        """If a previous run died while our source was default, restore it."""
        prev = self.state.previous_default_source
        if prev and get_default_source() == VIRTUAL_SOURCE_NAME and not self.process.running:
            if set_default_source(prev):
                logger.info("Restored stale default source %s", prev)
            self.state.previous_default_source = ""
            self.state.save()

    def quit(self) -> None:
        # Clean up now, but keep state.enabled so autostart relaunch
        # restores suppression without user action.
        self._stop_and_restore()
        self.state.save()
        self.app.quit()

    # -- enable / disable / apply -------------------------------------------
    def enable(self) -> bool:
        plugin = find_plugin()
        if plugin is None:
            self._show_plugin_missing()
            return False
        if self.state.set_default and not self.state.previous_default_source:
            current = get_default_source()
            if current and current != VIRTUAL_SOURCE_NAME:
                self.state.previous_default_source = current
        self._render_and_start(plugin)
        self.state.enabled = True
        self.state.save()
        self._sync_ui()
        logger.info("Noise suppression enabled (source=%s, %d dB, gate=%+d dB, buf=%d, beta=%.3f)",
                    self.state.source_name or "<default>", self.state.attenuation_db,
                    self.state.min_threshold_db, self.state.min_processing_buffer,
                    self.state.post_filter_beta)
        return True

    def disable(self) -> None:
        self._stop_and_restore()
        self.state.enabled = False
        self.state.save()
        self._sync_ui()
        logger.info("Noise suppression disabled")

    def _render_and_start(self, plugin: Path) -> None:
        config_path = generated_config_path()
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            render_config(
                plugin, self.state.attenuation_db, self.state.source_name,
                min_threshold_db=self.state.min_threshold_db,
                min_processing_buffer=self.state.min_processing_buffer,
                post_filter_beta=self.state.post_filter_beta),
            encoding="utf-8")
        self.process.start(config_path)
        self._pending_default = self.state.set_default
        # One volume fix per chain (re)start, applied in _poll once the
        # node appears — covers enable, settings apply, watchdog rebuild.
        self._pending_volume = PendingVolumeFix()
        self._health.started(time.monotonic())
        if not self._health_timer.isActive():
            self._health_timer.start()
        self._sync_ui()

    def _apply(self) -> None:
        """Re-render + restart the child (brief dropout on apply)."""
        if not self.state.enabled:
            return
        plugin = find_plugin()
        if plugin is None:
            self.disable()
            self._show_plugin_missing()
            return
        current = get_default_source()
        if (self.state.set_default and not self.state.previous_default_source
                and current and current != VIRTUAL_SOURCE_NAME):
            self.state.previous_default_source = current
        self._render_and_start(plugin)
        self.state.save()

    def _stop_and_restore(self) -> None:
        self.process.stop()
        self._pending_default = False
        self._pending_volume = None
        self._health_timer.stop()
        prev = self.state.previous_default_source
        if prev:
            if set_default_source(prev):
                logger.info("Restored default source %s", prev)
            else:
                logger.warning("Could not restore default source %s", prev)
            self.state.previous_default_source = ""

    # -- UI callbacks ---------------------------------------------------------
    def on_toggle(self, checked: bool) -> None:
        if checked:
            if not self.enable():
                self.toggle_action.setChecked(False)
        else:
            self.disable()

    def on_mic_changed(self, _index: int) -> None:
        name = self.settings.mic_combo.currentData() or ""
        if name == self.state.source_name:
            return
        self.state.source_name = name
        self.state.save()
        self._apply()

    def on_slider_released(self) -> None:
        value = self.settings.slider.value()
        if value == self.state.attenuation_db:
            return
        self.state.attenuation_db = value
        self.state.save()
        self._apply()

    def on_gate_released(self) -> None:
        value = self.settings.gate_slider.value()
        if value == self.state.min_threshold_db:
            return
        self.state.min_threshold_db = value
        self.state.save()
        self._apply()

    def on_buffer_released(self) -> None:
        value = self.settings.buffer_slider.value()
        if value == self.state.min_processing_buffer:
            return
        self.state.min_processing_buffer = value
        self.state.save()
        self._apply()

    def on_post_filter_released(self) -> None:
        value = round(self.settings.post_filter_slider.value() / 1000.0, 3)
        if value == self.state.post_filter_beta:
            return
        self.state.post_filter_beta = value
        self.state.save()
        self._apply()

    def on_set_default_toggled(self, checked: bool) -> None:
        self.state.set_default = checked
        self.default_action.setChecked(checked)
        if self.state.enabled:
            if checked:
                current = get_default_source()
                if not self.state.previous_default_source and current != VIRTUAL_SOURCE_NAME:
                    self.state.previous_default_source = current
                self._pending_default = True
            else:
                prev = self.state.previous_default_source
                if prev:
                    set_default_source(prev)
                    self.state.previous_default_source = ""
                self._pending_default = False
        self.state.save()

    def on_autostart_toggled(self, checked: bool) -> None:
        try:
            set_autostart(checked)
        except OSError as error:
            logger.error("Autostart update failed: %s", error)
            QMessageBox.critical(self.settings, APP_NAME,
                                 f"Could not update autostart entry:\n{error}")
            self.settings.autostart_checkbox.blockSignals(True)
            self.settings.autostart_checkbox.setChecked(not checked)
            self.settings.autostart_checkbox.blockSignals(False)
            return
        self.state.autostart = checked
        self.state.save()

    def show_settings(self) -> None:
        self.settings.refresh_mics()
        self.settings.show()
        self.settings.raise_()
        self.settings.activateWindow()

    # -- output health watchdog ------------------------------------------------
    def _health_input_name(self) -> str:
        if self.state.source_name:
            return self.state.source_name
        if self.state.previous_default_source:
            return self.state.previous_default_source
        current = get_default_source()
        return current if current != VIRTUAL_SOURCE_NAME else ""

    def _health_tick(self) -> None:
        if (self._sampling or not self.state.enabled or not self.process.running
                or self._health.state is HealthState.FAILED):
            return
        input_name = self._health_input_name()
        if not input_name:
            return  # cannot tell speech from silence; stay unverified
        output_name = VIRTUAL_SOURCE_NAME if source_exists(VIRTUAL_SOURCE_NAME) else None
        self._sampling = True

        def work() -> None:
            try:
                self._health_sampled.emit(sample_pair(input_name, output_name))
            finally:
                self._sampling = False

        threading.Thread(target=work, daemon=True).start()

    def _on_health_sample(self, pair: PairSample | None) -> None:
        if pair is None or not self.state.enabled:
            return  # inconclusive window: sampler failed, never judge on it
        action = self._health.observe(pair, time.monotonic())
        if action is HealthAction.PASSING:
            watchdog_log.info(
                "output verified passing (input %.1f dBFS, output %.1f dBFS)",
                pair.input.rms_dbfs, pair.output.rms_dbfs)
            self._sync_ui()
        elif action is HealthAction.REBUILD:
            watchdog_log.error(
                "silent output confirmed (input %.1f dBFS, output %.1f dBFS, "
                "zero-fraction %.3f); rebuild %d/%d",
                pair.input.rms_dbfs, pair.output.rms_dbfs,
                pair.output.zero_fraction,
                self._health.rebuilds_done, self._health.max_rebuilds)
            self._sync_ui()
            self._apply()  # same restart path as the manual apply/toggle
        elif action is HealthAction.FAIL_FINAL:
            watchdog_log.error(
                "silent output persists after %d rebuilds (input %.1f dBFS, "
                "output %.1f dBFS); giving up, user action needed",
                self._health.max_rebuilds,
                pair.input.rms_dbfs, pair.output.rms_dbfs)
            self._health_timer.stop()
            self._sync_ui()
            self.tray.showMessage(
                APP_NAME,
                "Noise suppression output is silent and rebuilds did not "
                "fix it. Use 'Restore previous microphone' in the tray "
                f"menu. Log: {state_dir() / 'filter-chain.log'}",
                QSystemTrayIcon.Critical, 10000)

    # -- polling --------------------------------------------------------------
    def _poll(self) -> None:
        if self._pending_volume is not None and self.process.running:
            # Must settle before the watchdog's first judged window:
            # _poll runs every 1 s and PendingVolumeFix settles 1.5 s
            # after first sight of the node. Measured end to end
            # 2026-12-08: confirmed at enable+3.8 s with a 2.0 s
            # settle; shortened to 1.5 s for margin inside the
            # watchdog's 4 s grace (health.py).
            percent = (get_source_volume_percent(VIRTUAL_SOURCE_NAME)
                       if source_exists(VIRTUAL_SOURCE_NAME) else None)
            action = self._pending_volume.observe(percent, time.monotonic())
            if action == "set":
                if set_source_volume(VIRTUAL_SOURCE_NAME):
                    logger.info("Virtual source volume set to 100%% (was %s%%)",
                                percent)
                else:
                    logger.warning("Could not set virtual source volume")
            elif action == "done":
                logger.info("Virtual source volume confirmed at 100%")
                self._pending_volume = None
        if self._pending_default and self.process.running:
            if source_exists(VIRTUAL_SOURCE_NAME):
                if set_default_source(VIRTUAL_SOURCE_NAME):
                    logger.info("Default source set to %s", VIRTUAL_SOURCE_NAME)
                self._pending_default = False
        if self.state.enabled and not self.process.running:
            logger.error("Filter-chain process exited unexpectedly; disabling")
            self._stop_and_restore()
            self.state.enabled = False
            self.state.save()
            self._sync_ui()
            self.tray.showMessage(
                APP_NAME, "Noise suppression stopped unexpectedly. "
                f"See {state_dir() / 'filter-chain.log'}.",
                QSystemTrayIcon.Critical, 5000)

    # -- helpers ----------------------------------------------------------------
    def _sync_ui(self) -> None:
        # Tray shows measured state only: from enable until the watchdog's
        # first judged-good window it says "verifying", never "on ✓".
        enabled = self.state.enabled
        health = self._health.state
        self.tray.setIcon(make_icon(enabled, health))
        self.toggle_action.blockSignals(True)
        self.toggle_action.setChecked(enabled)
        self.toggle_action.blockSignals(False)
        text = HEALTH_TEXT[health] if enabled else "off"
        self.tray.setToolTip(f"{APP_NAME} — {text}")
        self.status_action.setText(f"Status: {text}")
        self.restore_action.setVisible(
            enabled and health is HealthState.FAILED)

    def _show_plugin_missing(self) -> None:
        logger.error("DeepFilterNet LADSPA plugin not found")
        script = Path(f"/usr/share/{APP_SLUG}/scripts/install-plugin.sh")
        instruction = (f"Run:\n  {script} --user" if script.exists() else
                       f"From the {APP_NAME} repo, run:\n  scripts/install-plugin.sh --user")
        QMessageBox.critical(
            self.settings, APP_NAME,
            "The DeepFilterNet noise-suppression plugin is not installed.\n\n"
            f"{instruction}\n\n"
            "That downloads the pinned plugin to ~/.ladspa/ "
            "(system installs put it in /usr/lib/ladspa/). "
            f"Then re-launch {APP_NAME}.")


def main(argv: list[str] | None = None) -> int:
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("VetTV-Studios")
    app.setQuitOnLastWindowClosed(False)
    if not QSystemTrayIcon.isSystemTrayAvailable():
        logger.error("No system tray available on this desktop")
        QMessageBox.critical(None, APP_NAME, "No system tray available on this desktop.")
        return 1
    controller = Controller(app)
    controller.startup()
    return app.exec()
