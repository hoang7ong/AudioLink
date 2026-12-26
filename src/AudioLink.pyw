# -*- coding: utf-8 -*-
"""
AudioLink.pyw — cửa sổ app. Giao diện: ui.html · âm thanh: audiolink.py · cập nhật: updater.py ·
tìm và ghép máy: link.py · thu theo ứng dụng: proc_capture.py
"""

import configparser
import os
import socket
import sys
import threading
import time

import audiolink as A
import link as L
import minitray
import msstore
import updater

APP_DIR = A._app_dir()                       # nơi lưu cấu hình, máy đã ghép, nhật ký
INI = os.path.join(APP_DIR, "audiolink.ini")
PAIRED = os.path.join(APP_DIR, "may-da-ghep.json")
HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
HTML = os.path.join(HERE, "ui.html")
ICON = os.path.join(HERE, "audiolink.ico")
try:
    with open(os.path.join(HERE, "app-version.txt"), encoding="ascii") as _f:
        VERSION = _f.read().strip()          # tools/build.py ghi vào khi đóng gói
except OSError:
    VERSION = ""
APP_ID = "Long.AudioLink"                    # để thanh tác vụ không gộp vào Python
WIN_W, WIN_H = 640, 448                      # phần nhìn thấy của giao diện
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "AudioLink"


def _run_command():
    if getattr(sys, "frozen", False):
        return '"%s" --autostart' % sys.executable
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return '"%s" "%s" --autostart' % (pyw if os.path.exists(pyw) else sys.executable, os.path.abspath(__file__))


def is_autostart():
    if msstore.PACKAGED:
        try:
            return msstore.autostart()
        except Exception:                    # noqa: BLE001 — Windows không trả lời thì coi như đang tắt
            return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
        return True
    except (ImportError, OSError):
        return False


def set_autostart(on):
    if msstore.PACKAGED:
        try:
            msstore.set_autostart(on)
        except Exception:                    # noqa: BLE001
            pass
        return
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            if on:
                winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, _run_command())
            else:
                winreg.DeleteValue(k, RUN_NAME)
    except (ImportError, OSError):
        pass


