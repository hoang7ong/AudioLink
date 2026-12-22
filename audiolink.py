# -*- coding: utf-8 -*-
"""
audiolink.py — phần âm thanh của AudioLink (mở app bằng AudioLink.bat).

Máy A: thu tiếng máy hoặc từng app + micro, trộn, gửi PCM 48 kHz stereo 16-bit qua LAN.
Máy B: nhận, phát vào CABLE cho OBS. Hai máy tìm và ghép nhau ở link.py.
"""

# ============================================================================
# CẤU HÌNH — sửa ở đây hoặc trong audiolink.ini
# ============================================================================

# --- VAI mặc định khi không truyền tham số dòng lệnh ---
ROLE = ""                        # "sender" | "receiver" | "" (bắt buộc chọn)

# --- MẠNG ---
RECEIVER_IP = "192.168.1.50"     # [sender] IP Máy B. Lấy bằng: ipconfig trên Máy B
UDP_PORT = 50555                 # Phải giống nhau hai máy
LISTEN_PORT = 50555              # [receiver] = UDP_PORT
ALLOWED_SENDER_IP = ""           # [receiver] "" = nhận từ mọi máy; nên điền IP Máy A

# --- ÂM LƯỢNG (hệ số nhân; 0.71 = -3dB, 1.41 = +3dB) ---
GAME_VOLUME = 1.0                # [sender]
MIC_VOLUME = 1.0                 # [sender]
OUTPUT_GAIN = 1.0                # [receiver]

# --- THIẾT BỊ (chép MỘT PHẦN tên; xem: python audiolink.py devices) ---
MIC_ENABLED = True               # [sender] False = chỉ gửi tiếng máy
MIC_DEVICE_NAME = "Maonocaster"  # [sender] "" = mic mặc định
MIC_CHANNEL = "auto"             # [sender] auto|left|right|stereo
LOOPBACK_DEVICE_NAME = ""        # [sender] "" = loa mặc định; ghim "Maono" nếu đã lắp card rời

# --- NGUỒN TIẾNG MÁY ---
# "all"    = gửi TẤT CẢ tiếng ra loa/tai nghe (mặc định, đã test kỹ).
# "custom" = chỉ gửi tiếng các app trong APP_LIST (vd cs2.exe, chrome.exe), bỏ Discord.
#            Nhớ theo TÊN EXE: tắt/mở lại app hay khởi động lại máy vẫn tự gửi.
#            Cần Windows 11; lỗi/không hỗ trợ → tự quay về "all" (không mất tiếng).
AUDIO_SOURCE = "all"
APP_LIST = ""                    # danh sách exe, cách nhau bằng dấu phẩy. Vd: "cs2.exe, chrome.exe"
OUTPUT_DEVICE_NAME = "CABLE Input"  # [receiver] nơi OBS đọc tiếng ra

# --- CẤU HÌNH TRỄ (đây là phần quyết định độ trễ) ---
# DEVICE_BLOCK_FRAMES: số khung mỗi lần card xử lý. 240 = 5 ms (thấp, mặc định an toàn),
#   480 = 10 ms (chắc hơn nếu CPU bận/giật). Dưới 240 hiếm khi ổn ở chế độ chia sẻ.
DEVICE_BLOCK_FRAMES = 240
# JITTER_MARGIN_MS: đệm dự phòng ở Máy B. Mạng dây: 2.0. Wi-Fi: 8-15.
JITTER_MARGIN_MS = 2.0
GAME_BUFFER_MARGIN_MS = 2.0      # [sender] đệm tiếng game khớp đồng hồ với mic
# EXCLUSIVE_OUTPUT: Máy B mở CABLE ở chế độ độc quyền (bỏ qua mixer Windows) → trễ
#   thấp hơn vài ms, giống cách Voicemeeter/ASIO làm. Chỉ bật nếu CABLE đang để 48000 Hz.
#   Nếu bật mà lỗi "device unavailable", đặt lại False.
EXCLUSIVE_OUTPUT = False

# --- CHẤT LƯỢNG ---
LIMITER_CEILING_DB = -1.0        # [sender] trần chống vỡ tiếng
LIMITER_RELEASE_MS = 200         # [sender]
DITHER = True                    # [sender] dither TPDF khi hạ 16-bit
ADAPTIVE_MARGIN = True           # [receiver] tự tăng đệm khi rách, hạ lại sau 5 phút êm
MAX_MARGIN_MS = 30.0             # [receiver]
CONCEAL_MAX_PACKETS = 3          # [receiver] che tối đa ngần này gói mất liền nhau

# --- HỆ THỐNG ---
# Ưu tiên tiến trình. Máy A (chơi game): để "normal" cho KHÔNG tranh CPU của game —
# tiếng vẫn mượt nhờ MMCSS "Pro Audio" đăng ký riêng cho luồng âm thanh.
# Máy B (chỉ stream): có thể để "above_normal". App tự chọn theo vai nếu để "auto".
PROCESS_PRIORITY = "auto"        # auto|normal|above_normal|high
STATS_EVERY_S = 2.0

# ============================================================================
# HẾT PHẦN CẤU HÌNH
# ============================================================================

import hashlib
import hmac
import json
import logging
import logging.handlers
import math
import os
import random
import select
import socket
import struct
import sys
import threading
import time

import numpy as np


def _app_dir():
    if getattr(sys, "frozen", False):      # bản cài: Program Files không ghi được
        d = os.path.join(os.environ.get("LOCALAPPDATA", os.path.dirname(sys.executable)), "AudioLink")
        os.makedirs(d, exist_ok=True)
        return d
    return os.path.dirname(os.path.abspath(__file__))


def _load_ini(role):
    """audiolink.ini ghi đè cấu hình. Đọc [DEFAULT] trước rồi [role] (role thắng)."""
    import configparser
    path = os.path.join(_app_dir(), "audiolink.ini")
    if not os.path.exists(path):
        return
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read(path, encoding="utf-8-sig")
    except Exception:
        return
    g = globals()
    secs = []
    if cp.defaults():
        secs.append(cp.defaults())
    if role and cp.has_section(role):
        secs.append(cp[role])
    for sec in secs:
        for key in sec:
            name = key.upper()
            if name not in g:
                continue
            cur = g[name]; raw = str(sec[key]).strip()
            try:
                if isinstance(cur, bool):
                    g[name] = raw.lower() in ("1", "true", "yes", "on", "có", "co")
                elif isinstance(cur, int):
                    g[name] = int(float(raw))
                elif isinstance(cur, float):
                    g[name] = float(raw)
                else:
                    g[name] = raw
            except ValueError:
                pass


