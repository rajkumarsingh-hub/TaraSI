"""Desktop container that presents Tara's existing chat UI inside a native window."""

from __future__ import annotations

import os
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QSize, QThread, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QCloseEvent, QDesktopServices
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QMainWindow, QMessageBox, QVBoxLayout, QWidget
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEnginePermission, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView

if sys.platform == "darwin":
    import objc
    from AppKit import (
        NSLayoutAttributeLeft,
        NSButton,
        NSImage,
        NSImageRight,
        NSMakeRect,
        NSControlSizeRegular,
        NSTitlebarAccessoryViewController,
        NSWindowTitleHidden,
        NSObject,
    )

    class _NativeSidebarTarget(NSObject):
        def initWithOwner_(self, owner):
            self = objc.super(_NativeSidebarTarget, self).init()
            if self is None:
                return None
            self.owner = owner
            return self

        def toggleSidebar_(self, sender):
            self.owner._toggle_sidebar_from_titlebar()

from tara.config import load
from tara.runtime import RuntimeManager
from tara.webapp import ChatService, make_handler


class StartupWorker(QThread):
    status = Signal(str)
    failed = Signal(str)
    ready = Signal()

    def __init__(self, runtime: RuntimeManager):
        super().__init__()
        self.runtime = runtime

    def run(self) -> None:
        try:
            self.runtime.start(self.status)
            self.ready.emit()
        except Exception as exc:
            self.failed.emit(str(exc))


class LocalPage(QWebEnginePage):
    closeRequested = Signal()

    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):
        if url.scheme() == "tara" and url.host() == "close":
            self.closeRequested.emit()
            return False
        if url.scheme() == "https" and url.host():
            QDesktopServices.openUrl(url)
            return False
        if url.host() not in {"127.0.0.1", "localhost"}:
            return False
        return super().acceptNavigationRequest(url, navigation_type, is_main_frame)