def windows_accent():
    """Màu nhấn người dùng chọn trong Cài đặt Windows (bản sáng cho nền tối)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Accent") as k:
            b = winreg.QueryValueEx(k, "AccentPalette")[0]
        return ["#%02x%02x%02x" % tuple(b[4:7]), "#%02x%02x%02x" % tuple(b[0:3])]
    except (ImportError, OSError, TypeError):
        return None


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.168.1.1", 9))        # không gửi gì, chỉ hỏi Windows dùng card mạng nào
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


# khoá trên giao diện → (mục, khoá trong ini, mặc định)
FIELDS = {
    "role": ("DEFAULT", "role", ""), "ip": ("DEFAULT", "peer_ip", ""),
    "lang": ("DEFAULT", "language", "en"),
    "loop": ("sender", "loopback_device_name", ""), "mic": ("sender", "mic_device_name", ""),
    "source": ("sender", "audio_source", "all"), "apps": ("sender", "app_list", ""),
    "out": ("receiver", "output_device_name", ""), "margin": ("receiver", "jitter_margin_ms", "2"),
    "micd": ("receiver", "mic_delay_ms", "0"), "appd": ("receiver", "app_delay_ms", "0"),
    "tray_tip": ("DEFAULT", "tray_tip_shown", ""),
    "skip": ("DEFAULT", "skip_version", ""),
    "boot": ("DEFAULT", "show_at_startup", ""),          # "1": mở cùng Windows thì hiện cửa sổ, "" là nằm ở khay
    "autoup": ("DEFAULT", "auto_update", "1"),
    "tried": ("DEFAULT", "auto_update_tried", ""),       # bản đã thử tự cài: hỏng thì thôi, để người dùng bấm
}
NEEDS_RESTART = {"sender": ("loop", "mic", "source"), "receiver": ("out", "margin")}


TRAY = {     # mở, thoát, câu báo lần đầu bấm X, câu báo có bản mới
    "en": ("Open AudioLink", "Exit", "AudioLink is still running here. Right-click the icon to exit.", "Version {0} is available. Open AudioLink to update."),
    "vi": ("Mở AudioLink", "Thoát", "AudioLink vẫn đang chạy ở đây. Chuột phải vào biểu tượng để thoát.", "Đã có bản {0}. Mở AudioLink để cập nhật."),
    "zh": ("打开 AudioLink", "退出", "AudioLink 仍在此处运行。右键单击图标可退出。", "版本 {0} 已可用。打开 AudioLink 即可更新。"),
    "ja": ("AudioLink を開く", "終了", "AudioLink はここで動作しています。終了するにはアイコンを右クリックします。", "バージョン {0} を利用できます。AudioLink を開いて更新してください。"),
}
LOCK_PORT = 50558                            # giữ chỗ để không mở trùng; bản mở sau gõ cửa vào đây


class Tray:
    """Biểu tượng cạnh đồng hồ. Phải tạo trên luồng giao diện của Windows Forms."""

    def __init__(self, get_lang, on_open, on_exit):
        import clr
        clr.AddReference("System.Windows.Forms")
        clr.AddReference("System.Drawing")
        from System.Drawing import Icon
        from System.Windows.Forms import ContextMenuStrip, MouseButtons, NotifyIcon, SystemInformation, ToolTipIcon

        def later(fn):                       # không làm việc nặng trên luồng giao diện
            threading.Thread(target=fn, daemon=True).start()

        def relabel(*_):
            self._open.Text, self._exit.Text = TRAY.get(get_lang(), TRAY["en"])[:2]

        def clicked(sender, e):
            if e.Button == MouseButtons.Left:
                later(on_open)

        self._menu = ContextMenuStrip()
        self._open = self._menu.Items.Add("Open")
        self._exit = self._menu.Items.Add("Exit")
        self._open.Click += lambda s, e: later(on_open)
        self._exit.Click += lambda s, e: later(on_exit)
        self._menu.Opening += relabel
        relabel()
        size = SystemInformation.SmallIconSize
        self._icon = NotifyIcon()
        self._icon.Icon = Icon(ICON, size.Width, size.Height)
        self._icon.Text = "AudioLink"
        self._icon.ContextMenuStrip = self._menu
        self._icon.MouseClick += clicked
        self._icon.BalloonTipClicked += lambda s, e: later(on_open)
        self._icon.Visible = True
        self._info = ToolTipIcon.Info

    def tell(self, text):
        self._icon.ShowBalloonTip(5000, "AudioLink", text, self._info)

    def show(self, on):
        self._icon.Visible = on

    def remove(self):
        self._icon.Visible = False           # không thì icon ma còn lại tới khi rê chuột qua
        self._icon.Dispose()


class Api:
    """Các hàm giao diện gọi được. Thuộc tính bắt đầu bằng _ thì không lộ ra."""

    def __init__(self, **link_kw):
        self._window = None
        self._log = A.setup_logging("audiolink_app")
        self._thread = None
        self._lock = threading.RLock()
        self._devices = None
        self._ask = None
        self._tray = self._mini = None       # _mini: biểu tượng lúc chạy ẩn, khi chưa có cửa sổ
        self._quitting = False
        self._drawn = threading.Event()
        self._born, self._quiet, self._told = time.monotonic(), False, ""
        self._up = updater.Updater("" if msstore.PACKAGED else VERSION, APP_DIR, self._log,
                                   before=lambda: self._tray_visible(False), failed=lambda: self._tray_visible(True))
        self._push = threading.Event()
        self._cfg = self._load()
        if self._cfg["role"] not in ("sender", "receiver"):     # lần đầu: máy có CABLE thường là máy stream
            cable = any("cable input" in d.lower() for d in self.get_devices()["outs"])
            self._cfg["role"] = "receiver" if cable else "sender"
        self._link = L.Link(PAIRED, os.environ.get("COMPUTERNAME") or socket.gethostname(),
                            lambda: self._cfg["role"], self._on_up, self._on_down, self._on_change,
                            is_linked=lambda: bool(A.STATUS.get("remote")),
                            get_ip=lambda: self._cfg["ip"], **link_kw)
        self._link.start()
        threading.Thread(target=self._pusher, daemon=True).start()
        threading.Thread(target=self._updating, daemon=True).start()

    # ---- cấu hình ----
    def _load(self):
        cp = configparser.ConfigParser(interpolation=None)
        try:
            cp.read(INI, encoding="utf-8-sig")
        except (configparser.Error, OSError, UnicodeError):
            pass
        c = {k: cp.get(s, n, fallback=d) if s == "DEFAULT" or cp.has_section(s) else d
             for k, (s, n, d) in FIELDS.items()}
        for k, d in (("margin", 2.0), ("micd", 0.0), ("appd", 0.0)):
            try:
                c[k] = float(c[k])
            except ValueError:
                c[k] = d
        return c

    def _delays(self):
        """Khớp tiếng với hình: engine đọc hai số này liên tục nên không cần khởi động lại"""
        A.MIC_DELAY_MS, A.APP_DELAY_MS = float(self._cfg["micd"]), float(self._cfg["appd"])

    def _save(self):
        cp = configparser.ConfigParser(interpolation=None)
        try:
            cp.read(INI, encoding="utf-8-sig")
        except (configparser.Error, OSError, UnicodeError):
            cp = configparser.ConfigParser(interpolation=None)
        for k, (s, n, _) in FIELDS.items():
            if s != "DEFAULT" and not cp.has_section(s):
                cp.add_section(s)
            cp.set(s, n, str(self._cfg[k]))
        try:
            with open(INI, "w", encoding="utf-8") as f:
                cp.write(f)
        except OSError as e:
            self._log.warning("Không lưu được cấu hình: %s", e)

    def get_config(self):
        return dict(self._cfg, autostart=is_autostart(), local_ip=local_ip(),
                    host=self._link.host, accent=windows_accent())

    def get_devices(self):
        """Đọc lại mỗi lần gọi, để thiết bị vừa cài hay vừa cắm hiện ra ngay."""
        found = None
        if self._running():                   # PortAudio đang chạy thì giữ danh sách cũ: hỏi thẳng Windows
            try:
                import proc_capture
                found = proc_capture.list_devices()
            except Exception as e:            # noqa: BLE001
                self._log.warning("Không đọc lại được danh sách thiết bị: %s", e)
        elif A.pyaudio is not None:
            p = A.pyaudio.PyAudio()
            devs = []
            try:
                devs = [d for d in A.wasapi_devices(p)[1]
                        if not d.get("isLoopbackDevice") and "[loopback]" not in d["name"].lower()]
            except OSError as e:              # máy không có thiết bị âm thanh nào
                self._log.warning("Không đọc được thiết bị: %s", e)
            finally:
                p.terminate()
            found = {"outs": [d["name"] for d in devs if d["maxOutputChannels"] > 0],
                     "ins": [d["name"] for d in devs if d["maxInputChannels"] > 0]}
        if found:
            self._devices = found
        return self._devices or {"outs": [], "ins": []}

    def list_apps(self):
        import proc_capture
        return {"playing": proc_capture.list_audio_apps()}

    def set_autostart(self, on):
        set_autostart(bool(on))
        return {"autostart": is_autostart()}

    def apply(self, cfg):
        """Lưu và áp dụng ngay. Đổi danh sách app không làm ngắt tiếng."""
        with self._lock:
            old = dict(self._cfg)
            self._cfg.update({k: cfg[k] for k in FIELDS if k in cfg and k not in ("role", "tray_tip", "skip", "tried")})
            self._save()
            A.APP_LIST = self._cfg["apps"]
            self._delays()
            if self._running() and any(old[k] != self._cfg[k] for k in NEEDS_RESTART[self._cfg["role"]]):
                self._stop()
                self._start()

    def set_role(self, role):
        if role in ("sender", "receiver"):
            self._cfg["role"] = role
            self._save()
            self._link.cmd("rejoin")          # đang nối thì máy kia đổi vai theo

    # ---- cập nhật ----
    def _looking(self):
        """Cửa sổ có đang mở trước mắt người dùng không. Đang ẩn hay thu nhỏ thì không hỏi gì cả."""
        form = self._window.native if self._window is not None else None
        return form is not None and bool(form.Visible) and "Minimized" not in str(form.WindowState)

    def _updating(self):
        """Tự cập nhật. Bộ cài phải tắt app vài giây nên chỉ cài trong 2 phút đầu sau khi mở máy, hoặc lúc chưa kết nối."""
        if not self._up.enabled:
            return
        time.sleep(15)                        # vừa bật máy, để mạng lên đã
        while not self._quitting:
            try:
                if self._cfg["autoup"] == "1":
                    self._update_once()
            except Exception as e:            # noqa: BLE001
                self._log.warning("Tự cập nhật lỗi: %r", e)
            time.sleep(30)

    def _update_once(self):
        new = self._up.check()                # tự giãn 6 tiếng một lần, gọi nhiều cũng không hỏi thêm
        if new["status"] != "available" or new["version"] == self._cfg["skip"] or self._looking():
            return                            # cửa sổ đang mở thì đã có nút trên đó
        st = self._link.state
        free = not st["pair"] and (not st["peer"] or self._quiet and time.monotonic() - self._born < 120)
        if updater.everyone(sys.executable) or self._cfg["tried"] == new["version"]:
            if self._told != new["version"]:  # cài cho mọi người thì Windows sẽ hỏi quyền: để người dùng tự bấm
                self._told = new["version"]
                self._tell(TRAY.get(self._cfg["lang"], TRAY["en"])[3].format(new["version"]))
        elif free:
            self._cfg["tried"] = new["version"]
            self._save()
            self._log.info("Tự cập nhật lên %s", new["version"])
            self._up.start(quiet=True)

    def _tell(self, text):
        if self._mini is not None:
            self._mini.tell(text)
        elif self._tray is not None:
            self._on_ui(lambda: self._tray.tell(text))

    def _update_state(self, state):
        return dict(state, store=msstore.PACKAGED, current=VERSION, skipped=bool(state["version"]) and state["version"] == self._cfg["skip"])

    def check_update(self, force=False):
        return self._update_state(self._up.check(bool(force)) if self._looking() else self._up.state())

    def get_update(self):
        return self._update_state(self._up.state())

    def start_update(self):
        return self._update_state(self._up.start())

    def cancel_update(self):
        self._up.cancel()

    def skip_update(self, version):
        """Giữ bản hiện tại: không nhắc lại bản này nữa, bản sau vẫn nhắc."""
        self._cfg["skip"] = str(version)[:20]
        self._save()
        return self.get_update()

    # ---- kết nối ----
    def connect(self, pid):
        self._link.cmd("connect", str(pid))

    def confirm(self, sid, yes):
        self._link.cmd("confirm", str(sid), bool(yes))

    def cancel(self):
        self._link.cmd("cancel")

    def disconnect(self):
        self._link.cmd("disconnect")

    def forget(self):
        self._link.cmd("forget")

    def get_state(self):
        s = dict(A.STATUS)
        return {"link": self._link.state, "role": self._cfg["role"], "running": self._running(),
                "connected": s.get("connected"), "message": s.get("message"), "remote": s.get("remote"),
                "app_error": s.get("app_error")}

    # ---- link.py gọi ----
    def _on_up(self, role, ip, skey):
        with self._lock:
            same = self._running() and role == self._cfg["role"] == A.ROLE
            A.RECEIVER_IP, A.LINK_KEY = ip, skey
            self._cfg["role"] = role
            self._save()
            self._log.info("Đã nối với %s, vai %s", ip, role)
            if not same:
                self._stop()
                self._start()

    def _on_down(self):
        with self._lock:
            self._stop()
            A.LINK_KEY = b""

    def _on_change(self, st):
        self._push.set()

    def _pusher(self):
        """Báo giao diện vẽ lại khi có thay đổi; có người xin ghép thì đưa cửa sổ lên."""
        asked = None
        while True:
            self._push.wait()
            self._push.clear()
            w, p = self._window, self._link.state["pair"]
            if w is None:
                if p and p["ask"]:            # đang chạy ẩn mà có máy xin ghép
                    self._show()
                continue
            try:
                if p and p["ask"] and p["sid"] != asked:
                    asked = p["sid"]
                    self._show()
                if w.native.Visible:          # đang ẩn thì khỏi vẽ, lúc hiện lại giao diện tự cập nhật
                    w.evaluate_js("if(window.refresh)refresh();0")
            except Exception:                 # noqa: BLE001 — cửa sổ chưa mở xong / đang đóng
                pass

    # ---- âm thanh ----
    def _running(self):
        return self._thread is not None and self._thread.is_alive()

    def _start(self):
        c = self._cfg
        A._load_ini(c["role"])                # các khoá nâng cao trong ini
        A.ROLE = c["role"]
        A.LOOPBACK_DEVICE_NAME, A.MIC_DEVICE_NAME, A.MIC_ENABLED = c["loop"], c["mic"], bool(c["mic"])
        A.AUDIO_SOURCE, A.APP_LIST = c["source"], c["apps"]
        A.OUTPUT_DEVICE_NAME, A.JITTER_MARGIN_MS = c["out"], float(c["margin"])
        self._delays()
        A.LISTEN_PORT = A.UDP_PORT
        A.ALL_VIA = None                      # thử lại cách thu tốt nhất
        A.STOP_EVENT.clear()
        A.STATUS.clear()
        A.apply_priority(c["role"])
        self._thread = threading.Thread(target=A.engine_loop, args=(c["role"], self._log), daemon=True)
        self._thread.start()

    def _stop(self):
        A.STOP_EVENT.set()
        if self._thread:
            self._thread.join(timeout=6)
        self._thread = None
        A.STATUS.clear()

    # ---- cửa sổ ----
    def fit(self, w, h):
        """Khung ẩn của Windows ăn bớt cửa sổ: đo phần thật sự thấy rồi bù cho đúng cỡ."""
        if w < 100 or h < 100:                # đang thu nhỏ, để lần sau
            return {"done": False}
        if abs(w - WIN_W) <= 2 and abs(h - WIN_H) <= 2:
            return {"done": True}
        a = self._ask
        self._ask = (WIN_W, WIN_H) if a is None else (min(a[0] * WIN_W / w, 1400), min(a[1] * WIN_H / h, 1000))
        self._window.resize(round(self._ask[0]), round(self._ask[1]))
        return {"done": False}

    def minimize(self):
        self._window.minimize()

    def close(self):
        """Nút X: chỉ ẩn cửa sổ, tiếng vẫn chạy. Tắt hẳn bằng Exit ở biểu tượng cạnh đồng hồ."""
        if self._tray is None:                # không tạo được biểu tượng thì đừng giấu mất cửa sổ
            self._window.minimize()
            return
        self._window.hide()
        self._sleep()
        if not self._cfg["tray_tip"]:
            self._cfg["tray_tip"] = "1"
            self._save()
            self._on_ui(lambda: self._tray.tell(TRAY.get(self._cfg["lang"], TRAY["en"])[2]))

    def _tray_visible(self, on):
        """Bộ cài tắt ngang app: giấu biểu tượng trước để không còn icon ma."""
        try:
            if self._mini is not None:
                self._mini.show(on)
            if self._tray is not None:
                self._on_ui(lambda: self._tray.show(on))
        except Exception:                     # noqa: BLE001
            pass

    def _sleep(self):
        """Đang ẩn: cho phần giao diện ngủ để nhả CPU và RAM. Hiện cửa sổ là tự thức."""
        def go():
            view = self._window.native.browser.webview
            if not self._window.native.Visible and view.CoreWebView2 is not None:
                view.CoreWebView2.TrySuspendAsync()
        try:
            self._on_ui(go)
        except Exception as e:                # noqa: BLE001
            self._log.info("Giao diện không ngủ được: %s", e)

    def _on_ui(self, fn):
        from System import Action
        self._window.native.Invoke(Action(fn))

    def _show(self):
        if self._window is None:              # đang chạy ẩn, chưa có cửa sổ: main() sẽ tạo
            if self._mini is not None:
                self._mini.finish("open")
            return
        form = self._window.native
        asleep = form is not None and (not form.Visible or "Minimized" in str(form.WindowState))
        if asleep:
            self._drawn.clear()
        self._window.show()
        self._window.restore()
        try:
            self._on_ui(lambda: self._window.native.Activate())
        except Exception as e:                # noqa: BLE001
            self._log.warning("Không đưa được cửa sổ lên trước: %s", e)
        if asleep:
            threading.Thread(target=self._redraw, daemon=True).start()

    def painted(self):
        """Giao diện báo là vừa vẽ xong thật sự"""
        self._drawn.set()

    def _redraw(self, first=2):
        """Hiện lại mà WebView2 vẫn chưa vẽ (cửa sổ xám) thì tắt bật phần giao diện cho nó vẽ lại"""
        def again():
            view = self._window.native.browser.webview
            view.Visible = False
            view.Visible = True
        for n in range(3):
            if self._drawn.wait(first if n == 0 else 2) or self._quitting or not self._window.native.Visible:
                return
            self._log.warning("Cửa sổ hiện mà chưa vẽ, vẽ lại")
            try:
                self._on_ui(again)
            except Exception as e:            # noqa: BLE001
                self._log.warning("Không vẽ lại được: %s", e)

    def _exit(self):
        self._quitting = True
        if self._window is None:
            if self._mini is not None:
                self._mini.finish("exit")
            return
        if self._tray is not None:
            tray, self._tray = self._tray, None
            try:
                self._on_ui(tray.remove)
            except Exception:                 # noqa: BLE001
                pass
        self._window.destroy()

    def _closing(self):
        """Alt+F4 hay Close window ở thanh tác vụ: xử lý như nút X."""
        if self._quitting:
            return True
        threading.Thread(target=self.close, daemon=True).start()
        return False

    def _attach(self):
        """Gắn biểu tượng cạnh đồng hồ và cho phép Windows tắt máy, Task Manager tắt app."""
        form = self._window.native

        def build():
            try:
                from System.Windows.Forms import CloseReason

                def allow(sender, e):         # chạy sau _closing: chỉ chặn khi chính người dùng bấm đóng
                    if e.CloseReason != CloseReason.UserClosing:
                        e.Cancel = False
                form.FormClosing += allow
                self._tray = Tray(lambda: self._cfg["lang"], self._show, self._exit)
            except Exception as e:            # noqa: BLE001
                self._log.warning("Không tạo được biểu tượng cạnh đồng hồ: %s", e)
        self._on_ui(build)

    def _listen(self, lock):
        """Mở app lần nữa khi đang chạy ẩn: hiện lại cửa sổ này."""
        while True:
            try:
                lock.accept()[0].close()
            except OSError:
                return
            try:
                self._show()
            except Exception as e:            # noqa: BLE001
                self._log.warning("Không hiện lại được cửa sổ: %s", e)


def _message(text):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, "AudioLink", 0x40)
    except Exception:                         # noqa: BLE001
        print(text)


PIP = "\npip install -r tools/requirements.txt"
MISSING = {
    "en": "A required library is missing (%s). Run:" + PIP,
    "vi": "Thiếu thư viện (%s). Hãy chạy:" + PIP,
    "zh": "缺少所需的库（%s）。请运行：" + PIP,
    "ja": "必要なライブラリがありません（%s）。次を実行してください:" + PIP,
}


def _saved_lang():
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read(INI, encoding="utf-8-sig")
    except (configparser.Error, OSError, UnicodeError):
        pass
    return cp.get("DEFAULT", "language", fallback="en")


def _set_icon(hwnd):
    """Gắn logo cho cửa sổ và thanh tác vụ (nếu không, Windows lấy icon của Python)."""
    import ctypes
    u = ctypes.WinDLL("user32")
    u.LoadImageW.restype = ctypes.c_void_p
    u.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint,
                             ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    u.SendMessageW.restype = ctypes.c_void_p
    u.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    for which, cx, cy in ((0, 49, 50), (1, 11, 12)):      # nhỏ, lớn: cỡ do Windows chọn theo DPI
        icon = u.LoadImageW(None, ICON, 1, u.GetSystemMetrics(cx), u.GetSystemMetrics(cy), 0x10)
        if icon:
            u.SendMessageW(hwnd, 0x80, which, icon)       # WM_SETICON


def _wake():
    """Bản mở sau: nhường quyền lên trước cho bản đang chạy rồi gõ cửa."""
    try:
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
    except Exception:                         # noqa: BLE001
        pass
    try:
        socket.create_connection(("127.0.0.1", LOCK_PORT), 2).close()
    except OSError:
        pass


def _probe_window(api, path):
    """tools/build.py: thử nút X, Alt+F4, mở lại và Exit trên Windows thật."""
    guard = threading.Timer(60, lambda: os._exit(3))      # treo thì tự thoát
    guard.daemon = True
    guard.start()
    form, steps = api._window.native, []

    def state(name, want):
        for _ in range(50):
            if bool(form.Visible) == want:
                break
            time.sleep(0.1)
        steps.append("%s=%s" % (name, "ok" if bool(form.Visible) == want else "SAI"))
    try:
        time.sleep(3)
        steps.append("tray=%s" % ("ok" if api._tray else "SAI"))
        api.close(); state("nut-X-an", False)
        _wake(); state("mo-lai-hien", True)
        api._on_ui(form.Close); state("Alt-F4-an", False)
        api._show(); state("hien", True)
        import proc_capture
        c = proc_capture.ProcessCapture(os.getpid(), "all", lambda x: None, others=True)
        c.start()
        c.join(2)                             # máy build không có loa nên chỉ xem Windows có cho mở không
        steps.append("thu-tat-ca=%s" % ("ok" if c.is_alive() else "khong(%s)" % c.error))
        c.stop_flag.set()
        try:
            steps.append("do-loa=%r" % (proc_capture.loudest_output(),))
        except Exception as e:                # noqa: BLE001
            steps.append("do-loa=khong(%r)" % e)
        if msstore.PACKAGED:                    # tools/msix.py: đang chạy như bản cài từ Store
            steps.append("ghi=%s" % ("ok" if os.path.exists(INI) or not api._save() and os.path.exists(INI) else "SAI"))
            try:
                on, off = msstore.set_autostart(True), msstore.set_autostart(False)
                steps.append("mo-cung-windows=%s/%s tu-mo=%s" % (on, off, msstore.opened_by_windows()))
            except Exception as e:            # noqa: BLE001
                steps.append("mo-cung-windows=SAI(%r)" % e)
        with updater.open_url("https://github.com/robots.txt") as r:
            steps.append("mang=%s" % ("ok" if r.status == 200 else "SAI"))
    except BaseException:                     # noqa: BLE001
        import traceback
        steps.append("SAI\n" + traceback.format_exc())
    with open(path, "w", encoding="utf-8") as f:
        f.write(" ".join(steps))
    api._exit()


def _look(form, save):
    """→ số màu khác nhau thấy trên màn hình ở chỗ cửa sổ (cửa sổ xám trống chỉ có một, hai màu), -1 nếu không chụp được"""
    try:
        import clr
        clr.AddReference("System.Drawing")
        from System.Drawing import Bitmap, Graphics
        b = form.Bounds
        shot = Bitmap(b.Width, b.Height)
        Graphics.FromImage(shot).CopyFromScreen(b.X, b.Y, 0, 0, shot.Size)
        shot.Save(save)
        return len({shot.GetPixel(x, y).ToArgb() for x in range(4, b.Width - 4, 4) for y in range(4, b.Height - 4, 4)})
    except Exception:                         # noqa: BLE001
        return -1


def _probe_quiet(api, path):
    """tools/build.py: chạy ẩn như lúc mở cùng Windows, mở cửa sổ lên rồi nhìn xem bên trong có gì không."""
    guard = threading.Timer(90, lambda: os._exit(3))
    guard.daemon = True
    guard.start()
    steps = []

    def drawn(name):
        form = api._window.native
        ok = api._drawn.wait(15)
        time.sleep(1.5)
        n = _look(form, os.path.join(os.path.dirname(os.path.abspath(path)), "window-%s.png" % name))
        steps.append("%s=%s(%d mau)" % (name, "ok" if ok and form.Visible and (n >= 8 or n < 0) else "SAI", n))
    try:
        for _ in range(60):
            if api._mini is not None and api._mini.added:
                break
            time.sleep(0.25)
        steps.append("khay=%s" % ("ok" if api._mini is not None and api._mini.added and api._window is None else "SAI"))
        time.sleep(2)
        api._show()
        for _ in range(80):
            if api._window is not None and api._window.native is not None and api._tray is not None:
                break
            time.sleep(0.25)
        drawn("mo-tu-khay")
        api.close()
        time.sleep(4)
        api._show()
        drawn("mo-lai")
    except BaseException:                     # noqa: BLE001
        import traceback
        steps.append("SAI\n" + traceback.format_exc())
    with open(path, "w", encoding="utf-8") as f:
        f.write(" ".join(steps))
    api._exit()


def _selftest(path):
    """tools/build.py gọi sau khi đóng gói: file exe có đủ thư viện và giao diện không."""
    try:
        import ctypes
        import comtypes                       # noqa: F401
        import proc_capture as P
        from pycaw.pycaw import AudioUtilities  # noqa: F401
        from webview.guilib import initialize
        initialize()
        assert A.pyaudio is not None, "PyAudioWPatch"
        assert os.path.exists(HTML) and os.path.exists(ICON), "ui.html / audiolink.ico"
        assert ctypes.sizeof(P.PROCESSENTRY32W) == 568, "PROCESSENTRY32W"
        text = "OK"
    except BaseException:                     # noqa: BLE001
        import traceback
        text = traceback.format_exc()
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def main():
    for out in (sys.stdout, sys.stderr):      # Windows thường không in được tiếng Việt ra đây
        if out is not None:
            out.reconfigure(errors="replace")
    if "--selftest" in sys.argv:
        _selftest(sys.argv[-1])
        return
    try:
        import webview
        if A.pyaudio is None:
            raise ImportError("PyAudioWPatch")
    except ImportError as e:
        _message(MISSING.get(_saved_lang(), MISSING["en"]) % e)
        return
    with open(HTML, encoding="utf-8") as f:
        html = f.read()
    auto = "--autostart" in sys.argv
    if msstore.PACKAGED:
        try:
            auto = msstore.opened_by_windows()
        except Exception:                     # noqa: BLE001 — không biết thì cứ mở cửa sổ
            pass
    probe = sys.argv[-1] if "--selftest-window" in sys.argv else None
    lock = A.single_instance(LOCK_PORT)       # không mở trùng 2 cửa sổ
    if lock is None:
        if not auto:
            _wake()
        return
    try:
        import ctypes
        if not msstore.PACKAGED:                # trong gói thì Windows đã biết app là ai
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:                         # noqa: BLE001
        pass
    api = Api()
    check = sys.argv[-1] if "--selftest-quiet" in sys.argv else None
    api._quiet = bool(check or "--tray" in sys.argv or auto and api._cfg["boot"] != "1")
    if api._quiet:
        api._mini = minitray.MiniTray("AudioLink", ICON, lambda: list(zip(TRAY.get(api._cfg["lang"], TRAY["en"]), (api._show, api._exit))))
    threading.Thread(target=api._listen, args=(lock,), daemon=True).start()
    if check:
        threading.Thread(target=_probe_quiet, args=(api, check), daemon=True).start()
    if api._quiet:
        answer = api._mini.run()
        api._mini = None
        if answer == "exit":
            api._stop()
            return
    win = api._window = webview.create_window(
        "AudioLink", html=html, js_api=api, width=WIN_W, height=WIN_H, resizable=False,
        background_color="#202020", frameless=True, easy_drag=False,
    )

    def on_shown():
        try:
            import ctypes
            h = ctypes.c_void_p(win.native.Handle.ToInt64())
            v = ctypes.c_int(2)               # bo góc kiểu Windows 11
            ctypes.windll.dwmapi.DwmSetWindowAttribute(h, 33, ctypes.byref(v), 4)
            _set_icon(h)
        except Exception as e:                # noqa: BLE001
            api._log.warning("Không gắn được logo: %s", e)
        try:
            api._attach()
        except Exception as e:                # noqa: BLE001
            api._log.warning("Không gắn được khay hệ thống: %s", e)
        threading.Thread(target=api._redraw, args=(15,), daemon=True).start()
        if "--selftest-update" in sys.argv:   # tools/build.py: thử cài đè rồi tự mở lại
            threading.Timer(3, lambda: api._up.install(sys.argv[-1])).start()
        if probe:
            threading.Thread(target=_probe_window, args=(api, probe), daemon=True).start()

    win.events.shown += on_shown
    win.events.closing += api._closing
    webview.start()
    api._stop()


if __name__ == "__main__":
    main()
