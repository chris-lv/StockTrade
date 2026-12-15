"""Build with PyInstaller after npm run build, using a fresh output directory."""
import ssl
import sys
import re
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files

root = Path(SPECPATH)
if not (root / "web/index.html").exists():
    raise SystemExit("请先运行 npm run build")
# 固定入口只收集当前首页引用的构建资源，排除历史哈希文件。
version = re.search(r'^APP_VERSION = "([^"]+)"', (root/"controller.py").read_text(encoding="utf-8"), re.M)[1]
index = root/"web"/"index.html"
assets = re.findall(r'"\./(assets/[^"]+)"',index.read_text(encoding="utf-8"))
if not any(p.endswith(".js") for p in assets) or not any(p.endswith(".css") for p in assets):
    raise SystemExit("未找到当前页面的脚本或样式")
data = [(str(index),"web"), *((str(root/"web"/a),"web/assets") for a in assets), *collect_data_files("certifi")]
# 部分 Python 发行版的 ssl 模块在初始化时还会加载相邻的信任策略文件。
policy = Path(ssl.__file__).with_name("codex-rejected-cas.pem")
if policy.is_file():
    data.append((str(policy),"."))
native_keyring = {"darwin":"keyring.backends.macOS","win32":"keyring.backends.Windows",
                  "linux":"keyring.backends.SecretService"}
analysis = Analysis([str(root / "main.py")], pathex=[str(root)], binaries=[], datas=data,
                    hiddenimports=[native_keyring[sys.platform]], hookspath=[],
                    runtime_hooks=[], excludes=[], noarchive=False)
pyz = PYZ(analysis.pure)
exe_options = {}
if sys.platform == "win32":
    import subprocess
    from PyInstaller.utils.win32 import versioninfo as vi

    # 复用窗口图标，在独立进程内绘制，避免给打包进程加载 Qt。
    ico = Path(workpath) / "StockTrade.ico"
    subprocess.run([sys.executable, "-c",
                    "import sys; from main import QApplication, icon; app=QApplication(['StockTrade']); "
                    "sys.exit(0 if icon().pixmap(128).save(sys.argv[1], 'ICO') else 1)", str(ico)],
                   cwd=root, check=True)
    parts = (*map(int, version.split(".")), 0)
    fields = dict(ProductName="StockTrade", FileDescription="StockTrade · 市场工作台",
                  OriginalFilename="StockTrade.exe", FileVersion=version, ProductVersion=version)
    info = vi.VSVersionInfo(ffi=vi.FixedFileInfo(filevers=parts, prodvers=parts, fileType=1),
        kids=[vi.StringFileInfo([vi.StringTable("080404B0", [vi.StringStruct(k,v) for k,v in fields.items()])]),
              vi.VarFileInfo([vi.VarStruct("Translation", [0x0804,1200])])])
    exe_options.update(icon=str(ico),version=info)
exe = EXE(pyz, analysis.scripts, [], exclude_binaries=True, name="StockTrade",
          debug=False, strip=False, upx=False, console=False, **exe_options)
collection = COLLECT(exe, analysis.binaries, analysis.datas, strip=False, upx=False, name="StockTrade")
if sys.platform == "darwin":
    icon = root / ".venv/StockTrade.icns"
    bundle = BUNDLE(collection, name="StockTrade.app", version=version,
                    info_plist={"CFBundleVersion":version,"CFBundleDisplayName":"StockTrade "+version},
                    icon=str(icon) if icon.is_file() else None,
                    bundle_identifier="local.stocktrade.desktop")