STREAM_RATE = 48000
STREAM_CHANNELS = 2
PACKET_FRAMES = 120                    # 2.5 ms → 496 byte: trễ thấp, vẫn < MTU
HEADER = struct.Struct("<4sIIHH")
MAGIC = b"ALK2"
LINK_KEY = b""                         # khoá của lần nối này (link.py cấp). Trống = không gửi, không nhận
TAG = 8                                # mỗi gói kèm 8 byte chữ ký


def sign(data):
    return hashlib.blake2b(data, key=LINK_KEY, digest_size=TAG).digest()


def signed_ok(data):
    """Gói có đúng là từ máy đã ghép không."""
    return bool(LINK_KEY) and len(data) > TAG and hmac.compare_digest(data[-TAG:], sign(data[:-TAG]))


HELLO = b"ALKH"                        # Máy A → B mỗi giây: tên máy, nguồn tiếng, mic
REPLY = b"ALKR"                        # Máy B → A: tên máy, thiết bị phát
PEER_TIMEOUT_S = 3.5


def _peer_msg(raw):
    """Đọc JSON tên máy/thiết bị từ máy kia; chỉ nhận chuỗi ngắn."""
    d = json.loads(raw.decode("utf-8"))
    return {str(k)[:12]: str(v)[:120] for k, v in list(d.items())[:6]}
LOCK_PORT_SENDER = 50556
LOCK_PORT_RECEIVER = 50557
BASE_DIR = _app_dir()

try:
    import pyaudiowpatch as pyaudio
except ImportError:
    pyaudio = None


class Restart(Exception):
    """text: ghi nhật ký · key/arg: mã để giao diện dịch."""
    def __init__(self, text, key="e_audio", arg=""):
        super().__init__(text)
        self.ui = [key, arg]


# --- Móc cho GUI (không ảnh hưởng khi chạy dòng lệnh) ---
STOP_EVENT = threading.Event()   # GUI đặt để dừng engine
STATUS = {}                      # engine ghi số liệu vào đây cho GUI đọc


def _publish(**kw):
    STATUS.update(kw)


# ============================================================================
# LÕI DSP DÙNG CHUNG
# ============================================================================

class SincResampler:
    """Bộ đổi tần số lấy mẫu windowed-sinc đa pha, tỉ lệ thay đổi liên tục.

    Dùng cho 2 việc:
      1) Đổi 44.1k / 96k ... → 48k khi thiết bị không chạy sẵn 48k.
      2) Bù lệch xung nhịp giữa 2 card âm thanh (vài chục ppm) — nếu không bù,
         sau vài phút–vài giờ bộ đệm sẽ cạn hoặc tràn và gây tiếng "tách".
    48 tap Kaiser, nội suy giữa 256 pha: phẳng tới ~19 kHz, không làm
    bẹp tiếng / mất độ sáng như nội suy tuyến tính hay cubic.
    """
    TAPS = 48
    HALF = TAPS // 2
    PHASES = 256

    def __init__(self, channels, cutoff=0.92, beta=8.0):
        self.ch = channels
        half = self.HALF
        k = np.arange(-half + 1, half + 1)                 # vị trí mẫu so với floor(pos)
        frac = np.arange(self.PHASES + 1) / self.PHASES
        t = k[None, :] - frac[:, None]
        x = np.clip(1.0 - (t / half) ** 2, 0.0, None)
        win = np.i0(beta * np.sqrt(x)) / np.i0(beta)
        h = cutoff * np.sinc(cutoff * t) * win
        h /= h.sum(axis=1, keepdims=True)                  # mỗi pha có độ lợi DC = 1
        self.table = h.astype(np.float32)
        self.k = k
        self.reset()

    def reset(self):
        self.buf = np.zeros((self.HALF - 1, self.ch), np.float32)  # mẫu lịch sử
        self.pos = float(self.HALF - 1)

    def fill(self):
        """Số khung đầu vào đang chờ (tính từ vị trí đọc hiện tại)."""
        return len(self.buf) - self.pos

    def push(self, x):
        self.buf = np.concatenate((self.buf, x.astype(np.float32, copy=False)))

    def max_out(self, ratio):
        v = (len(self.buf) - self.HALF - self.pos) / ratio
        return max(0, math.ceil(v - 1e-9))

    def pull(self, n, ratio):
        p = self.pos + ratio * np.arange(n, dtype=np.float64)
        i = np.floor(p).astype(np.int64)
        ph = (p - i) * self.PHASES
        p0 = ph.astype(np.int64)
        a = (ph - p0).astype(np.float32)[:, None]
        w = self.table[p0] * (1.0 - a) + self.table[p0 + 1] * a      # (n, TAPS)
        seg = self.buf[i[:, None] + self.k[None, :]]                  # (n, TAPS, ch)
        y = np.einsum("nt,ntc->nc", w, seg, optimize=False)
        self.pos += n * ratio
        self._trim()
        return y.astype(np.float32, copy=False)

    def discard(self, frames):
        self.pos = min(self.pos + frames, float(len(self.buf)))
        self._trim()

    def _trim(self):
        drop = int(self.pos) - (self.HALF - 1)
        if drop > 0:
            self.buf = self.buf[drop:]
            self.pos -= drop


