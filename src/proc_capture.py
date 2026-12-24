# -*- coding: utf-8 -*-
"""
proc_capture.py — thu tiếng theo TỪNG ỨNG DỤNG, hoặc mọi ứng dụng cùng lúc (WASAPI Process Loopback).

Chỉ dùng API công khai của Windows: không đọc bộ nhớ, không chèn mã vào game.
Danh sách nhớ theo TÊN EXE; app tắt/mở lại thì tự thu lại.
Khi lỗi: KHÔNG chuyển sang gửi tất cả (sẽ lộ tiếng Discord), mà báo lỗi ra màn hình.
"""

import ctypes
import sys
import threading
import time
import uuid
from ctypes import POINTER, byref, c_long, c_ubyte, c_uint32, c_uint64, c_ulong, c_ushort, c_void_p, c_wchar_p

import numpy as np

_FT = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
RATE, CH = 48000, 2


class CaptureError(Exception):
    pass


# ---------------------------------------------------------------- tiến trình

class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", c_uint32), ("cntUsage", c_uint32), ("pid", c_uint32),
                ("heap", c_void_p), ("module", c_uint32), ("threads", c_uint32),
                ("ppid", c_uint32), ("prio", ctypes.c_int32), ("flags", c_uint32),
                ("exe", ctypes.c_wchar * 260)]


_k32 = None


def _kernel32():
    global _k32
    if _k32 is None:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateToolhelp32Snapshot.restype = c_void_p
        k.CreateToolhelp32Snapshot.argtypes = [c_uint32, c_uint32]
        for f in (k.Process32FirstW, k.Process32NextW):
            f.argtypes = [c_void_p, POINTER(PROCESSENTRY32W)]
        k.CloseHandle.argtypes = [c_void_p]
        k.CreateEventW.restype = c_void_p
        k.CreateEventW.argtypes = [c_void_p, ctypes.c_int, ctypes.c_int, c_wchar_p]
        k.WaitForSingleObject.restype = c_uint32
        k.WaitForSingleObject.argtypes = [c_void_p, c_uint32]
        _k32 = k
    return _k32


def list_processes():
    """[(pid, ppid, tên exe chữ thường), ...]"""
    k = _kernel32()
    snap = k.CreateToolhelp32Snapshot(0x2, 0)
    if not snap or snap == c_void_p(-1).value:
        return []
    out = []
    try:
        e = PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(e)
        ok = k.Process32FirstW(snap, byref(e))
        while ok:
            out.append((e.pid, e.ppid, e.exe.lower()))
            ok = k.Process32NextW(snap, byref(e))
    finally:
        k.CloseHandle(snap)
    return out


def root_pids(procs, names):
    """PID gốc của mỗi app. Chrome có hàng chục tiến trình con: chỉ lấy tiến trình
    ngoài cùng, vì Windows thu luôn cả cây con (tránh cộng đôi tiếng)."""
    want = {pid: (ppid, exe) for pid, ppid, exe in procs if exe in names}
    return {pid: exe for pid, (ppid, exe) in want.items() if ppid not in want}


def list_audio_apps():
    """Tên exe đang mở phiên âm thanh, để hiện trong ô chọn.
    Chỉ lấy số PID từ Windows Audio rồi tra tên trong danh sách tiến trình của hệ thống, KHÔNG mở
    tiến trình nào (thuộc tính .Process của pycaw thì có mở, kể cả game, nên không dùng)."""
    try:
        import comtypes
        comtypes.CoInitialize()      # pywebview gọi mỗi hàm ở một luồng mới
        from pycaw.pycaw import AudioUtilities
        pids = {int(s.ProcessId or 0) for s in AudioUtilities.GetAllSessions()}
        names = {exe for pid, _, exe in list_processes() if pid and pid in pids}
        return sorted(names - {"audiolink.exe", "pythonw.exe", "python.exe", "[system process]", "system"})
    except Exception:                # noqa: BLE001
        return []


def list_devices():
    """Loa và micro đang bật, hỏi thẳng Windows."""
    import comtypes
    comtypes.CoInitialize()
    from pycaw.pycaw import AudioUtilities
    out = {"outs": [], "ins": []}
    for d in AudioUtilities.GetAllDevices():
        if getattr(d.state, "value", d.state) == 1 and d.FriendlyName:      # 1 = đang bật
            out["ins" if d.id.startswith("{0.0.1.") else "outs"].append(d.FriendlyName)
    return out


def loudest_output():
    """→ (tên loa đang phát to nhất, mức 0 đến 1), ("", 0) nếu mọi loa đều im"""
    import comtypes
    from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
    try:
        comtypes.CoInitialize()
    except OSError:                  # luồng này đã khởi tạo COM theo kiểu khác, vẫn dùng được
        pass
    best = ("", 0.0)
    for d in AudioUtilities.GetAllDevices():
        if getattr(d.state, "value", d.state) == 1 and d.FriendlyName and not d.id.startswith("{0.0.1."):
            meter = d._dev.Activate(IAudioMeterInformation._iid_, comtypes.CLSCTX_ALL, None)
            peak = float(meter.QueryInterface(IAudioMeterInformation).GetPeakValue())
            if peak > best[1]:
                best = (d.FriendlyName, peak)
    return best


