# -*- coding: utf-8 -*-
"""
link.py — tìm máy trong LAN, ghép bằng mã 6 số, nối lại máy đã ghép.

GHÉP LẦN ĐẦU: hai máy trao khoá Diffie-Hellman (nhóm 14, RFC 3526), có cam kết trước nên
kẻ đứng giữa không chọn được mã. Cả hai hiện CÙNG một mã; máy được mời phải bấm Xác nhận
trong 30 giây. Mã khác nhau = có người chen vào.
CÁC LẦN SAU: hai máy chứng minh còn giữ khoá cũ, không cần mã. Mỗi lần nối sinh một khoá
riêng để ký từng gói tiếng, nên máy lạ không chèn tiếng vào được.
"""

import hashlib
import hmac
import json
import os
import queue
import secrets
import socket
import threading
import time

PORT = 50554
MAGIC = b"ALKD"
CONFIRM_S = 30.0
STEP_S = 6.0
RESEND_S = 0.5
PEER_TTL_S = 4.0
LOST_S = 6.0
MUTE_S = 60.0

_P = int("FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74"
         "020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F1437"
         "4FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
         "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF05"
         "98DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356208552BB"
         "9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
         "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF695581718"
         "3995497CEA956AE515D2261898FA051015728E5A8AACAA68FFFFFFFFFFFFFFFF", 16)


def _hash(*parts):
    h = hashlib.sha256()
    for p in parts:
        b = p if isinstance(p, bytes) else str(p).encode("utf-8")
        h.update(len(b).to_bytes(4, "big") + b)
    return h.digest()


def _mac(key, *parts):
    return hmac.new(key, _hash(*parts), hashlib.sha256).hexdigest()


def _same(a, b):
    return hmac.compare_digest(str(a).encode(), str(b).encode())


def other_role(r):
    return "receiver" if r == "sender" else "sender"