class ElasticBuffer:
    """Bộ đệm co giãn (jitter buffer) + bù lệch xung nhịp tự động.

    - push(): bên ghi (callback card thu / luồng mạng) đổ dữ liệu vào.
    - pull(n): bên đọc (callback card phát / luồng chính) lấy đúng n khung.

    Mức đệm "mượt" = số khung đang có + phần đã trôi qua kể từ lần ghi gần
    nhất (khử bậc thang gói 5 ms / chu kỳ card 10 ms, nên không bị dao động
    khi pha giữa 2 bên xoay dần). Bộ điều khiển PI giữ mức này đúng bằng
    "1 lần đọc + 1 lần ghi + biên an toàn" bằng cách chỉnh tốc độ đọc vài
    chục–vài trăm ppm (tai người không nghe ra). Nhờ vậy độ trễ luôn ở mức
    thấp nhất mà vẫn không cạn, kể cả khi chạy 8 tiếng hay 24/7.
    Khi cạn: fade-out → im lặng → đệm lại → fade-in 2 ms (không bụp).
    """
    KP = 100.0        # ppm cho mỗi ms sai lệch
    KI = 2.5          # ppm cho mỗi ms·giây tích lũy (tắt dần tới hạn, chu kỳ ~2 phút)
    MAX_PPM = 1000.0  # giới hạn bù (xung nhịp thật thường lệch < 200 ppm)
    EMA_S = 0.5       # hằng số thời gian làm mượt mức đệm (giây)

    def __init__(self, in_rate, out_rate, channels=2, margin_ms=3.0,
                 max_margin_ms=40.0, adaptive=True, clock=time.monotonic):
        self.in_rate = float(in_rate)
        self.out_rate = float(out_rate)
        self.ch = channels
        self.nominal = self.in_rate / self.out_rate
        self.rs = SincResampler(channels, cutoff=0.92 * min(1.0, 1.0 / self.nominal))
        self.lock = threading.Lock()
        self.clock = clock
        self.min_margin = margin_ms
        self.margin_ms = margin_ms
        self.max_margin = max_margin_ms
        self.adaptive = adaptive
        self.fade_n = max(16, int(out_rate * 0.002))
        self.ppm = 0.0
        self.integ = 0.0
        self.max_push = 0.0
        self.max_pull = 0.0
        self.underruns = 0
        self.overflows = 0
        self.last_underrun_t = clock()
        self._reset_locked()

    # ---- nội bộ -----------------------------------------------------------
    def _reset_locked(self):
        self.rs.reset()
        self.priming = True
        self.fade_in = False
        self.t_push = None
        self.fill_ema = None
        self.last = np.zeros(self.ch, np.float32)

    def _target(self):
        # đủ cho 1 lần đọc + 1 lần ghi + bộ lọc + biên an toàn (đơn vị: khung vào)
        return (self.rs.HALF + self.max_pull * self.nominal + self.max_push
                + self.margin_ms * self.in_rate / 1000.0)

    def _smooth_fill(self, now):
        fill = self.rs.fill()
        if self.t_push is not None:
            fill += min((now - self.t_push) * self.in_rate, self.max_push)
        return fill

    def _control(self, now, dt):
        s = self._smooth_fill(now)
        a = min(1.0, dt / self.EMA_S)
        self.fill_ema = s if self.fill_ema is None else self.fill_ema + (s - self.fill_ema) * a
        err_ms = (self.fill_ema - self._target()) * 1000.0 / self.in_rate
        raw = self.KP * err_ms + self.KI * self.integ
        # chống "windup": khi đã bão hòa cùng chiều thì không tích lũy thêm
        if abs(raw) < self.MAX_PPM or (raw > 0) != (err_ms > 0):
            lim = self.MAX_PPM / self.KI
            self.integ = max(-lim, min(lim, self.integ + err_ms * dt))
        self.ppm = max(-self.MAX_PPM, min(self.MAX_PPM, self.KP * err_ms + self.KI * self.integ))
        if self.adaptive and self.margin_ms > self.min_margin \
                and now - self.last_underrun_t > 300.0:  # 5 phút êm → hạ biên dần
            self.margin_ms = max(self.min_margin, self.margin_ms - 0.5)
            self.last_underrun_t = now

    # ---- API --------------------------------------------------------------
    def reset(self):
        with self.lock:
            self._reset_locked()

    def push(self, x):
        n = len(x)
        if n == 0:
            return
        with self.lock:
            self.max_push = max(float(n), self.max_push * 0.9999)
            self.rs.push(x)
            self.t_push = self.clock()
            fill = self.rs.fill()
            target = self._target()
            if not self.priming and fill > target + 0.04 * self.in_rate:  # dư > 40 ms: bỏ bớt
                self.rs.discard(fill - target)
                self.overflows += 1
                self.fill_ema = None
                self.fade_in = True

    def pull(self, n):
        out = np.zeros((n, self.ch), np.float32)
        with self.lock:
            now = self.clock()
            self.max_pull = max(float(n), self.max_pull * 0.9999)
            if self.priming:
                if self._smooth_fill(now) < self._target() or self.rs.fill() < self.rs.HALF + n * self.nominal:
                    return out
                # dữ liệu dồn trong lúc chờ (mở thiết bị, mạng vừa hết nghẽn) → bỏ phần
                # cũ, chỉ giữ đúng mức mục tiêu để bắt đầu ngay với độ trễ thấp nhất
                excess = self.rs.fill() - self._target()
                if excess > 0:
                    self.rs.discard(excess)
                self.priming = False
                self.fade_in = True
            ratio = self.nominal * (1.0 + self.ppm * 1e-6)
            m = self.rs.max_out(ratio)
            if m >= n:
                y = self.rs.pull(n, ratio)
                if self.fade_in:
                    f = min(self.fade_n, n)
                    y[:f] *= np.linspace(0.0, 1.0, f, dtype=np.float32)[:, None]
                    self.fade_in = False
                self.last = y[-1].copy()
                self._control(now, n / self.out_rate)
                return y
            # ---- cạn dữ liệu: fade-out phần còn lại rồi im lặng, đệm lại ----
            if m > 0:
                y = self.rs.pull(m, ratio)
                y *= np.linspace(1.0, 0.0, m, dtype=np.float32)[:, None]
                out[:m] = y
            else:
                f = min(self.fade_n, n)
                out[:f] = self.last[None, :] * np.linspace(1.0, 0.0, f, dtype=np.float32)[:, None]
            self.last[:] = 0.0
            self.underruns += 1
            self.priming = True
            self.fill_ema = None
            self.last_underrun_t = now
            if self.adaptive:
                self.margin_ms = min(self.max_margin, self.margin_ms + 1.0)
            return out

    def stats(self):
        with self.lock:
            fill = self.fill_ema if self.fill_ema is not None else self.rs.fill()
            return {
                "fill_ms": fill * 1000.0 / self.in_rate,
                "ppm": self.ppm,
                "margin_ms": self.margin_ms,
                "underruns": self.underruns,
                "overflows": self.overflows,
                "priming": self.priming,
            }


