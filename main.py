"""StockTrade 桌面入口。资源和通信桥均在本机，不开放网络端口。"""
import sys
from pathlib import Path

from PySide6.QtCore import QLockFile, QStandardPaths, QUrl, Qt, QCoreApplication
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (QApplication,QCheckBox,QDialog,QDialogButtonBox,QLabel,
    QLineEdit,QMainWindow,QMenu,QMessageBox,QSystemTrayIcon,QVBoxLayout)

from controller import APP_VERSION, Desk
from storage import Store

ROOT = Path(__file__).resolve().parent
INDEX = ROOT / "web" / "index.html"


def icon():
    pix = QPixmap(128,128)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#087e66"))
    p.drawRoundedRect(2,2,124,124,33,33)
    for x,top,bottom in [(33,57,88),(64,35,75),(95,43,62)]:
        p.setPen(QPen(QColor("#f4fff8"),5))
        p.drawLine(x,top-12,x,bottom+12)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#aeffd6" if x==64 else "#ffffff"))
        p.drawRoundedRect(x-10,top,20,bottom-top,4,4)
    p.end()
    return QIcon(pix)


class Page(QWebEnginePage):
    # 保持原生通信桥只对随应用打包的主页开放。
    def acceptNavigationRequest(self,url,kind,main):
        return main and url.isLocalFile() and Path(url.toLocalFile()).resolve() == INDEX.resolve()


class Window(QMainWindow):
    def __init__(self,db,with_tray=True):
        super().__init__()
        self.setWindowTitle(f"StockTrade {APP_VERSION} · 市场工作台")
        self.setMinimumSize(1050,725)
        self.resize(1370,890)
        self.web = QWebEngineView()
        self.setCentralWidget(self.web)
        self.profile = QWebEngineProfile(self)
        self.page = Page(self.profile,self.web)
        self.page.setBackgroundColor(QColor("#f5f7fa"))
        self.web.setPage(self.page)
        for attr in ("JavascriptCanOpenWindows","LocalContentCanAccessRemoteUrls",
                     "JavascriptCanAccessClipboard","AllowRunningInsecureContent"):
            self.web.settings().setAttribute(getattr(QWebEngineSettings.WebAttribute,attr),False)
        self.channel = QWebChannel(self.page)
        self.desk = Desk(db,self.edit_key)
        self.channel.registerObject("desk",self.desk)
        self.page.setWebChannel(self.channel)
        self.tray = None
        self.menu = QMenu(self)
        if with_tray and QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(icon(),self)
            self.tray.setToolTip(f"StockTrade {APP_VERSION} · 本地工作台")
            self.menu.addAction("打开 StockTrade",self.restore)
            self.menu.addAction("打开本地数据目录",lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(db.root))))
            self.menu.addSeparator()
            self.menu.addAction("退出并停止任务",QApplication.quit)
            self.tray.setContextMenu(self.menu)
            self.tray.activated.connect(self.tray_click)
            self.tray.messageClicked.connect(self.restore)
            self.desk.notify.connect(lambda title,body:self.tray.showMessage(title,body))
            self.desk.has_tray = True
            self.tray.show()
        quit_action = QAction("退出",self)
        quit_action.setShortcut("Ctrl+Q")
        quit_action.triggered.connect(QApplication.quit)
        self.addAction(quit_action)
        self.web.load(QUrl.fromLocalFile(str(INDEX)))

    def edit_key(self,name):
        dlg = QDialog(self)
        dlg.setWindowTitle(name + " · 配置 API Key")
        dlg.setMinimumWidth(440)
        layout = QVBoxLayout(dlg)
        layout.addWidget(QLabel("密钥只用于所选服务，不写入 SQLite 和报告。"))
        edit = QLineEdit()
        edit.setEchoMode(QLineEdit.EchoMode.Password)
        edit.setMaxLength(512)
        layout.addWidget(edit)
        save = QCheckBox("存入操作系统密钥库，供下次启动和定时报告使用")
        layout.addWidget(save)
        layout.addWidget(QLabel("未勾选时仅本次使用，已有系统密钥将保留。"))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)
        ok = dlg.exec() == QDialog.DialogCode.Accepted
        result = (edit.text().strip(),save.isChecked()) if ok else None
        edit.clear()
        dlg.deleteLater()
        return result

    def restore(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def tray_click(self,mode):
        if mode in (QSystemTrayIcon.ActivationReason.Trigger,QSystemTrayIcon.ActivationReason.DoubleClick):
            self.restore()

    def closeEvent(self,event):
        if self.tray and (self.desk.cfg["auto"] or self.desk.cfg["schedule"]):
            event.ignore()
            self.hide()
            self.desk.inform("StockTrade","已在托盘运行，可从托盘菜单完全退出。")
        else:
            event.accept()
            QCoreApplication.quit()


def check_market():
    # 只探测固定的公开指数，不加载个人库、密钥或用户配置。
    import traceback
    import market
    failed = False
    for kind, read in (
        ("quote",lambda: market.quotes(market.INDICES,diagnose=True)),
        ("daily",lambda: market.candles(market.INDICES[0])["rows"]),
    ):
        try:
            rows = read()
            print(kind, "rows", len(rows), flush=True)
            failed |= not bool(rows)
        except Exception as exc:
            failed = True
            traceback.print_exception(exc)
    return int(failed)


def main():
    if sys.argv[1:] == ["--check-market"]:
        return check_market()
    app = QApplication(sys.argv)
    app.setApplicationName("StockTrade")
    app.setApplicationVersion(APP_VERSION)
    app.setWindowIcon(icon())
    if not INDEX.exists():
        QMessageBox.warning(None,"StockTrade","前端资源不存在，请先执行 npm run build")
        return 1
    directory = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    lock = QLockFile(str(directory/"app.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        QMessageBox.information(None,"StockTrade "+APP_VERSION,
            "已有工作台在使用此账户。请在旧版托盘选择「退出并停止任务」，再打开新版。若没有其他实例，请检查本地数据目录权限。")
        return 0
    try:
        store = Store(directory,APP_VERSION)
    except Exception:
        QMessageBox.warning(None,"StockTrade","无法确认账户数据库或升级备份，请检查磁盘空间与数据目录。")
        return 1
    window = Window(store)
    window.show()
    result = app.exec()
    window.desk.timer.stop()
    store.close()
    lock.unlock()
    return result


if __name__ == "__main__":
    sys.exit(main())
