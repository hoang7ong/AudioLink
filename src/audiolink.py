# -*- coding: utf-8 -*-
"""
audiolink.py — phần âm thanh của AudioLink.

Máy A (chơi game): thu tiếng máy hoặc từng app + micro rồi gửi thẳng, mỗi nguồn một luồng riêng.
Không trộn, không đổi tần số ở đây, để gần như không tốn CPU của game.
Máy B (stream): bù lệch nhịp từng luồng, trộn, chống vỡ tiếng, phát vào CABLE cho OBS.
Hai máy tìm và ghép nhau ở link.py.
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
LOOPBACK_DEVICE_NAME = ""        # [sender] "" = mọi loa; ghi tên một loa thì chỉ gửi tiếng ra loa đó

# --- NGUỒN TIẾNG MÁY ---
# "all"    = gửi TẤT CẢ tiếng của máy, dù app phát ra loa nào (mặc định).
# "custom" = chỉ gửi tiếng các app trong APP_LIST (vd cs2.exe, chrome.exe), bỏ Discord.
#            Nhớ theo TÊN EXE: tắt/mở lại app hay khởi động lại máy vẫn tự gửi.
#            Lỗi/không hỗ trợ → báo lỗi, KHÔNG tự gửi tất cả.
AUDIO_SOURCE = "all"
APP_LIST = ""                    # danh sách exe, cách nhau bằng dấu phẩy. Vd: "cs2.exe, chrome.exe"
OUTPUT_DEVICE_NAME = ""          # [receiver] nơi phát tiếng ra. "" = CABLE nếu đã cài, không thì loa mặc định
CABLE = "CABLE Input"

# --- CẤU HÌNH TRỄ (đây là phần quyết định độ trễ) ---
# DEVICE_BLOCK_FRAMES: số khung mỗi lần card xử lý. 240 = 5 ms (thấp, mặc định an toàn),
#   480 = 10 ms (chắc hơn nếu CPU bận/giật). Dưới 240 hiếm khi ổn ở chế độ chia sẻ.
DEVICE_BLOCK_FRAMES = 240
# JITTER_MARGIN_MS: đệm dự phòng ở Máy B. Mạng dây: 2.0. Wi-Fi: 8-15.
JITTER_MARGIN_MS = 2.0
# MIC_DELAY_MS, APP_DELAY_MS: [receiver] cố ý phát mic / tiếng ứng dụng chậm lại ngần này, cho khớp hình camera
#   và hình game (hình thường tới OBS chậm hơn tiếng). Đổi lúc đang chạy là ăn ngay, không ngắt tiếng.
MIC_DELAY_MS = 0.0
APP_DELAY_MS = 0.0
MAX_DELAY_MS = 1000.0
# EXCLUSIVE_OUTPUT: Máy B mở CABLE ở chế độ độc quyền (bỏ qua mixer Windows) → trễ
#   thấp hơn vài ms, giống cách Voicemeeter/ASIO làm. Chỉ bật nếu CABLE đang để 48000 Hz.
#   Nếu bật mà lỗi "device unavailable", đặt lại False.
EXCLUSIVE_OUTPUT = False

# --- CHẤT LƯỢNG ---
LIMITER_CEILING_DB = -1.0        # [receiver] trần chống vỡ tiếng
LIMITER_RELEASE_MS = 200         # [receiver]
DITHER = True                    # [sender] dither TPDF khi hạ 16-bit
ADAPTIVE_MARGIN = True           # [receiver] tự tăng đệm khi rách, hạ lại sau 5 phút êm
MAX_MARGIN_MS = 30.0             # [receiver]
CONCEAL_MAX_PACKETS = 3          # [receiver] che tối đa ngần này gói mất liền nhau

# --- HỆ THỐNG ---
# Ưu tiên tiến trình. Máy A (chơi game): để "normal" cho KHÔNG tranh CPU của game —
# tiếng vẫn mượt nhờ MMCSS "Pro Audio" đăng ký riêng cho luồng âm thanh.
# Máy B (chỉ stream): có thể để "above_normal". App tự chọn theo vai nếu để "auto".
PROCESS_PRIORITY = "auto"        # auto|normal|above_normal|high
LOG_EVERY_S = 60.0               # ghi một dòng thống kê vào nhật ký mỗi phút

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

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")     # khỏi giữ sẵn RAM và luồng cho phép tính ma trận lớn
import numpy as np                                      # noqa: E402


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
MAX_FRAMES = 320                       # khung mỗi gói: 1308 byte, vẫn nằm gọn trong một gói mạng
HEADER = struct.Struct("<4sIIHBxI")    # magic, phiên, số thứ tự, số khung, luồng, tần số
MAGIC = b"ALK3"
PROTO = "3"                            # hai máy khác số này thì phải cập nhật cho giống nhau
S_MIC, S_ALL, S_APP = 0, 1, 2          # luồng: micro · tất cả tiếng máy · từ 2 trở đi: từng app
MAX_STREAMS = 32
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
        d1 = np.gradient(h, 1.0 / self.PHASES, axis=0, edge_order=2)
        self.d1 = d1.astype(np.float32)                    # đạo hàm theo pha, cho đường tính nhanh
        self.d2 = (0.5 * np.gradient(d1, 1.0 / self.PHASES, axis=0, edge_order=2)).astype(np.float32)
        self.k = k
        self.reset()

    def reset(self):
        self.buf = np.zeros((self.HALF, self.ch), np.float32)      # mẫu lịch sử
        self.pos = float(self.HALF)

    def fill(self):
        """Số khung đầu vào đang chờ (tính từ vị trí đọc hiện tại)."""
        return len(self.buf) - self.pos

    def push(self, x):
        self.buf = np.concatenate((self.buf, x.astype(np.float32, copy=False)))

    def max_out(self, ratio):
        v = (len(self.buf) - self.HALF - 1 - self.pos) / ratio
        return max(0, math.ceil(v - 1e-9))

    def pull(self, n, ratio):
        if n and abs(ratio - 1.0) < 0.002:
            return self._pull_near(n, ratio)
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

    def _pull_near(self, n, ratio):
        """Hai bên cùng 48 kHz, chỉ lệch vài chục ppm: trong một khối pha gần như đứng yên, nên
        dùng một bộ hệ số + khai triển Taylor bậc 2 theo pha. Nhanh hơn nhiều, sai số không đáng kể."""
        d = (ratio - 1.0) * np.arange(n) + self.pos
        mid = 0.5 * (d[0] + d[-1])
        i = int(math.floor(mid))
        p = int(round((mid - i) * self.PHASES))
        d = (d - i - p / self.PHASES).astype(np.float32)
        seg = self.buf[i - self.HALF + 1:i + self.HALF + n]
        y = np.empty((n, self.ch), np.float32)
        for c in range(self.ch):
            x = np.ascontiguousarray(seg[:, c])
            y[:, c] = np.correlate(x, self.table[p], "valid") + d * (
                np.correlate(x, self.d1[p], "valid") + d * np.correlate(x, self.d2[p], "valid"))
        self.pos += n * ratio
        self._trim()
        return y

    def discard(self, frames):
        self.pos = min(self.pos + frames, float(len(self.buf)))
        self._trim()

    def _trim(self):
        drop = int(self.pos) - self.HALF
        if drop > 0:
            self.buf = self.buf[drop:]
            self.pos -= drop


class Bursts:
    """Windows giao/nhận tiếng theo cụm (thường 10 ms), dù mỗi lần gọi chỉ 5 ms. Đo cỡ cụm thật."""
    GAP_S = 0.003
    START_S = 0.010                      # chưa đo được thì coi như 10 ms

    def __init__(self, rate):
        self.size = rate * self.START_S
        self.seen = []
        self.cur = 0
        self.t0 = None

    def add(self, now, n):
        """Trả True nếu đây là lần gọi mở đầu một cụm mới."""
        if self.t0 is not None and now - self.t0 < self.GAP_S:
            self.cur += n
            return False
        if self.t0 is not None:
            self.seen.append(self.cur)
            if len(self.seen) >= 32:     # lấy trung vị: vài cụm dính nhau vì mạng khựng không làm lệch
                self.size = float(sorted(self.seen)[16])
                self.seen = []
        self.cur, self.t0 = n, now
        return True


class ElasticBuffer:
    """Bộ đệm co giãn + bù lệch nhịp giữa hai card âm thanh.

    push(): bên ghi (mạng). pull(n): bên đọc (card phát) lấy đúng n khung.

    Mức đệm "mượt" = số khung đang có + phần đáng lẽ đã tới kể từ cụm ghi gần nhất, đo ở đầu mỗi
    cụm đọc nên không dao động theo pha giữa hai bên. Bộ điều khiển PI giữ mức này đúng bằng
    "1 cụm đọc + 1 cụm ghi + biên an toàn" (mức thấp nhất mà không cạn ở mọi pha) bằng cách chỉnh
    tốc độ đọc vài chục–vài trăm ppm, tai người không nghe ra.
    Khi cạn: fade-out → im lặng → đệm lại → fade-in 2 ms (không bụp).
    """
    KP = 100.0        # ppm cho mỗi ms sai lệch
    KI = 2.5          # ppm cho mỗi ms·giây tích lũy
    MAX_PPM = 1000.0  # giới hạn bù (xung nhịp thật thường lệch < 200 ppm)
    EMA_S = 0.5       # hằng số thời gian làm mượt mức đệm (giây)

    def __init__(self, in_rate, out_rate, channels=2, margin_ms=2.0,
                 max_margin_ms=40.0, adaptive=True, clock=time.monotonic):
        self.in_rate = float(in_rate)
        self.out_rate = float(out_rate)
        self.ch = channels
        self.nominal = self.in_rate / self.out_rate
        self.rs = SincResampler(channels, cutoff=0.92 * min(1.0, 1.0 / self.nominal))
        self.lock = threading.Lock()
        self.clock = clock
        self.min_margin = self.margin_ms = margin_ms
        self.max_margin = max_margin_ms
        self.adaptive = adaptive
        self.fade_n = max(16, int(out_rate * 0.002))
        self.ppm = self.integ = 0.0
        self.w = Bursts(self.in_rate)
        self.r = Bursts(self.out_rate)
        self.underruns = self.overflows = 0
        self.last_underrun_t = clock()
        self.last_push_t = clock()
        self._reset_locked()

    # ---- nội bộ -----------------------------------------------------------
    def _reset_locked(self):
        self.rs.reset()
        self.priming = True
        self.fade_in = False
        self.starved = None
        self.fill_ema = None
        self.t_ctl = None
        self.last = np.zeros(self.ch, np.float32)

    def _target(self):
        return (self.rs.HALF + 1 + self.r.size * self.nominal + self.w.size
                + self.margin_ms * self.in_rate / 1000.0)

    def _smooth_fill(self, now):
        fill = self.rs.fill()
        if self.w.t0 is not None:
            fill += min((now - self.w.t0) * self.in_rate, self.w.size)
        return fill

    def _control(self, now, s):
        dt = min(0.1, now - self.t_ctl) if self.t_ctl is not None else 0.01
        self.t_ctl = now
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
            now = self.last_push_t = self.clock()
            if self.starved is not None:
                if now - self.starved < 0.1:      # tới muộn thật → nới biên; còn im lâu là app ngừng phát tiếng
                    self.underruns += 1
                    self.last_underrun_t = now
                    if self.adaptive:
                        self.margin_ms = min(self.max_margin, self.margin_ms + 1.0)
                self.starved = None
            self.w.add(now, n)
            self.rs.push(x)
            fill, target = self.rs.fill(), self._target()
            if self.priming:                      # chưa ai đọc (đang mở card): không cho phình mãi
                if fill > self.in_rate:
                    self.rs.discard(fill - target)
            elif fill > target + 0.04 * self.in_rate:                  # dư > 40 ms: bỏ bớt
                self.rs.discard(fill - target)
                self.overflows += 1
                self.fill_ema = None
                self.fade_in = True

    def pull(self, n):
        """n khung float32, hoặc None nếu chưa có gì để phát."""
        with self.lock:
            now = self.clock()
            first = self.r.add(now, n)
            s = self._smooth_fill(now)
            if self.priming:
                if s < self._target() or self.rs.fill() < self.rs.HALF + 1 + n * self.nominal:
                    return None
                # dữ liệu dồn trong lúc chờ → bỏ phần cũ, bắt đầu ngay ở mức thấp nhất
                excess = min(s - self._target(), self.rs.fill() - self.rs.HALF - 2 - n * self.nominal)
                if excess > 0:
                    self.rs.discard(excess)
                    s -= excess
                self.priming = False
                self.fade_in = first = True
            ratio = self.nominal * (1.0 + self.ppm * 1e-6)
            m = self.rs.max_out(ratio)
            if m >= n:
                y = self.rs.pull(n, ratio)
                if self.fade_in:
                    f = min(self.fade_n, n)
                    y[:f] *= np.linspace(0.0, 1.0, f, dtype=np.float32)[:, None]
                    self.fade_in = False
                self.last = y[-1].copy()
                if first:
                    self._control(now, s)
                return y
            # ---- cạn dữ liệu: fade-out phần còn lại rồi im lặng, đệm lại ----
            out = np.zeros((n, self.ch), np.float32)
            if m > 0:
                y = self.rs.pull(m, ratio)
                y *= np.linspace(1.0, 0.0, m, dtype=np.float32)[:, None]
                out[:m] = y
            else:
                f = min(self.fade_n, n)
                out[:f] = self.last[None, :] * np.linspace(1.0, 0.0, f, dtype=np.float32)[:, None]
            self.last[:] = 0.0
            self.priming = True
            self.starved = now
            self.fill_ema = self.t_ctl = None
            return out

    def stats(self):
        with self.lock:
            fill = self.fill_ema if self.fill_ema is not None else self.rs.fill()
            return {"fill_ms": fill * 1000.0 / self.in_rate, "ppm": self.ppm, "margin_ms": self.margin_ms,
                    "underruns": self.underruns, "overflows": self.overflows, "priming": self.priming}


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


class OutStream:
    """Một nguồn tiếng: float32 stereo → 16-bit → ký → UDP. Mỗi nguồn chỉ một luồng gọi."""

    def __init__(self, tx, sid, rate, gain):
        self.tx, self.sid, self.rate, self.scale = tx, sid, int(rate), gain * 32767.0
        self.rng = np.random.default_rng()

    def send(self, x):
        tx, sid = self.tx, self.sid
        peak = float(np.abs(x).max(initial=0.0))
        tx.peak[sid] = max(tx.peak.get(sid, 0.0), peak)
        s = x * self.scale
        if DITHER and peak > 0:
            s += self.rng.random(s.shape, np.float32) - self.rng.random(s.shape, np.float32)
        np.rint(s, out=s)
        np.clip(s, -32768, 32767, out=s)
        pcm = s.astype("<i2").tobytes()
        for i in range(0, len(pcm), MAX_FRAMES * 4):
            part = pcm[i:i + MAX_FRAMES * 4]
            seq = tx.seq.get(sid, 0)
            tx.seq[sid] = (seq + 1) & 0xFFFFFFFF
            tx.send(HEADER.pack(MAGIC, tx.session, seq, len(part) // 4, sid, self.rate) + part)


class UdpSender:
    """Ổ gửi chung của mọi nguồn + nhịp chào hỏi với Máy B."""

    def __init__(self, log):
        self.log = log
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 256 * 1024)
        except OSError:
            pass
        self.session = random.getrandbits(32)
        self.seq = {}
        self.peak = {}
        self.sent = 0
        self.send_errors = 0
        self.last_err_log = 0.0
        self.peer = None
        self.peer_t = 0.0
        self.hello_t = 0.0

    def send(self, data):
        try:
            self.sock.sendto(data + sign(data), (RECEIVER_IP, UDP_PORT))   # đọc lại IP mỗi lần: máy kia có thể đổi
            self.sent += 1
        except OSError as e:               # mất mạng tạm thời: bỏ gói, chạy tiếp
            self.send_errors += 1
            now = time.monotonic()
            if now - self.last_err_log > 30:
                self.last_err_log = now
                self.log.warning("Lỗi gửi UDP tới %s:%s — %s", RECEIVER_IP, UDP_PORT, e)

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


def version_note(peer):
    """Hai máy chạy hai bản khác nhau thì báo ra màn hình, vì tiếng sẽ không qua được."""
    return ["e_ver", peer.get("host", "")] if peer and peer.get("v") != PROTO else ""


def parse_app_list(s):
    """Chuỗi 'cs2.exe, chrome.exe' → ['cs2.exe','chrome.exe'] (chữ thường)."""
    return [a.strip().lower() for a in str(s).replace(";", ",").split(",") if a.strip()]


# Cách thu "tất cả": None là thu thẳng từ các app, nên app phát ra loa nào cũng được. Nếu Windows không làm được
# thì là tên loa cần nghe, "" là loa mặc định. App đặt lại None mỗi lần bắt đầu gửi.
ALL_VIA = None
SILENT_S, LOUD = 3.0, 0.001              # im lâu thế này mà có loa đang phát to hơn mức này là thu nhầm chỗ


def find_loopback(p, log):
    want = LOOPBACK_DEVICE_NAME or ALL_VIA
    if want:
        for d in p.get_loopback_device_info_generator():
            if want.lower() in d["name"].lower():
                return d
        log.warning("Không thấy loopback chứa '%s' → dùng loa mặc định", want)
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


def card_latency(stream, kind, log):
    try:
        ms = (stream.get_input_latency() if kind == "in" else stream.get_output_latency()) * 1000
        log.info("Trễ card theo Windows (%s): %.1f ms", kind, ms)
    except Exception:                        # noqa: BLE001 — chỉ để ghi nhật ký
        pass


def run_sender(tx, log):
    global ALL_VIA
    p = pyaudio.PyAudio()
    streams = []
    seen = {}                                # nguồn → lần cuối có tiếng tới
    fault = []
    apps = None                              # có giá trị khi chỉ gửi các app được chọn
    every = None                             # luồng thu mọi app cùng lúc
    heard = [time.monotonic()]               # lần cuối "tất cả" có tiếng thật, không phải số 0
    loop_name, ask_at, wrong, quiet = "", 0.0, 0, ""

    def open_input(dev, channels, sid, gain, to_stereo):
        out = OutStream(tx, sid, int(dev["defaultSampleRate"]), gain)
        boosted = []
        seen[sid] = time.monotonic()

        def cb(in_data, frame_count, time_info, status):
            try:
                if not boosted:
                    boosted.append(mmcss_boost())
                seen[sid] = time.monotonic()
                out.send(to_stereo(np.frombuffer(in_data, np.float32).reshape(-1, channels)))
            except Exception as e:           # noqa: BLE001 — không để chết luồng, báo để mở lại
                fault.append(repr(e))
            return (None, pyaudio.paContinue)
        streams.append(p.open(format=pyaudio.paFloat32, channels=channels, rate=int(dev["defaultSampleRate"]),
                              input=True, input_device_index=dev["index"],
                              frames_per_buffer=DEVICE_BLOCK_FRAMES, stream_callback=cb))
        card_latency(streams[-1], "in", log)

    try:
        if not RECEIVER_IP or not LINK_KEY:
            raise Restart("Chưa ghép với máy stream", "e_unpaired")
        retry_at = None
        mic_dev = find_mic(p) if MIC_ENABLED else None
        if mic_dev is not None:
            log.info("Mic: %s (%d Hz)", mic_dev["name"], mic_dev["defaultSampleRate"])
            open_input(mic_dev, min(2, int(mic_dev["maxInputChannels"])), S_MIC, MIC_VOLUME,
                       lambda x: mic_to_stereo(x, MIC_CHANNEL))
        elif MIC_ENABLED:
            log.warning("Không tìm thấy mic '%s' → tạm gửi riêng tiếng máy, 1 phút sau thử lại "
                        "(kiểm tra lại dây cắm hoặc chọn mic khác)", MIC_DEVICE_NAME)
            retry_at = time.monotonic() + 60

        import proc_capture
        keepalive = False
        if AUDIO_SOURCE == "custom":
            apps = proc_capture.AppCaptures(
                lambda: parse_app_list(APP_LIST), range(S_APP, MAX_STREAMS),
                lambda sid: OutStream(tx, sid, proc_capture.RATE, GAME_VOLUME).send, log, mmcss_boost)
            apps.start()
        elif not LOOPBACK_DEVICE_NAME and ALL_VIA is None and proc_capture.available():
            send = OutStream(tx, S_ALL, proc_capture.RATE, GAME_VOLUME).send

            def on_every(x):
                if x.any():
                    heard[0] = time.monotonic()
                send(x)
            every = proc_capture.ProcessCapture(os.getpid(), "tất cả", on_every, mmcss_boost, others=True)
            every.start()
            log.info("Thu mọi app, không phụ thuộc loa")
        else:
            loop_dev = find_loopback(p, log)
            if loop_dev is None:
                raise Restart("Không tìm thấy thiết bị loopback (chưa có loa/tai nghe?)", "e_noout")
            log.info("Loopback: %s (%d Hz, %d kênh)", loop_dev["name"], loop_dev["defaultSampleRate"],
                     loop_dev["maxInputChannels"])
            loop_name = loop_dev["name"]

            def on_loop(x):
                if x.any():
                    heard[:] = [time.monotonic(), True]
                return downmix_to_stereo(x)
            open_input(loop_dev, int(loop_dev["maxInputChannels"]), S_ALL, GAME_VOLUME, on_loop)
            # Loopback ngừng đưa dữ liệu khi không app nào phát tiếng: phát "im lặng tuyệt đối" ra
            # chính loa đó để giữ nhịp đều. Đây là SỐ 0, không phải tiếng mic → không lặp giọng.
            spk = find_speaker_of(p, loop_dev)
            if spk is not None:
                spk_ch = int(spk["maxOutputChannels"])
                zeros = [bytes(4 * spk_ch * 4096)]

                def on_keepalive(in_data, frame_count, time_info, status):
                    need = frame_count * spk_ch * 4
                    if need > len(zeros[0]):
                        zeros[0] = bytes(need)
                    return (zeros[0][:need], pyaudio.paContinue)
                try:
                    streams.append(p.open(format=pyaudio.paFloat32, channels=spk_ch,
                                          rate=int(spk["defaultSampleRate"]), output=True,
                                          output_device_index=spk["index"],
                                          frames_per_buffer=DEVICE_BLOCK_FRAMES * 4,    # không cần nhanh, cần nhẹ
                                          stream_callback=on_keepalive))
                    keepalive = True
                except Exception as e:       # noqa: BLE001
                    log.warning("Không mở được luồng giữ nhịp cho loa (%s) — vẫn chạy được", e)

        for s in streams:
            s.start_stream()
        log.info("Đang gửi tới %s:%d", RECEIVER_IP, UDP_PORT)
        host = socket.gethostname()
        last_log, last_sent = time.monotonic(), tx.sent
        while True:
            if STOP_EVENT.wait(0.5):
                return
            now = time.monotonic()
            if fault:
                raise Restart("Lỗi trong callback âm thanh: " + fault[0], "e_audio", fault[0])
            if S_MIC in seen and now - seen[S_MIC] > 3.0:
                raise Restart("Micro ngừng gửi dữ liệu (rút dây / đổi thiết bị?)", "e_devstop")
            if keepalive and now - seen[S_ALL] > 5.0:
                raise Restart("Loopback ngừng chạy", "e_devstop")
            if every is not None and not every.is_alive():
                log.warning("Không thu được mọi app (%s) → nghe từ loa", every.error)
                ALL_VIA = ""
                return
            if apps is None and now - heard[0] > SILENT_S and now >= ask_at and not (LOOPBACK_DEVICE_NAME and heard[1:]):
                ask_at = now + 2.0
                try:
                    name, level = proc_capture.loudest_output()
                except Exception as e:       # noqa: BLE001 — không hỏi được thì cứ thu như đang thu
                    log.warning("Không đọc được mức tiếng của loa: %r", e)
                    name, level, ask_at = "", 0.0, now + 600
                wrong = wrong + 1 if level > LOUD and name != ALL_VIA and (every is not None or name not in loop_name) else 0
                quiet = ["e_quiet", name] if LOOPBACK_DEVICE_NAME and wrong >= 3 else ""
                if wrong >= 3 and not quiet:
                    log.warning("Đang im nhưng loa '%s' có tiếng → nghe từ loa đó", name)
                    ALL_VIA = name
                    return
            if any(not s.is_active() for s in streams):
                raise Restart("Một luồng âm thanh đã dừng", "e_devstop")
            if retry_at is not None and now > retry_at:
                raise Restart("Thử tìm lại mic", "e_mic")
            names = [a[:-4] if a.endswith(".exe") else a for a in parse_app_list(APP_LIST)]
            tx.beat({"host": host, "v": PROTO,
                     "app": "@all" if apps is None else ", ".join(names) or "@none",
                     "mic": mic_dev["name"] if mic_dev is not None else "@off"}, now)
            peer = tx.remote(now)
            _publish(role="sender", connected=True, message="", remote=peer,
                     app_error=version_note(peer) or (apps.error if apps is not None else "" if heard[1:] else quiet))
            if now - last_log >= LOG_EVERY_S:
                peaks, tx.peak = dict(tx.peak), {}
                level = " · ".join("%s %.0f dB" % ({S_MIC: "mic", S_ALL: "máy"}.get(k, "app%d" % k), db(v))
                                   for k, v in sorted(peaks.items()))
                log.info("%.0f gói/s | %s | lỗi gửi %d", (tx.sent - last_sent) / (now - last_log), level, tx.send_errors)
                last_log, last_sent = now, tx.sent
    finally:
        if apps is not None:
            apps.stop()
        if every is not None:
            every.stop_flag.set()
            every.join(1)
        for s in streams:
            try:
                s.stop_stream()
                s.close()
            except Exception:                # noqa: BLE001
                pass
        try:
            p.terminate()
        except Exception:                    # noqa: BLE001
            pass


# ============================================================================
# VAI RECEIVER — chạy trên MÁY B (Streaming PC): nhận + phát cho OBS
# ============================================================================

class Delay:
    """Giữ tiếng lại một khoảng rồi mới phát. Đổi khoảng này thì trượt dần sang, không nghe tiếng bụp."""

    def __init__(self, rate):
        self.rate, self.d, self.hist = rate, 0, None         # d: số khung đang trễ; hist: đúng d khung gần nhất

    def run(self, y, n, ms):
        """y: n khung mới, None là không có gì để phát"""
        want = int(max(0.0, min(MAX_DELAY_MS, ms)) * self.rate / 1000)
        if not want and not self.d:
            return y
        if y is None:
            y = np.zeros((n, STREAM_CHANNELS), np.float32)
        x = y if self.hist is None else np.concatenate((self.hist, y))
        out = x[len(x) - self.d - n:len(x) - self.d].copy()
        if want != self.d:
            lack = want + n - len(x)
            if lack > 0:                                       # chưa có tiếng cũ tới mức đó: thêm im lặng, nối êm
                f = min(len(x), int(self.rate * 0.002))
                x = np.concatenate((np.zeros((lack, STREAM_CHANNELS), np.float32), x))
                x[lack:lack + f] *= np.linspace(0.0, 1.0, f, dtype=np.float32)[:, None]
            f = min(n, int(self.rate * 0.02))
            r = np.ones((n, 1), np.float32)
            r[:f, 0] = np.linspace(0.0, 1.0, f, dtype=np.float32)
            out = out * (1.0 - r) + x[len(x) - want - n:len(x) - want] * r
            self.d = want
        self.hist = x[len(x) - want:] if want else None
        return out


class InStream:
    """Một nguồn đang nhận: đánh số gói, che gói mất, đổ vào bộ đệm riêng."""
    FADE = np.linspace(0.0, 1.0, 96, dtype=np.float32)[:, None]

    def __init__(self, rate, out_rate):
        self.rate = rate
        self.eb = ElasticBuffer(rate, out_rate, STREAM_CHANNELS, margin_ms=JITTER_MARGIN_MS,
                                max_margin_ms=MAX_MARGIN_MS, adaptive=ADAPTIVE_MARGIN)
        self.delay = Delay(out_rate)
        self.expect = None
        self.last = None
        self.lost = self.late = 0

    def feed(self, seq, x):
        if self.expect is not None:
            gap = (seq - self.expect) & 0xFFFFFFFF
            if gap >= 0x80000000:                 # gói cũ / trùng / đến muộn → bỏ
                self.late += 1
                return
            if gap:
                self.lost += gap
                if gap <= CONCEAL_MAX_PACKETS and self.last is not None:
                    # Lấp chỗ trống: gói trước đảo ngược thời gian (nối liền mạch) + mờ dần về 0,
                    # phần còn lại im lặng. Gói thật kế tiếp fade-in 2 ms → không "tách"/"bụp".
                    n = len(self.last)
                    self.eb.push(self.last[::-1] * np.linspace(1.0, 0.0, n, dtype=np.float32)[:, None])
                    if gap > 1:
                        self.eb.push(np.zeros(((gap - 1) * n, 2), np.float32))
                    f = min(len(x), len(self.FADE))
                    x[:f] *= self.FADE[:f]
                # mất nhiều hơn: bộ đệm tự fade/đệm lại, không chèn gì
        self.expect = (seq + 1) & 0xFFFFFFFF
        self.last = x
        self.eb.push(x)


class NetReceiver(threading.Thread):
    """Luồng nhận UDP: kiểm chữ ký rồi giao gói cho đúng nguồn. mix() trộn mọi nguồn cho card phát."""

    def __init__(self, log, out_rate):
        super().__init__(daemon=True)
        self.log = log
        self.out_rate = out_rate
        self.limiter = Limiter(out_rate, LIMITER_CEILING_DB, LIMITER_RELEASE_MS)
        self.streams = {}                         # số luồng → InStream; thay cả dict khi đổi, khỏi cần khoá
        self.sock = None
        self.session = None
        self.last_rx = 0.0
        self.received = 0
        self.bad = 0
        self.fault = None
        self.alive = True
        self.out_name = ""
        self.peer = None
        self.peer_t = 0.0

    def set_output(self, name, rate):
        self.out_name = name
        if rate != self.out_rate:
            self.out_rate = rate
            self.limiter = Limiter(rate, LIMITER_CEILING_DB, LIMITER_RELEASE_MS)
        self.streams = {}

    def mix(self, n):
        out = None
        for sid, s in list(self.streams.items()):
            y = s.delay.run(s.eb.pull(n), n, MIC_DELAY_MS if sid == S_MIC else APP_DELAY_MS)
            if y is not None:
                out = y if out is None else out + y
        if out is None:
            return np.zeros((n, STREAM_CHANNELS), np.float32)
        return self.limiter.process(out)

    def prune(self, now):
        """Nguồn im hẳn 10 giây (tắt game, bỏ tick app) → bỏ khỏi bàn trộn."""
        old = [k for k, s in self.streams.items() if now - s.eb.last_push_t > 10.0]
        if old:
            self.streams = {k: s for k, s in self.streams.items() if k not in old}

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
        mmcss_boost()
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
                if not self.alive:
                    return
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
                self.handle(data, addr)
            except Exception as e:                # noqa: BLE001 — gói hỏng không làm chết luồng
                self.bad += 1
                self.fault = repr(e)

    def handle(self, data, addr):
        if (ALLOWED_SENDER_IP and addr[0] != ALLOWED_SENDER_IP) or not signed_ok(data):
            self.bad += 1                         # máy lạ: bỏ, không đụng tới bộ đệm
            return
        data = data[:-TAG]
        if data[:4] == HELLO:                     # Máy A chào: ghi tên và trả lời
            self.peer, self.peer_t = _peer_msg(data[4:]), time.monotonic()
            b = REPLY + json.dumps({"host": socket.gethostname(), "v": PROTO, "out": self.out_name}).encode("utf-8")
            self.sock.sendto(b + sign(b), addr)
            return
        magic, session, seq, frames, sid, rate = HEADER.unpack_from(data)
        if magic != MAGIC or len(data) != HEADER.size + frames * 4 or sid >= MAX_STREAMS \
                or not 8000 <= rate <= 384000:
            self.bad += 1
            return
        x = np.frombuffer(data, "<i2", offset=HEADER.size).reshape(-1, 2).astype(np.float32)
        x *= OUTPUT_GAIN / 32768.0
        self.last_rx = time.monotonic()
        self.received += 1
        if session != self.session:               # sender vừa khởi động lại
            self.log.info("Bắt đầu nhận từ %s", addr[0])
            self.session = session
            self.streams = {}
        s = self.streams.get(sid)
        if s is None or s.rate != rate:
            s = InStream(rate, self.out_rate)
            self.streams = {**self.streams, sid: s}
            self.log.info("Thêm nguồn %d (%d Hz)", sid, rate)
        s.feed(seq, x)


def find_output(p):
    api, devs = wasapi_devices(p)
    outs = [d for d in devs if d["maxOutputChannels"] > 0 and not d.get("isLoopbackDevice")]
    want = (OUTPUT_DEVICE_NAME or CABLE).lower()
    found = next((d for d in outs if want in d["name"].lower()), None)
    if found is None and not OUTPUT_DEVICE_NAME:         # không có CABLE: phát ra loa, OBS thu riêng AudioLink cũng được
        found = next((d for d in outs if d["index"] == api.get("defaultOutputDevice")), None)
    return found


def run_receiver(log, state):
    p = pyaudio.PyAudio()
    stream = None
    try:
        dev = find_output(p)
        if dev is None:
            raise Restart(f"Không tìm thấy thiết bị phát chứa '{OUTPUT_DEVICE_NAME}' "
                          f"(đã cài VB-Audio Virtual Cable chưa?)", *(("e_nodev", OUTPUT_DEVICE_NAME) if OUTPUT_DEVICE_NAME else ("e_noout",)))
        out_rate = int(dev["defaultSampleRate"])
        dev_ch = int(dev["maxOutputChannels"])
        log.info("Phát vào: %s (%d Hz, %d kênh)", dev["name"], out_rate, dev_ch)
        if out_rate != STREAM_RATE:
            log.warning("Thiết bị đang ở %d Hz → tự resample. Nên đặt CABLE Input về 48000 Hz.", out_rate)

        net = state.get("net")
        if net is None:
            net = NetReceiver(log, out_rate)
            net.open()                            # báo lỗi ngay nếu cổng bị chiếm
            net.start()
            state["net"] = net
        net.set_output(dev["name"], out_rate)

        cb_state = {"t": time.monotonic(), "error": None}
        silence = {"b": bytes(4 * dev_ch * 4096)}

        mmcss_o = {"h": None}

        def on_out(in_data, frame_count, time_info, status):
            try:
                if mmcss_o["h"] is None:
                    mmcss_o["h"] = mmcss_boost() or True
                cb_state["t"] = time.monotonic()
                y = net.mix(frame_count)
                if dev_ch == 2:
                    return (y.tobytes(), pyaudio.paContinue)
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
        card_latency(stream, "out", log)
        log.info("Đang nghe UDP cổng %d", LISTEN_PORT)

        last_log, last_rx_count = time.monotonic(), net.received
        waiting_logged = False
        temporary = not OUTPUT_DEVICE_NAME and CABLE.lower() not in dev["name"].lower()      # đang phát tạm ra loa
        look_at = last_log + 15
        while True:
            if STOP_EVENT.wait(0.5):
                return
            now = time.monotonic()
            if cb_state["error"]:
                raise Restart("Lỗi trong callback phát: " + cb_state["error"], "e_audio", cb_state["error"])
            if now - cb_state["t"] > 2.0 or not stream.is_active():
                raise Restart("Thiết bị phát ngừng chạy", "e_devstop")
            if net.fault:
                log.warning("Mạng: %s", net.fault)
                net.fault = None
            if temporary and now >= look_at:
                look_at = now + 15
                try:
                    import proc_capture
                    if any(CABLE.lower() in n.lower() for n in proc_capture.list_devices()["outs"]):
                        log.info("Vừa thấy CABLE → chuyển sang CABLE")
                        return
                except Exception as e:           # noqa: BLE001 — không hỏi được thì cứ phát ra loa
                    log.warning("Không đọc được danh sách loa: %r", e)
                    temporary = False
            idle = now - net.last_rx if net.last_rx else None
            if (idle is None or idle > 3.0) and not waiting_logged:
                log.info("Đang chờ dữ liệu từ sender... (kiểm tra IP / tường lửa nếu lâu)")
                waiting_logged = True
            elif idle is not None and idle < 1.0:
                waiting_logged = False
            net.prune(now)
            peer = net.peer if net.peer and now - net.peer_t < PEER_TIMEOUT_S else None
            _publish(role="receiver", connected=True, message="", remote=peer, app_error=version_note(peer))
            if now - last_log >= LOG_EVERY_S:
                parts = []
                for k, src in sorted(net.streams.items()):
                    q = src.eb.stats()
                    parts.append("nguồn %d: đệm %.1f ms (biên %.1f) bù %+.0f ppm rách %d tràn %d mất %d muộn %d" % (
                        k, q["fill_ms"], q["margin_ms"], q["ppm"], q["underruns"], q["overflows"], src.lost, src.late))
                log.info("%.0f gói/s | hỏng %d | %s", (net.received - last_rx_count) / (now - last_log), net.bad,
                         " | ".join(parts) or "chưa có nguồn")
                last_log, last_rx_count = now, net.received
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
            if STOP_EVENT.wait(0.2):
                break
            continue                         # tự đổi loa, không phải lỗi: mở lại ngay cho tiếng khỏi ngắt lâu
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
    sys.stdout.reconfigure(errors="replace")
    list_devices()