def setup_logging(name):
    log = logging.getLogger(name)
    log.setLevel(logging.INFO)
    if log.handlers:
        return log
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    try:
        fh = logging.handlers.RotatingFileHandler(
            os.path.join(BASE_DIR, name + ".log"), maxBytes=1_000_000,
            backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        log.addHandler(fh)
    except OSError:
        pass
    if sys.stdout is not None:            # pythonw.exe không có cửa sổ → bỏ qua
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        log.addHandler(sh)
    return log


def single_instance(port):
    """Giữ 1 cổng TCP nội bộ làm 'khóa' để không chạy trùng 2 bản."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind(("127.0.0.1", port))
        s.listen(1)
        return s
    except OSError:
        s.close()
        return None


def set_priority(level):
    if os.name != "nt":
        return
    try:
        import ctypes
        cls = {"idle": 0x40, "below_normal": 0x4000, "normal": 0x20,
               "above_normal": 0x8000, "high": 0x80}.get(level, 0x20)
        k32 = ctypes.windll.kernel32
        k32.SetPriorityClass(k32.GetCurrentProcess(), cls)
    except Exception:
        pass


def mmcss_boost(profile="Pro Audio"):
    """Đăng ký luồng hiện tại vào MMCSS — Windows ưu tiên lịch cho tiếng ở mức
    "pro audio" nhưng KHÔNG chiếm CPU của game như việc nâng priority cả tiến trình.
    Đây là cách giữ tiếng mượt mà vẫn thân thiện với game. Gọi 1 lần trong callback."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        avrt = ctypes.windll.avrt
        task = wintypes.DWORD(0)
        avrt.AvSetMmThreadCharacteristicsW.restype = wintypes.HANDLE
        h = avrt.AvSetMmThreadCharacteristicsW(ctypes.c_wchar_p(profile), ctypes.byref(task))
        return h or None
    except Exception:
        return None


def db(x):
    return 20.0 * math.log10(max(float(x), 1e-9))


def wasapi_devices(p):
    api = p.get_host_api_info_by_type(pyaudio.paWASAPI)
    out = []
    for i in range(p.get_device_count()):
        d = p.get_device_info_by_index(i)
        if d.get("hostApi") == api["index"]:
            out.append(d)
    return api, out


def list_devices():
    p = pyaudio.PyAudio()
    try:
        api, devs = wasapi_devices(p)
        print("\nThiết bị WASAPI (chỉ những thiết bị này dùng được):\n")
        for d in devs:
            kind = []
            if d.get("isLoopbackDevice"):
                kind.append("LOOPBACK")
            elif d["maxInputChannels"] > 0:
                kind.append("THU/MIC")
            if d["maxOutputChannels"] > 0:
                kind.append("PHÁT")
            mark = ""
            if d["index"] == api.get("defaultOutputDevice"):
                mark = "  <-- loa mặc định"
            if d["index"] == api.get("defaultInputDevice"):
                mark = "  <-- mic mặc định"
            print(f"  [{d['index']:>3}] {'/'.join(kind):<10} {int(d['defaultSampleRate'])} Hz "
                  f"in={d['maxInputChannels']} out={d['maxOutputChannels']}  {d['name']}{mark}")
        print("\nChép MỘT PHẦN tên vào MIC_DEVICE_NAME / LOOPBACK_DEVICE_NAME / OUTPUT_DEVICE_NAME.")
        print("Thiết bị nào không ở 48000 Hz vẫn chạy được (script tự resample),")
        print("nhưng chỉnh về 48000 Hz trong Sound Settings sẽ sạch và nhẹ hơn.\n")
    finally:
        p.terminate()


# ============================================================================
# VAI SENDER — chạy trên MÁY A (Gaming PC): thu + trộn + gửi
# ============================================================================

class Limiter:
    """Limiter đỉnh (attack nhanh, release mượt) + soft-clip an toàn.

    Không bao giờ để mẫu vượt LIMITER_CEILING_DB → không vỡ tiếng khi
    game nổ to cùng lúc bạn hét vào mic.
    """

    def __init__(self, rate, ceiling_db=-1.0, release_ms=200.0):
        self.rate = rate
        self.ceil = 10.0 ** (ceiling_db / 20.0)
        self.knee = self.ceil * 0.89          # ~1 dB dưới trần thì bắt đầu cong mềm
        self.release_s = release_ms / 1000.0
        self.gain = 1.0
        self.min_gain = 1.0                   # để in thống kê
        self.attack_n = max(8, int(rate * 0.001))

    def process(self, x):
        n = len(x)
        if n == 0:
            return x
        peak = float(np.abs(x).max())
        target = min(1.0, self.knee / peak) if peak > 0 else 1.0
        g0 = self.gain
        if target < g0:                        # attack: hạ ngay trong ~1 ms
            g1 = target
            ramp = np.full(n, g1, np.float32)
            k = min(self.attack_n, n)
            ramp[:k] = np.linspace(g0, g1, k, dtype=np.float32)
        else:                                  # release: hồi dần
            coef = 1.0 - math.exp(-n / (self.rate * self.release_s))
            g1 = g0 + (target - g0) * coef
            ramp = np.linspace(g0, g1, n, dtype=np.float32)
        self.gain = g1
        self.min_gain = min(self.min_gain, g1)
        y = x * ramp[:, None]
        # soft-clip: phần vượt knee được nén cong vào trong [knee, ceil)
        a = np.abs(y)
        over = a > self.knee
        if over.any():
            span = self.ceil - self.knee
            y = np.where(over, np.sign(y) * (self.knee + span * np.tanh((a - self.knee) / span)), y)
        return y.astype(np.float32, copy=False)


def downmix_to_stereo(x):
    """Đưa 1/2/4/6/8 kênh về stereo (giữ cả LFE để không mất trầm)."""
    ch = x.shape[1]
    if ch == 2:
        return x
    if ch == 1:
        return np.repeat(x, 2, axis=1)
    c = 0.7071
    L = x[:, 0].copy()
    R = x[:, 1].copy()
    if ch == 4:                                # FL FR BL BR
        L += c * x[:, 2]
        R += c * x[:, 3]
    else:                                      # FL FR FC LFE BL BR (SL SR)
        if ch >= 3:
            L += c * x[:, 2]
            R += c * x[:, 2]
        if ch >= 4:
            L += 0.5 * x[:, 3]
            R += 0.5 * x[:, 3]
        for j in range(4, ch - 1, 2):
            L += c * x[:, j]
            R += c * x[:, j + 1]
    return (np.stack((L, R), axis=1) * c).astype(np.float32)


def mic_to_stereo(x, mode):
    ch = x.shape[1]
    if ch == 1:
        m = x[:, 0]
    elif mode == "stereo":
        return x[:, :2]
    elif mode == "left":
        m = x[:, 0]
    elif mode == "right":
        m = x[:, 1]
    else:
        m = x.mean(axis=1)
    return np.repeat(m[:, None], 2, axis=1).astype(np.float32)


class UdpSender:
    """Trộn → limiter → 16-bit → cắt gói 5 ms → UDP."""

    def __init__(self, log):
        self.log = log
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 256 * 1024)
        except OSError:
            pass
        self.session = random.getrandbits(32)
        self.seq = 0
        self.acc = bytearray()             # đệm byte PCM, cắt theo gói — ít cấp phát hơn
        self.pkt_bytes = PACKET_FRAMES * STREAM_CHANNELS * 2
        self.limiter = Limiter(STREAM_RATE, LIMITER_CEILING_DB, LIMITER_RELEASE_MS)
        self.rng = np.random.default_rng()
        self._hdr = HEADER                 # tra cục bộ cho nhanh
        self.sent = 0
        self.send_errors = 0
        self.last_err_log = 0.0
        self.peak = {"game": 0.0, "mic": 0.0, "out": 0.0}
        self.peer = None
        self.peer_t = 0.0
        self.hello_t = 0.0

    def remote(self, now):
        return self.peer if self.peer and now - self.peer_t < PEER_TIMEOUT_S else None

    def beat(self, info, now):
        """Mỗi giây chào Máy B một lần và đọc câu trả lời → biết kết nối có THẬT hay không."""
        try:
            if now - self.hello_t >= 1.0:
                self.hello_t = now
                b = HELLO + json.dumps(info).encode("utf-8")
                self.sock.sendto(b + sign(b), (RECEIVER_IP, UDP_PORT))
            while select.select([self.sock], [], [], 0)[0]:
                data, _ = self.sock.recvfrom(2048)
                if data[:4] == REPLY and signed_ok(data):
                    self.peer, self.peer_t = _peer_msg(data[4:-TAG]), now
        except (OSError, ValueError):       # Máy B chưa mở app / mất mạng: thử lại giây sau
            pass

    def process(self, mic, game):
        mix = game * GAME_VOLUME
        self.peak["game"] = max(self.peak["game"], float(np.abs(game).max(initial=0.0)))
        if mic is not None:
            mix = mix + mic * MIC_VOLUME
            self.peak["mic"] = max(self.peak["mic"], float(np.abs(mic).max(initial=0.0)))
        mix = self.limiter.process(mix.astype(np.float32, copy=False))
        self.peak["out"] = max(self.peak["out"], float(np.abs(mix).max(initial=0.0)))
        s = mix * 32767.0
        if DITHER:
            s += (self.rng.random(s.shape, np.float32) - self.rng.random(s.shape, np.float32))
        np.rint(s, out=s)
        np.clip(s, -32768, 32767, out=s)
        self.acc += s.astype("<i2").tobytes()
        pb = self.pkt_bytes
        acc = self.acc
        sock = self.sock
        dest = (RECEIVER_IP, UDP_PORT)     # đọc lại mỗi lần: máy kia có thể đổi IP
        pack = self._hdr.pack
        off = 0
        n = len(acc)
        while n - off >= pb:
            pkt = pack(MAGIC, self.session, self.seq & 0xFFFFFFFF, PACKET_FRAMES, 0) + bytes(acc[off:off + pb])
            pkt += sign(pkt)
            self.seq += 1
            off += pb
            try:
                sock.sendto(pkt, dest)
                self.sent += 1
            except OSError as e:           # mất mạng tạm thời: bỏ gói, chạy tiếp
                self.send_errors += 1
                now = time.monotonic()
                if now - self.last_err_log > 30:
                    self.last_err_log = now
                    self.log.warning("Lỗi gửi UDP tới %s:%s — %s", RECEIVER_IP, UDP_PORT, e)
        if off:
            del acc[:off]


