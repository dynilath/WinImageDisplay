"""从固定的 GitHub 仓库读取稳定发行版。下载和校验不阻塞 Qt 事件循环。"""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from urllib.request import Request, urlopen

from PyQt5.QtCore import Qt, QTimer, QUrl, pyqtSignal
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import QApplication, QMenu, QMessageBox, QProgressDialog, QToolButton

from . import __version__

REPO = "dynilath/WinImageDisplay"
RELEASES = f"https://github.com/{REPO}/releases"
INSTALLER = "ImageDisplay-Setup.exe"


@dataclass(frozen=True)
class Release:
    tag: str
    digest: str
    size: int


def parse_release(data, current=__version__):
    tag = data.get("tag_name", "")
    if data.get("draft") or data.get("prerelease") or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        return None
    if tuple(map(int, tag[1:].split("."))) <= tuple(map(int, current.split("."))):
        return None
    for item in data.get("assets", []):
        if item.get("name") != INSTALLER or item.get("state") != "uploaded":
            continue
        digest = item.get("digest") or ""
        size = item["size"]
        if re.fullmatch("sha256:[0-9a-f]{64}", digest) and 0 < size <= 512 * 1024**2:
            return Release(tag, digest[7:], size)
    raise ValueError("新版缺少可校验的 Windows 安装包。")


def latest():
    request = Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                      headers={"Accept": "application/vnd.github+json",
                               "User-Agent": f"WinImageDisplay/{__version__}"})
    with urlopen(request, timeout=12) as response:
        return parse_release(json.loads(response.read(2 * 1024**2)))


def download(release, directory, progress, cancelled):
    url = f"{RELEASES}/download/{release.tag}/{INSTALLER}"
    directory.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    received = 0
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
        temp = Path(stream.name)
        try:
            with urlopen(url, timeout=30) as response:
                while block := response.read(256 * 1024):
                    if cancelled.is_set():
                        return None
                    received += len(block)
                    if received > release.size:
                        raise ValueError("安装包大小不符。")
                    stream.write(block)
                    digest.update(block)
                    progress(received)
            if received != release.size or digest.hexdigest() != release.digest:
                raise ValueError("安装包校验失败，已取消更新。")
            stream.close()
            destination = directory / INSTALLER
            os.replace(temp, destination)
            return destination
        finally:
            stream.close()
            temp.unlink(missing_ok=True)


class UpdateButton(QToolButton):
    completed = pyqtSignal(object, object)
    progress = pyqtSignal(int)

    def __init__(self, window):
        super().__init__(window)
        self.host = window
        self.installed = sys.platform == "win32" and getattr(sys, "frozen", False)
        self.setText("版本与更新")
        self.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self)
        menu.addAction(f"检查更新  ·  v{__version__}", self.check)
        auto = menu.addAction("启动时检查更新")
        auto.setCheckable(True)
        auto.setChecked(window.workspace.auto_check and self.installed)
        auto.setEnabled(self.installed)
        auto.toggled.connect(self._toggle)
        self.setMenu(menu)
        self.completed.connect(self._finish)
        self.progress.connect(self._advance)
        self.dialog = None
        if auto.isChecked():
            QTimer.singleShot(2000, lambda: self.check(automatic=True))

    def _toggle(self, checked):
        self.host.workspace.auto_check = checked
        self.host._save()

    def _run(self, task):
        self.setEnabled(False)

        def work():
            try:
                result, error = task(), None
            except Exception as exc:
                result, error = None, str(exc)
            self.completed.emit(result, error)

        threading.Thread(target=work, daemon=True).start()

    def check(self, automatic=False):
        if not self.isEnabled() or (automatic and not self.host.workspace.auto_check):
            return
        self.automatic = automatic
        self.setText("正在检查更新…")
        self._run(latest)

    def _advance(self, value):
        if self.dialog is not None:
            self.dialog.setValue(value)

    def _finish(self, result, error):
        self.setEnabled(True)
        self.setText("版本与更新")
        if self.dialog is not None:
            self.dialog.canceled.disconnect()
            self.dialog.close()
            self.dialog.deleteLater()
            self.dialog = None
            if not error and result and not self.cancelled.is_set():
                self._install(result)
                return
            if error and not self.cancelled.is_set():
                QMessageBox.warning(self, "更新失败", error)
            return
        if error:
            if not self.automatic:
                QMessageBox.warning(self, "检查更新失败", error)
        elif result is None:
            if not self.automatic:
                QMessageBox.information(self, "检查更新", "当前已是最新稳定版。")
        elif self.automatic and (self.host.canvas.presenting or QApplication.activeModalWidget()):
            self.setText(f"有新版本 {result.tag}")
        elif not self.installed:
            if QMessageBox.question(self, "发现新版", f"打开 {result.tag} 的 GitHub 发布页？") == QMessageBox.Yes:
                QDesktopServices.openUrl(QUrl(f"{RELEASES}/tag/{result.tag}"))
        elif QMessageBox.question(
                self, "发现新版", f"下载并安装 {result.tag}（{result.size / 1024**2:.1f} MB）？\n"
                "校验通过后会关闭所有地图窗口，安装并重新启动。",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.cancelled = threading.Event()
            self.dialog = QProgressDialog("正在下载并校验更新…", "取消", 0, result.size, self.host)
            self.dialog.setWindowModality(Qt.ApplicationModal)
            self.dialog.setAutoClose(False)
            self.dialog.setAutoReset(False)
            self.dialog.canceled.connect(self.cancelled.set)
            self.dialog.show()
            self._run(lambda: download(result, self.host.path.parent / "updates",
                                       self.progress.emit, self.cancelled))

    def _install(self, installer: Path):
        self.host._save()
        if self.host.unsaved:
            return
        try:
            # Inno Setup 负责已安装文件的替换，限制在当前用户目录。
            subprocess.Popen([str(installer), "/SP-", "/SILENT", "/NORESTART", "/APPUPDATE=1"],
                             cwd=installer.parent, env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
        except OSError as exc:
            QMessageBox.warning(self, "无法启动安装程序", str(exc))
        else:
            self.host.close()