class Link(threading.Thread):
    """Mọi trạng thái chỉ do MỘT luồng này sửa; giao diện gửi lệnh qua hàng đợi."""

    def __init__(self, path, host, get_role, on_up, on_down, on_change,
                 is_linked=lambda: True, get_ip=lambda: "", bind="", port=PORT):
        super().__init__(daemon=True)
        self.path, self.host = path, (host or "PC")[:40]
        self.get_role, self.on_up, self.on_down = get_role, on_up, on_down
        self.on_change, self.is_linked, self.get_ip = on_change, is_linked, get_ip
        self.bind_ip, self.port = bind, port
        self.store = {"id": secrets.token_hex(8), "auto": False, "peers": {}}
        try:
            with open(path, encoding="utf-8") as f:
                self.store.update(json.load(f))
        except (OSError, ValueError):
            pass
        self.id = self.store["id"]
        self.sock = None
        self.cmds = queue.Queue()
        self.alive_ = True
        self.found = {}          # id → {host, ip, t}
        self.pair = None         # đang ghép bằng mã
        self.join_ = None        # đang nối lại máy đã ghép
        self.pending = {}        # id → lời mời nối đang chờ chứng minh khoá
        self.peer = None         # máy đang nối
        self.last_done = None
        self.muted = {}
        self.note = ""           # [mã, tên máy]; giao diện tự dịch
        self.t_hi = self.t_retry = 0.0
        self.t_ok = time.monotonic()
        self.state = {"peers": [], "pair": None, "peer": None, "busy": "", "note": ""}

    # ------------------------------------------------------- giao diện gọi
    def cmd(self, name, *args):
        self.cmds.put((name, args))
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:                      # đánh thức luồng đang chờ mạng
            s.sendto(b"!", (self.bind_ip or "127.0.0.1", self.port))
        except OSError:
            pass
        finally:
            s.close()

    # ------------------------------------------------------- nền
    def _save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.store, f)
            os.replace(tmp, self.path)
        except OSError:
            self.note = ["n_save", ""]

    def _open(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.bind((self.bind_ip, self.port))
        except OSError:
            s.close()
            raise
        self.sock = s
        if self.note and self.note[0] == "n_port":
            self.note = ""

    def _send(self, ip, t, **kw):
        kw.update(t=t, id=self.id)
        try:
            self.sock.sendto(MAGIC + json.dumps(kw).encode("utf-8"), (ip, self.port))
        except OSError:
            pass

    def run(self):
        while self.alive_:
            data = addr = None
            try:
                if self.sock is None:
                    self._open()
                self.sock.settimeout(0.25 if self.pair or self.join_ else 1.0)
                data, addr = self.sock.recvfrom(4096)
            except (socket.timeout, ConnectionResetError):
                pass
            except OSError:
                if self.sock:
                    self.sock.close()
                self.sock = None
                self.note = ["n_port", str(self.port)]
                time.sleep(1.0)
            try:
                while True:
                    name, args = self.cmds.get_nowait()
                    getattr(self, "_do_" + name)(*args)
            except queue.Empty:
                pass
            if self.sock is None:
                self._publish()
                continue
            if data and data[:4] == MAGIC:
                try:
                    m = json.loads(data[4:].decode("utf-8"))
                    fn = getattr(self, "_on_" + str(m.get("t")), None)
                    if fn and isinstance(m.get("id"), str) and len(m["id"]) == 16 and m["id"] != self.id:
                        fn(m, addr[0], time.monotonic())
                except (ValueError, KeyError, TypeError, AttributeError):
                    pass              # gói lạ hoặc hỏng: bỏ qua
            self._tick(time.monotonic())
            self._publish()

    def close(self):
        self.alive_ = False
        self.cmd("wake")

    def _do_wake(self):
        pass

    def _publish(self):
        p, now = self.pair, time.monotonic()
        pair = None
        if p and p.get("code") and p["step"] in ("wait", "ask", "ok"):
            pair = {"sid": p["sid"], "ask": p["mode"] == "resp", "host": p["host"], "code": p["code"],
                    "sent": p["step"] == "ok", "left": max(0.0, round(p["show_until"] - now, 1))}
        st = {
            "peers": [{"id": i, "host": f["host"], "ip": f["ip"], "paired": i in self.store["peers"]}
                      for i, f in sorted(self.found.items(), key=lambda x: x[1]["host"].lower())],
            "pair": pair,
            "peer": {"id": self.peer["id"], "host": self.peer["host"]} if self.peer else None,
            "busy": (p or self.join_ or {}).get("id", ""),
            "note": self.note,
        }
        def key(s):
            q = dict(s)
            q["pair"] = {k: v for k, v in s["pair"].items() if k != "left"} if s["pair"] else None
            return q
        changed = key(st) != key(self.state)
        self.state = st
        if changed:
            self.on_change(st)

    def _broadcast(self):
        ips = {"255.255.255.255"}
        try:                      # máy có nhiều card mạng: phát ra từng mạng
            for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
                if not ip.startswith(("127.", "169.254.")):
                    ips.add(ip.rsplit(".", 1)[0] + ".255")
        except OSError:
            pass
        extra = (self.get_ip() or "").strip()
        if extra:
            ips.add(extra)
        for rec in self.store["peers"].values():
            if rec.get("ip"):
                ips.add(rec["ip"])
        for ip in ips:
            self._send(ip, "hi", host=self.host)

    def _tick(self, now):
        for i in [i for i, f in self.found.items() if now - f["t"] > PEER_TTL_S]:
            del self.found[i]
        lost = False
        if self.peer:
            if self.is_linked():
                self.t_ok = now
            lost = now - self.t_ok > LOST_S
        if (not self.peer and now - self.t_hi >= 1.0) or (lost and now - self.t_hi >= 2.0):
            self.t_hi = now
            self._broadcast()
        # tự nối lại máy đã ghép (sau khi khởi động lại, đổi IP, rớt mạng)
        if not self.pair and not self.join_ and self.store["auto"] and (lost or not self.peer) \
                and now - self.t_retry > (10.0 if lost else 3.0):
            want = self.peer["id"] if self.peer else self.store.get("last")
            if want in self.found and want in self.store["peers"]:
                self.t_retry = now
                self._join(want, now, manual=False)
        j = self.join_
        if j:
            if now > j["until"]:
                self.join_ = None
                if j["manual"]:
                    self.note = ["n_noreply", j["host"]]
            elif now - j["t"] >= RESEND_S:
                self._join_send(now)
        p = self.pair
        if p:
            if now > p["until"]:
                self._send(p["ip"], "no", sid=p["sid"], why="timeout")
                self.pair = None
                self.note = ["n_timeout" if p.get("code") else "n_noreply", p["host"]]
            elif now - p["t"] >= RESEND_S and p["step"] in ("p1", "p3", "ok"):
                self._pair_send(now)

    # ------------------------------------------------------- tìm máy
    def _on_hi(self, m, ip, now):
        host = str(m.get("host", ""))[:40] or ip
        if self.peer and m["id"] not in self.store["peers"]:
            return                     # đang nối: không lộ mình với máy lạ
        self.found[m["id"]] = {"host": host, "ip": ip, "t": now}
        if not m.get("r"):
            self._send(ip, "hi", host=self.host, r=1)

    # ------------------------------------------------------- lệnh
    def _do_connect(self, pid):
        now = time.monotonic()
        f = self.found.get(pid)
        if not f:
            self.note = ["n_gone", ""]
            return
        if self.pair or (self.peer and self.peer["id"] != pid):
            return
        self.note = ""
        if pid in self.store["peers"]:
            self._join(pid, now, manual=True)
        else:
            self._pair_start(pid, f, now)

    def _do_rejoin(self):              # đổi vai khi đang nối: báo máy kia đổi theo
        if self.peer:
            pid = self.peer["id"]
            self.found.setdefault(pid, {"host": self.peer["host"], "ip": self.peer["ip"], "t": time.monotonic()})
            self._join(pid, time.monotonic(), manual=True)

    def _do_confirm(self, sid, yes):
        p, now = self.pair, time.monotonic()
        if not p or p["mode"] != "resp" or p["step"] != "ask" or p["sid"] != sid:
            return
        if yes:
            p.update(step="ok", until=now + STEP_S)
            self._pair_send(now)
        else:
            self.muted[p["ip"]] = now + MUTE_S
            self._send(p["ip"], "no", sid=sid, why="deny")
            self.pair = None

    def _do_cancel(self):
        if self.pair:
            self._send(self.pair["ip"], "no", sid=self.pair["sid"], why="cancel")
        self.pair = self.join_ = None

    def _do_disconnect(self):
        self.join_ = None
        self.store["auto"] = False
        self._save()
        if self.peer:
            for _ in range(3):
                self._send(self.peer["ip"], "bye", m=_mac(self.peer["skey"], "bye", self.id))
            self.peer = None
            self.on_down()

    def _do_forget(self):
        self._do_disconnect()
        self.store["peers"] = {}
        self._save()

    # ------------------------------------------------------- ghép bằng mã
    def _pair_start(self, pid, f, now):
        priv = secrets.randbits(256) | (1 << 255)
        pub, n = "%x" % pow(2, priv, _P), secrets.token_hex(16)
        self.pair = {"mode": "init", "id": pid, "host": f["host"], "ip": f["ip"], "sid": secrets.token_hex(8),
                     "step": "p1", "priv": priv, "pub": pub, "n": n, "t": 0.0, "until": now + STEP_S}
        self._pair_send(now)

    def _pair_send(self, now):
        p = self.pair
        p["t"] = now
        if p["step"] == "p1":
            self._send(p["ip"], "p1", sid=p["sid"], host=self.host, c=_hash(p["pub"], p["n"]).hex())
        elif p["step"] == "p3":
            self._send(p["ip"], "p3", sid=p["sid"], pub=p["pub"], n=p["n"])
        elif p["step"] == "ok":
            self._send(p["ip"], "ok", sid=p["sid"], m=_mac(p["key"], "ok", p["sid"]))

    def _pair_finish_key(self, p, pub, n):
        """Tính khoá chung và mã 6 số. a = máy mời, b = máy được mời."""
        y = int(str(pub), 16)
        if not 2 <= y <= _P - 2:
            raise ValueError("khoá không hợp lệ")
        a, b = ((p["pub"], p["n"]), (str(pub), str(n)))
        ida, idb = self.id, p["id"]
        if p["mode"] == "resp":
            a, b, ida, idb = b, a, idb, ida
        shared = pow(y, p["priv"], _P).to_bytes(256, "big")
        p["key"] = _hash("key", shared, *a, *b, ida, idb)
        num = int.from_bytes(_hash("code", *a, *b, ida, idb)[:8], "big") % 1000000
        p["code"] = "%06d" % num

    def _on_p1(self, m, ip, now):
        sid = str(m["sid"])[:16]
        p = self.pair
        if p and p["mode"] == "resp" and p["sid"] == sid:
            if p["step"] == "p2":
                self._send(ip, "p2", sid=sid, pub=p["pub"], n=p["n"])
            return
        if p and p["mode"] == "init" and p["id"] == m["id"] and p["step"] == "p1":
            if self.id < m["id"]:
                return                 # hai bên cùng bấm: id nhỏ hơn làm máy mời
            p = self.pair = None
        if self.peer or p or self.join_:
            self._send(ip, "no", sid=sid, why="busy")
            return
        if self.muted.get(ip, 0) > now:
            self._send(ip, "no", sid=sid, why="deny")
            return
        priv = secrets.randbits(256) | (1 << 255)
        self.pair = {"mode": "resp", "id": m["id"], "host": str(m.get("host", ""))[:40] or ip, "ip": ip,
                     "sid": sid, "step": "p2", "c": str(m["c"]), "priv": priv,
                     "pub": "%x" % pow(2, priv, _P), "n": secrets.token_hex(16), "t": now, "until": now + STEP_S}
        self.note = ""
        self._send(ip, "p2", sid=sid, pub=self.pair["pub"], n=self.pair["n"])

    def _mine(self, m, mode):
        p = self.pair
        return p if p and p["mode"] == mode and p["sid"] == m["sid"] and p["id"] == m["id"] else None

    def _on_p2(self, m, ip, now):
        p = self._mine(m, "init")
        if p and p["step"] == "p1":
            self._pair_finish_key(p, m["pub"], m["n"])
            p.update(step="p3", until=now + STEP_S)
            self._pair_send(now)

    def _on_p3(self, m, ip, now):
        p = self._mine(m, "resp")
        if not p:
            return
        if p["step"] == "p2":
            if not _same(_hash(str(m["pub"]), str(m["n"])).hex(), p["c"]):
                self.pair = None
                return
            self._pair_finish_key(p, m["pub"], m["n"])
            p.update(step="ask", until=now + CONFIRM_S, show_until=now + CONFIRM_S)
        self._send(ip, "p4", sid=p["sid"])

    def _on_p4(self, m, ip, now):
        p = self._mine(m, "init")
        if p and p["step"] == "p3":
            p.update(step="wait", until=now + CONFIRM_S + STEP_S, show_until=now + CONFIRM_S)

    def _remember(self, p):
        self.store["peers"][p["id"]] = {"host": p["host"], "ip": p["ip"], "key": p["key"].hex()}
        self._save()

    def _on_ok(self, m, ip, now):
        if self.last_done and self.last_done[0] == m["sid"]:
            self._send(ip, "done", sid=m["sid"], m=self.last_done[1])
            return
        p = self._mine(m, "init")
        if p and p["step"] == "wait" and _same(m["m"], _mac(p["key"], "ok", p["sid"])):
            self._remember(p)
            self.last_done = (p["sid"], _mac(p["key"], "done", p["sid"]))
            self._send(ip, "done", sid=p["sid"], m=self.last_done[1])
            self.pair = None
            self.found[p["id"]] = {"host": p["host"], "ip": ip, "t": now}
            self._join(p["id"], now + RESEND_S, manual=True)

    def _on_done(self, m, ip, now):
        p = self._mine(m, "resp")
        if p and p["step"] == "ok" and _same(m["m"], _mac(p["key"], "done", p["sid"])):
            self._remember(p)
            self.pair = None

    def _on_no(self, m, ip, now):
        p = self.pair
        if p and p["sid"] == m.get("sid") and p["id"] == m["id"]:
            self.pair = None
            self.note = [{"deny": "n_deny", "busy": "n_busy", "cancel": "n_cancel"}.get(m.get("why"), "n_late"), p["host"]]
        j = self.join_
        if j and j["na"] == m.get("sid") and j["id"] == m["id"]:
            self.join_ = None
            if m.get("why") == "unknown":
                if j["manual"] and not self.peer:   # máy kia đã quên mình: ghép lại bằng mã
                    self._pair_start(j["id"], {"host": j["host"], "ip": j["ip"]}, now)
            elif j["manual"]:
                self.note = ["n_busy", j["host"]]

    # ------------------------------------------------------- nối máy đã ghép
    def _join(self, pid, now, manual):
        f = self.found[pid]
        self.join_ = {"id": pid, "host": f["host"], "ip": f["ip"], "key": bytes.fromhex(self.store["peers"][pid]["key"]),
                      "na": secrets.token_hex(8), "role": self.get_role(), "step": "cn", "t": now,
                      "until": now + STEP_S, "manual": manual}
        if now <= time.monotonic():       # ngay sau khi ghép thì chờ một nhịp cho máy kia lưu khoá
            self._join_send(now)

    def _join_send(self, now):
        j = self.join_
        j["t"] = now
        if j["step"] == "cn":
            self._send(j["ip"], "cn", na=j["na"], role=j["role"], host=self.host,
                       m=_mac(j["key"], "cn", self.id, j["na"], j["role"]))
        else:
            self._send(j["ip"], "cf", nb=j["nb"], m=_mac(j["key"], "cf", j["na"], j["nb"], j["role"]))

    def _on_cn(self, m, ip, now):
        pid, na = m["id"], str(m["na"])
        if self.peer and self.peer["id"] != pid:
            self._send(ip, "no", sid=na, why="busy")
            return
        rec = self.store["peers"].get(pid)
        if not rec or not _same(m["m"], _mac(bytes.fromhex(rec["key"]), "cn", pid, na, m["role"])):
            if not (self.pair and self.pair["id"] == pid):    # đang chờ "done" thì khoá sắp có
                self._send(ip, "no", sid=na, why="unknown")
            return
        if self.join_ and self.join_["id"] == pid:
            if self.id < pid:
                return
            self.join_ = None
        q = self.pending.get(pid)
        if not q or q["na"] != na:
            q = self.pending[pid] = {"na": na, "nb": secrets.token_hex(8), "role": str(m["role"]), "used": False,
                                     "host": str(m.get("host", ""))[:40] or ip}
        self._send(ip, "cr", na=na, nb=q["nb"], m=_mac(bytes.fromhex(rec["key"]), "cr", na, q["nb"]))

    def _on_cr(self, m, ip, now):
        j = self.join_
        if j and j["step"] == "cn" and j["id"] == m["id"] and j["na"] == m["na"] \
                and _same(m["m"], _mac(j["key"], "cr", j["na"], m["nb"])):
            j.update(step="cf", nb=str(m["nb"]), ip=ip, until=now + STEP_S)
            self._join_send(now)

    def _on_cf(self, m, ip, now):
        pid, q = m["id"], self.pending.get(m["id"])
        rec = self.store["peers"].get(pid)
        if not q or not rec or q["nb"] != m["nb"]:
            return
        key = bytes.fromhex(rec["key"])
        if not _same(m["m"], _mac(key, "cf", q["na"], q["nb"], q["role"])):
            return
        self._send(ip, "ck", nb=q["nb"], m=_mac(key, "ck", q["na"], q["nb"]))
        if not q["used"]:
            q["used"] = True
            self._up(pid, q["host"], ip, key, q, other_role(q["role"]), now)

    def _on_ck(self, m, ip, now):
        j = self.join_
        if j and j["step"] == "cf" and j["id"] == m["id"] and _same(m["m"], _mac(j["key"], "ck", j["na"], j["nb"])):
            self.join_ = None
            self._up(j["id"], j["host"], ip, j["key"], j, j["role"], now)

    def _up(self, pid, host, ip, key, q, role, now):
        skey = _hash("audio", key, q["na"], q["nb"])
        self.peer = {"id": pid, "host": host, "ip": ip, "skey": skey}
        self.pair, self.note, self.t_ok = None, "", now
        self.store["peers"][pid].update(host=host, ip=ip)
        self.store.update(auto=True, last=pid)
        self._save()
        self.on_up(role, ip, skey)

    def _on_bye(self, m, ip, now):
        if self.peer and self.peer["id"] == m["id"] and _same(m["m"], _mac(self.peer["skey"], "bye", m["id"])):
            self.note = ["n_bye", self.peer["host"]]
            self.peer = None
            self.store["auto"] = False
            self._save()
            self.on_down()