def parse_app_list(s):
    """Chuỗi 'cs2.exe, chrome.exe' → ['cs2.exe','chrome.exe'] (chữ thường)."""
    return [a.strip().lower() for a in str(s).replace(";", ",").split(",") if a.strip()]


def find_loopback(p, log):
    if LOOPBACK_DEVICE_NAME:
        for d in p.get_loopback_device_info_generator():
            if LOOPBACK_DEVICE_NAME.lower() in d["name"].lower():
                return d
        log.warning("Không thấy loopback chứa '%s' → dùng loa mặc định", LOOPBACK_DEVICE_NAME)
    try:
        return p.get_default_wasapi_loopback()
    except Exception:
        api = p.get_host_api_info_by_type(pyaudio.paWASAPI)
        spk = p.get_device_info_by_index(api["defaultOutputDevice"])
        for d in p.get_loopback_device_info_generator():
            if spk["name"] in d["name"]:
                return d
    return None


def find_mic(p):
    api, devs = wasapi_devices(p)
    if not MIC_DEVICE_NAME:
        idx = api.get("defaultInputDevice", -1)
        return p.get_device_info_by_index(idx) if idx is not None and idx >= 0 else None
    for d in devs:
        if d["maxInputChannels"] > 0 and not d.get("isLoopbackDevice") \
                and "[loopback]" not in d["name"].lower() \
                and MIC_DEVICE_NAME.lower() in d["name"].lower():
            return d
    return None


def find_speaker_of(p, loop_dev):
    name = loop_dev["name"].replace(" [Loopback]", "")
    _, devs = wasapi_devices(p)
    for d in devs:
        if d["maxOutputChannels"] > 0 and not d.get("isLoopbackDevice") and d["name"] == name:
            return d
    return None