class FixedZoomWebView(QWebEngineView):
    """Keep the desktop UI at its designed scale and ignore browser zoom gestures."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setZoomFactor(1.0)

    def keyPressEvent(self, event):
        zoom_keys = {
            Qt.Key.Key_Plus,
            Qt.Key.Key_Equal,
            Qt.Key.Key_Minus,
            Qt.Key.Key_0,
            Qt.Key.Key_KP_Add,
            Qt.Key.Key_KP_Subtract,
        }
        zoom_modifiers = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier
        if event.modifiers() & zoom_modifiers and event.key() in zoom_keys:
            event.accept()
            self.setZoomFactor(1.0)
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event):
        zoom_modifiers = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier
        if event.modifiers() & zoom_modifiers:
            event.accept()
            self.setZoomFactor(1.0)
            return
        super().wheelEvent(event)

    def event(self, event):
        if event.type() == QEvent.Type.NativeGesture and event.gestureType() in {
            Qt.NativeGestureType.ZoomNativeGesture,
            Qt.NativeGestureType.SmartZoomNativeGesture,
        }:
            event.accept()
            self.setZoomFactor(1.0)
            return True
        return super().event(event)


class TaraDesktopWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Tara")
        self.resize(1180, 850)
        self.sidebar_expanded = True
        self.settings = load()
        self.service = ChatService(self.settings)
        self.runtime = RuntimeManager(self.settings)
        self.server: ThreadingHTTPServer | None = None
        self.server_thread: threading.Thread | None = None
        self.closing = False

        self.view = FixedZoomWebView(self)
        page = LocalPage(self.view.page().profile(), self.view)
        page.closeRequested.connect(self.close)
        page.permissionRequested.connect(self._permission_requested)
        page.profile().downloadRequested.connect(self._download_requested)
        self.view.setPage(page)
        self.view.loadFinished.connect(self._page_loaded)
        web_settings = self.view.settings()
        web_settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)
        web_settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        self.status = QLabel("Starting Ollama and loading Tara…")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        container = QWidget(); layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.status)
        layout.addWidget(self.view, 1)
        self.setCentralWidget(container)
        self._native_titlebar_accessory_installed = False

        self.startup = StartupWorker(self.runtime)
        self.startup.status.connect(self.status.setText)
        self.startup.ready.connect(self._show_chat)
        self.startup.failed.connect(self._startup_failed)
        self.startup.finished.connect(self._finish_close_if_requested)
        self.startup.start()

    def _install_sidebar_titlebar_accessory(self):
        if self._native_titlebar_accessory_installed:
            return
        native_view = objc.objc_object(c_void_p=int(self.winId()))
        self._native_window = native_view.window()
        self._native_sidebar_target = _NativeSidebarTarget.alloc().initWithOwner_(self)
        button = NSButton.alloc().initWithFrame_(NSMakeRect(0, 0, 96, 32))
        button.setBordered_(False)
        button.setTitle_("Tara")
        button.setImage_(NSImage.imageWithSystemSymbolName_accessibilityDescription_("sidebar.left", "Toggle Sidebar"))
        button.setImagePosition_(NSImageRight)
        button.setControlSize_(NSControlSizeRegular)
        button.setToolTip_("Toggle Sidebar")
        button.setAccessibilityLabel_("Toggle Sidebar")
        button.setTarget_(self._native_sidebar_target)
        button.setAction_("toggleSidebar:")

        accessory = NSTitlebarAccessoryViewController.alloc().init()
        accessory.setView_(button)
        accessory.setLayoutAttribute_(NSLayoutAttributeLeft)
        self._native_window.setTitleVisibility_(NSWindowTitleHidden)
        self._native_window.addTitlebarAccessoryViewController_(accessory)
        self._native_titlebar_accessory = accessory
        self._native_sidebar_button = button
        self._native_titlebar_accessory_installed = True

    def _toggle_sidebar_from_titlebar(self):
        self.sidebar_expanded = not self.sidebar_expanded
        self._sync_sidebar_state()

    def _sync_sidebar_state(self):
        collapsed = str(not self.sidebar_expanded).lower()
        self.view.page().runJavaScript(
            """(() => {
              let observer;
              const apply = () => {
                const frame = document.querySelector('iframe[data-tara-legacy]');
                const shell = frame?.contentDocument?.getElementById('appShell')
                  || document.getElementById('appShell');
                if (shell) {
                  shell.classList.toggle('sidebar-collapsed', COLLAPSED);
                  observer?.disconnect();
                  return true;
                }
                if (frame && frame.dataset.taraSidebarSync !== 'true') {
                  frame.dataset.taraSidebarSync = 'true';
                  frame.addEventListener('load', apply, { once: true });
                }
                return false;
              };
              observer = new MutationObserver(() => apply());
              observer.observe(document.documentElement, { childList: true, subtree: true });
              if (apply()) observer.disconnect();
              setTimeout(() => observer?.disconnect(), 5000);
            })();""".replace("COLLAPSED", collapsed)
        )

    def _permission_requested(self, permission: QWebEnginePermission):
        origin = permission.origin()
        local_origin = origin.scheme() == "http" and origin.host() in {"127.0.0.1", "localhost"}
        audio_capture = permission.permissionType() == QWebEnginePermission.PermissionType.MediaAudioCapture
        if permission.isValid() and local_origin and audio_capture:
            permission.grant()
        else:
            permission.deny()

    def _download_requested(self, request):
        suggested = request.suggestedFileName() or request.downloadFileName() or "tara-export.json"
        destination, _selected_filter = QFileDialog.getSaveFileName(
            self, "Save Tara voice profile", str(Path.home() / "Downloads" / suggested), "JSON files (*.json)"
        )
        if not destination:
            request.cancel()
            return
        target = Path(destination).expanduser()
        request.setDownloadDirectory(str(target.parent))
        request.setDownloadFileName(target.name)
        request.accept()

    def _show_chat(self):
        if self.closing:
            return
        try:
            self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.service))
            self.server.daemon_threads = True
            self.server.service = self.service
            self.service.server = self.server
            self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.server_thread.start()
            self.status.hide()
            self.view.setUrl(QUrl(f"http://127.0.0.1:{self.server.server_port}/"))
        except Exception as exc:
            self._startup_failed(str(exc))

    def _page_loaded(self, ok: bool):
        if not ok:
            self.status.setText("Tara's chat UI could not load. Close and reopen the app.")
            self.status.show()
            return
        self._sync_sidebar_state()
        if sys.platform == "darwin":
            QTimer.singleShot(100, self._install_sidebar_titlebar_accessory)

    def _startup_failed(self, detail: str):
        self.status.setText("Tara could not start")
        QMessageBox.critical(self, "Tara could not start", detail)

    def closeEvent(self, event: QCloseEvent):
        self.closing = True
        if self.startup.isRunning():
            event.ignore()
            self.status.setText("Finishing startup before closing…")
            return
        self._shutdown_components()
        event.accept()

    def _finish_close_if_requested(self):
        if self.closing:
            self._shutdown_components()
            self.close()

    def _shutdown_components(self):
        self.service.stop()
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        self.runtime.stop()


def main() -> int:
    # Finder launches GUI apps with a minimal PATH. Add common Homebrew
    # locations so FFmpeg/FFprobe and other installed local tools are visible.
    path_parts = os.environ.get("PATH", "").split(os.pathsep)
    for directory in reversed(("/opt/homebrew/bin", "/usr/local/bin")):
        if Path(directory).is_dir() and directory not in path_parts:
            path_parts.insert(0, directory)
    os.environ["PATH"] = os.pathsep.join(path_parts)

    app = QApplication([])
    app.setApplicationName("Tara")
    app.setOrganizationName("Tara")
    app.setQuitOnLastWindowClosed(True)
    window = TaraDesktopWindow()
    window.show()
    return app.exec()