def available():
    try:
        return sys.getwindowsversion().build >= 19041
    except Exception:
        return False


# ---------------------------------------------------------------- COM tối thiểu

class GUID(ctypes.Structure):
    _fields_ = [("d1", c_uint32), ("d2", c_ushort), ("d3", c_ushort), ("d4", c_ubyte * 8)]


def _guid(s):
    return GUID.from_buffer_copy(uuid.UUID(s).bytes_le)


IID_IUnknown = _guid("00000000-0000-0000-C000-000000000046")
IID_IAgileObject = _guid("94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90")
IID_Handler = _guid("41D949AB-9862-444A-80F6-C261334DA5EB")
IID_IAudioClient = _guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2")
IID_IAudioCaptureClient = _guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317")


class ACTIVATION_PARAMS(ctypes.Structure):
    _fields_ = [("type", c_uint32), ("pid", c_uint32), ("mode", c_uint32)]


class PROPVARIANT_BLOB(ctypes.Structure):
    _fields_ = [("vt", c_ushort), ("r1", c_ushort), ("r2", c_ushort), ("r3", c_ushort),
                ("cb", c_uint32), ("data", c_void_p)]


class WAVEFORMATEX(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("tag", c_ushort), ("ch", c_ushort), ("rate", c_uint32), ("bps", c_uint32),
                ("align", c_ushort), ("bits", c_ushort), ("cb", c_ushort)]


def _call(ptr, idx, argtypes, *args):
    """Gọi hàm thứ idx trong bảng hàm của một đối tượng COM."""
    vt = ctypes.cast(ptr, POINTER(POINTER(c_void_p)))[0]
    return _FT(c_long, c_void_p, *argtypes)(vt[idx])(ptr, *args)


def _ok(hr, what):
    if hr < 0:
        raise CaptureError("%s 0x%08X" % (what, hr & 0xFFFFFFFF))


def _release(ptr):
    if ptr:
        _call(ptr, 2, ())


class _Handler:
    """IActivateAudioInterfaceCompletionHandler + IAgileObject viết bằng ctypes."""
    _alive = []       # giữ tham chiếu: Windows còn có thể gọi sau khi hàm Python đã thoát

    def __init__(self):
        self.done = threading.Event()
        known = [bytes(g) for g in (IID_IUnknown, IID_IAgileObject, IID_Handler)]

        def qi(this, riid, out):
            if ctypes.string_at(riid, 16) in known:
                out[0] = this
                return 0
            out[0] = None
            return -2147467262          # E_NOINTERFACE

        def completed(this, op):
            self.done.set()
            return 0

        self._fns = (_FT(c_long, c_void_p, c_void_p, POINTER(c_void_p))(qi),
                     _FT(c_ulong, c_void_p)(lambda this: 2),
                     _FT(c_ulong, c_void_p)(lambda this: 1),
                     _FT(c_long, c_void_p, c_void_p)(completed))
        self._vt = (c_void_p * 4)(*[ctypes.cast(f, c_void_p).value for f in self._fns])
        self._obj = c_void_p(ctypes.addressof(self._vt))
        self.ptr = ctypes.addressof(self._obj)
        _Handler._alive.append(self)
        del _Handler._alive[:-64]


def _activate(pid, others=False):
    # process loopback: 0 là chỉ tiến trình này và con của nó, 1 là mọi tiến trình TRỪ chúng
    params = ACTIVATION_PARAMS(1, pid, int(others))
    pv = PROPVARIANT_BLOB(65, 0, 0, 0, ctypes.sizeof(params), ctypes.addressof(params))
    fn = ctypes.WinDLL("mmdevapi").ActivateAudioInterfaceAsync
    fn.restype = c_long
    fn.argtypes = [c_wchar_p, c_void_p, c_void_p, c_void_p, POINTER(c_void_p)]
    h, op = _Handler(), c_void_p()
    h.keep = (params, pv)
    _ok(fn("VAD\\Process_Loopback", byref(IID_IAudioClient), byref(pv), h.ptr, byref(op)),
        "ActivateAudioInterfaceAsync")
    try:
        if not h.done.wait(5):
            raise CaptureError("timeout")
        res, client = c_long(), c_void_p()
        _ok(_call(op, 3, (POINTER(c_long), POINTER(c_void_p)), byref(res), byref(client)),
            "GetActivateResult")
        _ok(res.value, "Activate")
        return client
    finally:
        _release(op)