def run_sender(tx, log):
    p = pyaudio.PyAudio()
    streams = []
    st = {"master_t": time.monotonic(), "loop_t": time.monotonic(), "error": None}
    mixer = None      # có giá trị khi chỉ gửi các app được chọn

    def guard(fn):
        """Bọc callback: lỗi không làm chết luồng âm thanh, chỉ báo để khởi động lại."""
        def cb(in_data, frame_count, time_info, status):
            try:
                return fn(in_data, frame_count)
            except Exception as e:      # noqa: BLE001
                st["error"] = repr(e)
                return (None, pyaudio.paContinue)
        return cb

    try:
        if not RECEIVER_IP or not LINK_KEY:
            raise Restart("Chưa ghép với máy stream", "e_unpaired")
        if AUDIO_SOURCE == "custom":
            import proc_capture
            mixer = proc_capture.AppMixer(
                lambda: parse_app_list(APP_LIST),
                lambda: ElasticBuffer(STREAM_RATE, STREAM_RATE, STREAM_CHANNELS,
                                      margin_ms=GAME_BUFFER_MARGIN_MS, adaptive=False),
                log, mmcss_boost)
            mixer.start()
        loop_dev = find_loopback(p, log)
        if loop_dev is None:
            raise Restart("Không tìm thấy thiết bị loopback (chưa có loa/tai nghe?)", "e_noout")
        loop_rate = int(loop_dev["defaultSampleRate"])
        loop_ch = int(loop_dev["maxInputChannels"])
        mic_dev = find_mic(p) if MIC_ENABLED else None
        retry_at = None
        if MIC_ENABLED and mic_dev is None:
            log.warning("Không tìm thấy mic '%s' → tạm gửi riêng tiếng máy, 1 phút sau thử lại "
                        "(kiểm tra lại dây cắm hoặc chọn mic khác)", MIC_DEVICE_NAME)
            retry_at = time.monotonic() + 60
        log.info("Loopback: %s (%d Hz, %d kênh)", loop_dev["name"], loop_rate, loop_ch)
        game_eb = None

        if mic_dev is not None:
            # ---- Mic làm đồng hồ chủ, tiếng game đi qua bộ đệm co giãn ----
            mic_rate = int(mic_dev["defaultSampleRate"])
            mic_ch = min(2, int(mic_dev["maxInputChannels"]))
            log.info("Mic: %s (%d Hz, %d kênh, chế độ %s)", mic_dev["name"], mic_rate, mic_ch, MIC_CHANNEL)
            if mixer is None:
                game_eb = ElasticBuffer(loop_rate, STREAM_RATE, STREAM_CHANNELS,
                                        margin_ms=GAME_BUFFER_MARGIN_MS)
            source = mixer or game_eb
            mic_rs = SincResampler(STREAM_CHANNELS, 0.92 * min(1.0, STREAM_RATE / mic_rate)) \
                if mic_rate != STREAM_RATE else None
            mic_ratio = mic_rate / STREAM_RATE

            def on_loop(in_data, frame_count):
                x = np.frombuffer(in_data, np.float32).reshape(-1, loop_ch)
                game_eb.push(downmix_to_stereo(x))
                st["loop_t"] = time.monotonic()
                return (None, pyaudio.paContinue)

            mmcss = {"h": None}

            def on_mic(in_data, frame_count):
                if mmcss["h"] is None:
                    mmcss["h"] = mmcss_boost() or True  # chỉ thử 1 lần
                st["master_t"] = time.monotonic()
                x = np.frombuffer(in_data, np.float32).reshape(-1, mic_ch)
                m = mic_to_stereo(x, MIC_CHANNEL)
                if mic_rs is not None:
                    mic_rs.push(m)
                    k = mic_rs.max_out(mic_ratio)
                    if k == 0:
                        return (None, pyaudio.paContinue)
                    m = mic_rs.pull(k, mic_ratio)
                tx.process(m, source.pull(len(m)))
                return (None, pyaudio.paContinue)

            if mixer is None:
                streams.append(p.open(format=pyaudio.paFloat32, channels=loop_ch, rate=loop_rate,
                                      input=True, input_device_index=loop_dev["index"],
                                      frames_per_buffer=DEVICE_BLOCK_FRAMES, stream_callback=guard(on_loop)))
            streams.append(p.open(format=pyaudio.paFloat32, channels=mic_ch, rate=mic_rate,
                                  input=True, input_device_index=mic_dev["index"],
                                  frames_per_buffer=DEVICE_BLOCK_FRAMES, stream_callback=guard(on_mic)))
        else:
            # ---- Không có mic: loopback làm đồng hồ chủ ----
            loop_rs = SincResampler(STREAM_CHANNELS, 0.92 * min(1.0, STREAM_RATE / loop_rate)) \
                if loop_rate != STREAM_RATE else None
            loop_ratio = loop_rate / STREAM_RATE

            mmcss_m = {"h": None}

            def on_loop_master(in_data, frame_count):
                if mmcss_m["h"] is None:
                    mmcss_m["h"] = mmcss_boost() or True
                now = time.monotonic()
                st["master_t"] = st["loop_t"] = now
                g = downmix_to_stereo(np.frombuffer(in_data, np.float32).reshape(-1, loop_ch))
                if loop_rs is not None:
                    loop_rs.push(g)
                    k = loop_rs.max_out(loop_ratio)
                    if k == 0:
                        return (None, pyaudio.paContinue)
                    g = loop_rs.pull(k, loop_ratio)
                if mixer is not None:           # chỉ mượn nhịp của loa, bỏ tiếng tổng
                    g = mixer.pull(len(g))
                tx.process(None, g)
                return (None, pyaudio.paContinue)

            streams.append(p.open(format=pyaudio.paFloat32, channels=loop_ch, rate=loop_rate,
                                  input=True, input_device_index=loop_dev["index"],
                                  frames_per_buffer=DEVICE_BLOCK_FRAMES, stream_callback=guard(on_loop_master)))

        # ---- Giữ loopback luôn chạy: phát 'im lặng tuyệt đối' ra chính loa đó ----
        # WASAPI loopback ngừng đưa dữ liệu khi không có app nào phát tiếng;
        # luồng số 0 này giữ nhịp đều. Đây là SỐ 0, không phải tiếng mic → không lặp giọng.
        keepalive = False
        spk = find_speaker_of(p, loop_dev)
        if spk is not None and (mixer is None or mic_dev is None):
            spk_ch = int(spk["maxOutputChannels"])
            zeros = {"b": bytes(4 * spk_ch * 4096)}

            def on_keepalive(in_data, frame_count):
                need = frame_count * spk_ch * 4
                if need > len(zeros["b"]):
                    zeros["b"] = bytes(need)
                return (zeros["b"][:need], pyaudio.paContinue)
            try:
                streams.append(p.open(format=pyaudio.paFloat32, channels=spk_ch,
                                      rate=int(spk["defaultSampleRate"]), output=True,
                                      output_device_index=spk["index"],
                                      frames_per_buffer=DEVICE_BLOCK_FRAMES,
                                      stream_callback=guard(on_keepalive)))
                keepalive = True
            except Exception as e:      # noqa: BLE001
                log.warning("Không mở được luồng giữ nhịp cho loa (%s) — vẫn chạy được", e)

        for s in streams:
            s.start_stream()
        log.info("Đang gửi tới %s:%d (48000 Hz, stereo, 16-bit, gói 5 ms)", RECEIVER_IP, UDP_PORT)

        last_stats = time.monotonic()
        last_sent = tx.sent
        while True:
            time.sleep(0.25)
            now = time.monotonic()
            if STOP_EVENT.is_set():
                return
            if st["error"]:
                raise Restart("Lỗi trong callback âm thanh: " + st["error"], "e_audio", st["error"])
            # (không mic + không giữ nhịp được thì loopback im khi máy im → không coi là lỗi)
            if now - st["master_t"] > 2.0 and (mic_dev is not None or keepalive):
                raise Restart("Thiết bị chủ ngừng gửi dữ liệu (rút dây / đổi thiết bị?)", "e_devstop")
            if keepalive and game_eb is not None and now - st["loop_t"] > 5.0:
                raise Restart("Loopback ngừng chạy", "e_devstop")
            if any(not s.is_active() for s in streams):
                raise Restart("Một luồng âm thanh đã dừng", "e_devstop")
            if retry_at is not None and now > retry_at:
                raise Restart("Thử tìm lại mic", "e_mic")
            # cập nhật nhanh cho GUI (mỗi 0.25s): mức tiếng + gói/s
            pk = tx.peak
            apps = [a[:-4] if a.endswith(".exe") else a for a in parse_app_list(APP_LIST)]
            tx.beat({"host": socket.gethostname(),
                     "app": "@all" if mixer is None else ", ".join(apps) or "@none",
                     "mic": mic_dev["name"] if mic_dev is not None else "@off"}, now)
            _publish(role="sender", connected=True, message="", remote=tx.remote(now),
                     app_error=mixer.error if mixer is not None else "",
                     game_db=db(pk["game"]), mic_db=db(pk["mic"]), out_db=db(pk["out"]),
                     pps=(tx.sent - last_sent) / max(now - last_stats, 1e-6),
                     errors=tx.send_errors)
            if now - last_stats >= STATS_EVERY_S:
                rate = (tx.sent - last_sent) / (now - last_stats)
                line = (f"Game {db(pk['game']):6.1f} dB | Mic {db(pk['mic']):6.1f} dB | "
                        f"Ra {db(pk['out']):6.1f} dB | Limiter {db(tx.limiter.min_gain):5.1f} dB | "
                        f"{rate:5.0f} gói/s | lỗi gửi {tx.send_errors}")
                if game_eb is not None:
                    gs = game_eb.stats()
                    line += (f" | đệm game {gs['fill_ms']:5.1f} ms ({gs['ppm']:+.0f} ppm) "
                             f"rách {gs['underruns']}")
                if sys.stdout is not None:
                    print(line, flush=True)
                tx.peak = {"game": 0.0, "mic": 0.0, "out": 0.0}
                tx.limiter.min_gain = 1.0
                last_stats, last_sent = now, tx.sent
    finally:
        if mixer is not None:
            mixer.stop()
        for s in streams:
            try:
                s.stop_stream()
                s.close()
            except Exception:
                pass
        try:
            p.terminate()
        except Exception:
            pass


