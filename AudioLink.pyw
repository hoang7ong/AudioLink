# -*- coding: utf-8 -*-
"""
AudioLink.pyw — cửa sổ app. Giao diện: ui.html · âm thanh: audiolink.py ·
tìm và ghép máy: link.py · thu theo ứng dụng: proc_capture.py
"""

import configparser
import os
import socket
import sys
import threading

import audiolink as A
import link as L

APP_DIR = A._app_dir()                       # nơi lưu cấu hình, máy đã ghép, nhật ký
INI = os.path.join(APP_DIR, "audiolink.ini")
PAIRED = os.path.join(APP_DIR, "may-da-ghep.json")
HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
HTML = os.path.join(HERE, "ui.html")
ICON = os.path.join(HERE, "audiolink.ico")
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
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
        return True
    except (ImportError, OSError):
        return False


def set_autostart(on):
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
    "loop": ("sender", "loopback_device_name", ""), "mic": ("sender", "mic_device_name", "Maonocaster"),
    "source": ("sender", "audio_source", "all"), "apps": ("sender", "app_list", ""),
    "out": ("receiver", "output_device_name", "CABLE Input"), "margin": ("receiver", "jitter_margin_ms", "2"),
}
NEEDS_RESTART = {"sender": ("loop", "mic", "source"), "receiver": ("out", "margin")}


class Api:
    """Các hàm giao diện gọi được. Thuộc tính bắt đầu bằng _ thì không lộ ra."""

    def __init__(self, **link_kw):
        self._window = None
        self._log = A.setup_logging("audiolink_app")
        self._thread = None
        self._lock = threading.RLock()
        self._devices = None
        self._ask = None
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

    # ---- cấu hình ----
    def _load(self):
        cp = configparser.ConfigParser(interpolation=None)
        try:
            cp.read(INI, encoding="utf-8-sig")
        except (configparser.Error, OSError, UnicodeError):
            pass
        c = {k: cp.get(s, n, fallback=d) if s == "DEFAULT" or cp.has_section(s) else d
             for k, (s, n, d) in FIELDS.items()}
        try:
            c["margin"] = float(c["margin"])
        except ValueError:
            c["margin"] = 2.0
        return c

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
        if self._devices is None and A.pyaudio is not None:
            p = A.pyaudio.PyAudio()
            try:
                devs = [d for d in A.wasapi_devices(p)[1]
                        if not d.get("isLoopbackDevice") and "[loopback]" not in d["name"].lower()]
            finally:
                p.terminate()
            self._devices = {"outs": [d["name"] for d in devs if d["maxOutputChannels"] > 0],
                             "ins": [d["name"] for d in devs if d["maxInputChannels"] > 0]}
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
            self._cfg.update({k: cfg[k] for k in FIELDS if k in cfg and k != "role"})
            self._save()
            A.APP_LIST = self._cfg["apps"]
            if self._running() and any(old[k] != self._cfg[k] for k in NEEDS_RESTART[self._cfg["role"]]):
                self._stop()
                self._start()

    def set_role(self, role):
        if role in ("sender", "receiver"):
            self._cfg["role"] = role
            self._save()
            self._link.cmd("rejoin")          # đang nối thì máy kia đổi vai theo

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
                continue
            try:
                if p and p["ask"] and p["sid"] != asked:
                    asked = p["sid"]
                    w.restore()
                    w.on_top = True
                    w.on_top = False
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
        A.OUTPUT_DEVICE_NAME, A.JITTER_MARGIN_MS = c["out"] or "CABLE Input", float(c["margin"])
        A.LISTEN_PORT = A.UDP_PORT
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
        A.STOP_EVENT.set()
        self._window.destroy()


def _message(text):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, "AudioLink", 0x40)
    except Exception:                         # noqa: BLE001
        print(text)


MISSING = {
    "en": "A required library is missing (%s).\nOpen AudioLink.bat to install it.",
    "vi": "Thiếu thư viện (%s).\nHãy mở app bằng AudioLink.bat để tự cài.",
    "zh": "缺少所需的库（%s）。\n请通过 AudioLink.bat 启动以自动安装。",
    "ja": "必要なライブラリがありません（%s）。\nAudioLink.bat から起動すると自動でインストールされます。",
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


def _make_shortcut(log):
    """File .bat/.pyw không đổi được icon, nên tạo lối tắt mang logo ngay cạnh app."""
    try:
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        shell = comtypes.client.CreateObject("WScript.Shell")
        from comtypes.gen import IWshRuntimeLibrary
        s = shell.CreateShortcut(os.path.join(HERE, "AudioLink.lnk")).QueryInterface(IWshRuntimeLibrary.IWshShortcut)
        s.TargetPath = sys.executable
        s.Arguments = '"%s"' % os.path.abspath(__file__)
        s.WorkingDirectory = HERE
        s.IconLocation = ICON + ",0"
        s.Save()
    except Exception as e:                    # noqa: BLE001
        log.warning("Không tạo được lối tắt: %s", e)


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
    lock = A.single_instance(50558)           # không mở trùng 2 cửa sổ
    if lock is None:
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:                         # noqa: BLE001
        pass
    api = Api()
    win = api._window = webview.create_window(
        "AudioLink", html=html, js_api=api, width=WIN_W, height=WIN_H, resizable=False,
        background_color="#202020", frameless=True, easy_drag=False,
        minimized="--autostart" in sys.argv,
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
        if not getattr(sys, "frozen", False):
            threading.Thread(target=_make_shortcut, args=(api._log,), daemon=True).start()

    win.events.shown += on_shown
    webview.start()
    A.STOP_EVENT.set()


if __name__ == "__main__":
    main()