class ProcessCapture(threading.Thread):
    """Thu một app (kèm tiến trình con) → gọi push(float32 [n, 2]) ở 48 kHz. others: thu mọi app khác, trừ nó."""

    def __init__(self, pid, name, push, boost=None, others=False):
        super().__init__(daemon=True)
        self.others = others
        self.pid, self.name_, self.push, self.boost = pid, name, push, boost
        self.stop_flag = threading.Event()
        self.error = None

    def run(self):
        try:
            ctypes.WinDLL("ole32").CoInitializeEx(None, 0)
            if self.boost:
                self.boost()
            self._loop()
        except Exception as e:      # noqa: BLE001
            self.error = str(e) or repr(e)

    def _loop(self):
        k = _kernel32()
        client = cap = ev = None
        try:
            client = _activate(self.pid, self.others)
            fmt = WAVEFORMATEX(3, CH, RATE, RATE * CH * 4, CH * 4, 32, 0)
            # LOOPBACK | EVENTCALLBACK | AUTOCONVERTPCM
            _ok(_call(client, 3, (c_uint32, c_uint32, ctypes.c_int64, ctypes.c_int64, c_void_p, c_void_p),
                      0, 0x00020000 | 0x00040000 | 0x80000000, 200000, 0, byref(fmt), None), "Initialize")
            ev = k.CreateEventW(None, 0, 0, None)
            _ok(_call(client, 13, (c_void_p,), ev), "SetEventHandle")
            cap = c_void_p()
            _ok(_call(client, 14, (c_void_p, POINTER(c_void_p)), byref(IID_IAudioCaptureClient), byref(cap)),
                "GetService")
            _ok(_call(client, 10, ()), "Start")
            data, n, flags = c_void_p(), c_uint32(), c_uint32()
            while not self.stop_flag.is_set():
                k.WaitForSingleObject(ev, 200)
                while not self.stop_flag.is_set():
                    _ok(_call(cap, 5, (POINTER(c_uint32),), byref(n)), "GetNextPacketSize")
                    if not n.value:
                        break
                    _ok(_call(cap, 3, (POINTER(c_void_p), POINTER(c_uint32), POINTER(c_uint32), c_void_p, c_void_p),
                              byref(data), byref(n), byref(flags), None, None), "GetBuffer")
                    frames = n.value
                    if frames:
                        if flags.value & 2 or not data.value:       # AUDCLNT_BUFFERFLAGS_SILENT
                            x = np.zeros((frames, CH), np.float32)
                        else:
                            x = np.frombuffer(ctypes.string_at(data, frames * CH * 4), np.float32).reshape(-1, CH)
                    _ok(_call(cap, 4, (c_uint32,), frames), "ReleaseBuffer")
                    if frames:
                        self.push(x)
            _call(client, 11, ())
        finally:
            _release(cap)
            _release(client)
            if ev:
                k.CloseHandle(ev)


class AppCaptures:
    """Theo dõi các app được chọn, tự mở/đóng luồng thu. Mỗi app gửi đi bằng một luồng riêng."""
    SCAN_S = 3.0

    def __init__(self, get_names, ids, make_push, log, boost=None):
        self.get_names, self.ids, self.make_push, self.log, self.boost = get_names, ids, make_push, log, boost
        self.caps = {}               # pid → (ProcessCapture, số luồng)
        self.retry = {}              # pid → thời điểm được thử lại
        self.error = ""
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._watch, daemon=True)

    def start(self):
        if not available():
            self.error = ["e_nofilter", ""]
            return
        self._t.start()

    def stop(self):
        self._stop.set()
        if self._t.is_alive():
            self._t.join(3)
        caps = [c for c, _ in self.caps.values()]
        for c in caps:
            c.stop_flag.set()
        for c in caps:
            c.join(1)
        self.caps = {}

    def _watch(self):
        while not self._stop.is_set():
            try:
                self.scan()
            except Exception as e:      # noqa: BLE001
                self.error = ["e_applist", str(e)]
            self._stop.wait(self.SCAN_S)

    def scan(self):
        names = set(self.get_names())
        roots = root_pids(list_processes(), names) if names else {}
        now, err = time.monotonic(), ""
        for pid, (c, _) in list(self.caps.items()):
            if c.error:
                self.log.warning("Thu %s (PID %d) lỗi: %s", c.name_, pid, c.error)
                self.retry[pid] = (now + 15, ["e_app", "%s (%s)" % (c.name_, c.error)])
            if pid not in roots or not c.is_alive():
                c.stop_flag.set()
                c.join(1)            # chờ dừng hẳn rồi mới dùng lại số luồng của nó
                del self.caps[pid]
        self.retry = {p: v for p, v in self.retry.items() if p in roots}
        for pid, exe in roots.items():
            if pid in self.caps:
                continue
            if pid in self.retry:
                err = self.retry[pid][1]
                if now < self.retry[pid][0]:
                    continue
            used = {sid for _, sid in self.caps.values()}
            sid = next((i for i in self.ids if i not in used), None)
            if sid is None:
                break
            c = ProcessCapture(pid, exe, self.make_push(sid), self.boost)
            self.caps[pid] = (c, sid)
            c.start()
            self.log.info("Thu riêng %s (PID %d), luồng %d", exe, pid, sid)
        self.error = err