# ============================================================================
# VAI RECEIVER — chạy trên MÁY B (Streaming PC): nhận + phát cho OBS
# ============================================================================

class NetReceiver(threading.Thread):
    """Luồng nhận UDP: kiểm tra gói, xử lý mất/đảo gói, đổ vào jitter buffer."""

    def __init__(self, log, eb):
        super().__init__(daemon=True)
        self.log = log
        self.eb = eb
        self.sock = None
        self.session = None
        self.expect = None
        self.last_pkt = None
        self.last_rx = 0.0
        self.received = 0
        self.lost = 0
        self.late = 0
        self.bad = 0
        self.sender = None
        self.fault = None
        self.alive = True
        self.out_name = ""
        self.peer = None
        self.peer_t = 0.0
        self.fade_down = np.linspace(1.0, 0.0, PACKET_FRAMES, dtype=np.float32)[:, None]
        self.fade_up = np.linspace(0.0, 1.0, 96, dtype=np.float32)[:, None]

    def open(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 256 * 1024)
        except OSError:
            pass
        s.bind(("0.0.0.0", LISTEN_PORT))
        s.settimeout(0.5)
        self.sock = s

    def run(self):
        hs = HEADER.size
        while self.alive:
            try:
                if self.sock is None:
                    self.open()
                data, addr = self.sock.recvfrom(4096)
            except socket.timeout:
                continue
            except ConnectionResetError:          # lỗi ICMP vặt của Windows với UDP
                continue
            except OSError as e:                  # mạng chập chờn / đổi IP: mở lại socket
                self.fault = repr(e)
                try:
                    if self.sock:
                        self.sock.close()
                except OSError:
                    pass
                self.sock = None
                time.sleep(1.0)
                continue
            try:
                if ALLOWED_SENDER_IP and addr[0] != ALLOWED_SENDER_IP:
                    continue
                if not signed_ok(data):           # máy lạ: bỏ, không đụng tới bộ đệm
                    self.bad += 1
                    continue
                data = data[:-TAG]
                if data[:4] == HELLO:             # Máy A chào: ghi tên và trả lời
                    self.peer, self.peer_t = _peer_msg(data[4:]), time.monotonic()
                    b = REPLY + json.dumps({"host": socket.gethostname(), "out": self.out_name}).encode("utf-8")
                    self.sock.sendto(b + sign(b), addr)
                    continue
                if len(data) < hs:
                    self.bad += 1
                    continue
                magic, session, seq, frames, _flags = HEADER.unpack_from(data)
                if magic != MAGIC or len(data) != hs + frames * 4:
                    self.bad += 1
                    continue
                pcm = np.frombuffer(data, "<i2", offset=hs).reshape(-1, 2)
                x = pcm.astype(np.float32) * (OUTPUT_GAIN / 32768.0)
                self.last_rx = time.monotonic()
                if session != self.session:       # sender vừa khởi động lại
                    if self.session is not None:
                        self.log.info("Sender khởi động lại (phiên mới) → đặt lại bộ đệm")
                    else:
                        self.log.info("Bắt đầu nhận từ %s", addr[0])
                    self.session = session
                    self.sender = addr[0]
                    self.expect = None
                    self.eb.reset()
                if self.expect is not None:
                    gap = (seq - self.expect) & 0xFFFFFFFF
                    if gap >= 0x80000000:          # gói cũ / trùng / đến muộn → bỏ
                        self.late += 1
                        continue
                    if gap > 0:
                        self.lost += gap
                        if gap <= CONCEAL_MAX_PACKETS and self.last_pkt is not None:
                            # Lấp chỗ trống: gói trước đảo ngược thời gian (nối liền mạch,
                            # không gãy sóng) + mờ dần về 0, phần còn lại im lặng.
                            # Gói thật kế tiếp được fade-in 2 ms → không "tách"/"bụp".
                            fill = self.last_pkt[::-1] * self.fade_down
                            self.eb.push(fill)
                            if gap > 1:
                                self.eb.push(np.zeros(((gap - 1) * len(fill), 2), np.float32))
                            x = x.copy()
                            f = min(len(x), len(self.fade_up))
                            x[:f] *= self.fade_up[:f]
                        # mất nhiều hơn: bộ đệm tự fade/đệm lại, không chèn gì
                self.expect = (seq + 1) & 0xFFFFFFFF
                self.last_pkt = x
                self.eb.push(x)
                self.received += 1
            except Exception as e:                # noqa: BLE001 — gói hỏng không làm chết luồng
                self.bad += 1
                self.fault = repr(e)


def find_output(p):
    api, devs = wasapi_devices(p)
    for d in devs:
        if d["maxOutputChannels"] > 0 and not d.get("isLoopbackDevice") \
                and OUTPUT_DEVICE_NAME.lower() in d["name"].lower():
            return d
    return None


def run_receiver(log, state):
    p = pyaudio.PyAudio()
    stream = None
    try:
        dev = find_output(p)
        if dev is None:
            raise Restart(f"Không tìm thấy thiết bị phát chứa '{OUTPUT_DEVICE_NAME}' "
                          f"(đã cài VB-Audio Virtual Cable chưa?)", "e_nodev", OUTPUT_DEVICE_NAME)
        out_rate = int(dev["defaultSampleRate"])
        dev_ch = int(dev["maxOutputChannels"])
        log.info("Phát vào: %s (%d Hz, %d kênh)", dev["name"], out_rate, dev_ch)
        if out_rate != STREAM_RATE:
            log.warning("Thiết bị đang ở %d Hz → tự resample. Nên đặt CABLE Input về 48000 Hz.", out_rate)

        eb = state.get("eb")
        if eb is None or eb.out_rate != out_rate:
            eb = ElasticBuffer(STREAM_RATE, out_rate, STREAM_CHANNELS,
                               margin_ms=JITTER_MARGIN_MS, max_margin_ms=MAX_MARGIN_MS,
                               adaptive=ADAPTIVE_MARGIN)
            state["eb"] = eb
            if state.get("net"):
                state["net"].eb = eb
        if state.get("net") is None:
            net = NetReceiver(log, eb)
            net.open()                            # báo lỗi ngay nếu cổng bị chiếm
            net.start()
            state["net"] = net
        net = state["net"]
        net.out_name = dev["name"]
        eb.reset()

        cb_state = {"t": time.monotonic(), "error": None}
        silence = {"b": bytes(4 * dev_ch * 4096)}

        mmcss_o = {"h": None}

        def on_out(in_data, frame_count, time_info, status):
            try:
                if mmcss_o["h"] is None:
                    mmcss_o["h"] = mmcss_boost() or True
                cb_state["t"] = time.monotonic()
                y = eb.pull(frame_count)
                if dev_ch == 2:
                    return (y.astype(np.float32, copy=False).tobytes(), pyaudio.paContinue)
                full = np.zeros((frame_count, dev_ch), np.float32)
                full[:, :2] = y
                return (full.tobytes(), pyaudio.paContinue)
            except Exception as e:                # noqa: BLE001
                cb_state["error"] = repr(e)
                need = frame_count * dev_ch * 4
                if need > len(silence["b"]):
                    silence["b"] = bytes(need)
                return (silence["b"][:need], pyaudio.paContinue)

        open_kw = dict(format=pyaudio.paFloat32, channels=dev_ch, rate=out_rate,
                       output=True, output_device_index=dev["index"],
                       frames_per_buffer=DEVICE_BLOCK_FRAMES, stream_callback=on_out)
        if EXCLUSIVE_OUTPUT:
            # Chế độ độc quyền WASAPI: bỏ qua mixer Windows → trễ thấp hơn vài ms,
            # đúng cách Voicemeeter/ASIO giảm trễ. Chỉ chạy khi CABLE để đúng 48000 Hz.
            try:
                info = pyaudio.PaWasapiStreamInfo(flags=pyaudio.paWinWasapiExclusive)
                stream = p.open(stream_info=info, **open_kw)
                log.info("Mở CABLE ở chế độ ĐỘC QUYỀN (trễ thấp hơn).")
            except Exception as e:  # noqa: BLE001
                log.warning("Không mở được chế độ độc quyền (%s) → dùng chế độ chia sẻ.", e)
                stream = p.open(**open_kw)
        else:
            stream = p.open(**open_kw)
        stream.start_stream()
        log.info("Đang nghe UDP cổng %d", LISTEN_PORT)

        last_stats = time.monotonic()
        last_rx_count = net.received
        waiting_logged = False
        while True:
            time.sleep(0.25)
            now = time.monotonic()
            if STOP_EVENT.is_set():
                return
            if cb_state["error"]:
                raise Restart("Lỗi trong callback phát: " + cb_state["error"], "e_audio", cb_state["error"])
            if now - cb_state["t"] > 2.0 or not stream.is_active():
                raise Restart("Thiết bị phát ngừng chạy", "e_devstop")
            if net.fault:
                log.warning("Mạng: %s", net.fault)
                net.fault = None
            idle = now - net.last_rx if net.last_rx else None
            if (idle is None or idle > 3.0) and not waiting_logged:
                log.info("Đang chờ dữ liệu từ sender... (kiểm tra IP / tường lửa nếu lâu)")
                waiting_logged = True
            elif idle is not None and idle < 1.0:
                waiting_logged = False
            s = eb.stats()
            _publish(role="receiver", connected=True, message="",
                     remote=net.peer if net.peer and now - net.peer_t < PEER_TIMEOUT_S else None,
                     pps=(net.received - last_rx_count) / max(now - last_stats, 1e-6),
                     buffer_ms=s["fill_ms"], underruns=s["underruns"],
                     lost=net.lost, receiving=(net.last_rx and now - net.last_rx < 1.0))
            if now - last_stats >= STATS_EVERY_S:
                rate = (net.received - last_rx_count) / (now - last_stats)
                if sys.stdout is not None:
                    print(f"{rate:5.0f} gói/s | đệm {s['fill_ms']:5.1f} ms (biên {s['margin_ms']:.1f}) | "
                          f"bù {s['ppm']:+5.0f} ppm | rách {s['underruns']} | tràn {s['overflows']} | "
                          f"mất {net.lost} muộn {net.late} hỏng {net.bad}", flush=True)
                last_stats, last_rx_count = now, net.received
    finally:
        if stream is not None:
            try:
                stream.stop_stream()
                stream.close()
            except Exception:
                pass
        try:
            p.terminate()
        except Exception:
            pass


# ============================================================================
# ĐIỀU PHỐI — chọn vai, tự hồi phục 24/7
# ============================================================================

def apply_priority(role):
    """auto: Máy A (game) để normal (khỏi tranh CPU game); Máy B để above_normal."""
    lvl = PROCESS_PRIORITY
    if lvl == "auto":
        lvl = "normal" if role == "sender" else "above_normal"
    set_priority(lvl)


def engine_loop(role, log):
    """Vòng chạy + tự hồi phục. Dừng khi STOP_EVENT được đặt (GUI) hoặc Ctrl+C."""
    state = {}
    try:
        _engine_loop(role, log, state)
    finally:
        net = state.get("net")
        if net is not None:                 # nhả cổng UDP, nếu không lần kết nối sau sẽ lỗi
            net.alive = False
            net.join(2)
            if net.sock is not None:
                net.sock.close()


def _engine_loop(role, log, state):
    tx = None
    while not STOP_EVENT.is_set():
        try:
            if role == "sender":
                if tx is None:
                    tx = UdpSender(log)
                run_sender(tx, log)
            else:
                run_receiver(log, state)
            if STOP_EVENT.is_set():
                break
        except KeyboardInterrupt:
            log.info("Dừng theo yêu cầu.")
            return
        except Restart as e:
            log.warning("Khởi động lại: %s", e)
            _publish(connected=False, message=e.ui)
        except OSError as e:
            log.error("Lỗi hệ thống: %s", e)
            _publish(connected=False, message=["e_audio", str(e)])
        except Exception as e:  # noqa: BLE001
            log.exception("Lỗi không mong muốn: %s", e)
            _publish(connected=False, message=["e_audio", str(e)])
        if STOP_EVENT.wait(3):
            break
    log.info("Đã dừng engine.")
    _publish(connected=False)


if __name__ == "__main__":          # python audiolink.py: chỉ để xem tên thiết bị
    list_devices()
