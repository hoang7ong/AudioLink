# -*- coding: utf-8 -*-
"""Tạo bộ cài AudioLink-Setup.exe. Chạy: python tools/build.py (GitHub Actions cũng dùng file này).

Mọi chi tiết ghi vào build-log.txt. Chữ in ra màn hình không dấu để cmd nào cũng hiện đúng.
"""

import os
import shutil
import subprocess
import sys
import time

import msix

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(ROOT, "build-log.txt")
EXE = os.path.join(ROOT, "dist", "AudioLink", "AudioLink.exe")
SETUP = os.path.join(ROOT, "Output", "AudioLink-Setup.exe")
SPARE = "3.13"                    # bản Python dự phòng nếu bản đang có quá mới cho PyInstaller
CI = bool(os.environ.get("GITHUB_ACTIONS"))
VERSION = os.environ.get("APP_VERSION") or "0.0.0"      # GitHub Actions đặt số bản


class Fail(Exception):
    pass


def say(text):
    print(text, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(text + "\n")


def run(cmd, timeout=None):
    """Chạy lệnh, ghi hết đầu ra vào log. Trả về mã thoát."""
    with open(LOG, "a", encoding="utf-8") as f:
        f.write("\n> %s\n" % " ".join(cmd))
        f.flush()
        try:
            return subprocess.run(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL, timeout=timeout).returncode
        except (OSError, subprocess.TimeoutExpired) as e:
            f.write("%r\n" % e)
            return 1


def tail(n=15):
    with open(LOG, encoding="utf-8", errors="replace") as f:
        return "".join(f.readlines()[-n:])


def version_file():
    """Ghi rõ tên app, tác giả, số bản vào file exe để Windows và phần mềm khác nhận ra."""
    nums = tuple(int(x) for x in (VERSION.split(".") + ["0"] * 4)[:4])
    info = [("CompanyName", "Long"), ("ProductName", "AudioLink"), ("FileDescription", "AudioLink"),
            ("OriginalFilename", "AudioLink.exe"), ("FileVersion", VERSION), ("ProductVersion", VERSION)]
    path = os.path.join(ROOT, "build", "version.txt")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("VSVersionInfo(ffi=FixedFileInfo(filevers=%r, prodvers=%r), kids=[StringFileInfo([StringTable("
                "'040904B0', [%s])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])" % (
                    nums, nums, ", ".join("StringStruct(%r, %r)" % kv for kv in info)))
    return path


def app_version():
    """Số bản nằm trong app, để updater.py so với bản mới nhất."""
    path = os.path.join(ROOT, "build", "app-version.txt")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="ascii") as f:
        f.write(VERSION)
    return path


def build_exe():
    say("[1/3] Cai thu vien (lan dau mat vai phut)...")
    if run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
            "-r", os.path.join("tools", "requirements.txt"), "pyinstaller"]):
        raise Fail("Cai thu vien that bai")

    # chỉ bản Store cần: thiếu thì vẫn ra bộ cài thường
    winrt = run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check"] + msix.WINRT) == 0
    say("[2/3] Dong goi AudioLink.exe (1-3 phut)...")
    if os.path.exists(EXE):
        try:
            os.remove(EXE)
        except OSError:
            raise Fail("AudioLink.exe dang chay. Tat app roi thu lai")
    # dạng thư mục: mở nhanh, chỉ một tiến trình, không bung file ra thư mục tạm mỗi lần chạy
    # gọi qua "python -m" vì lệnh pyinstaller thường không có trong PATH
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--noconsole", "--noupx",
            "--name", "AudioLink", "--specpath", "build",
            "--version-file", version_file(), "--exclude-module", "tkinter",
            "--icon", os.path.join(ROOT, "src", "audiolink.ico"),
            "--add-data", os.path.join(ROOT, "src", "ui.html") + os.pathsep + ".",
            "--add-data", os.path.join(ROOT, "src", "audiolink.ico") + os.pathsep + ".",
            "--add-data", app_version() + os.pathsep + ".",
            "--collect-all", "pyaudiowpatch", "--collect-all", "webview",
            "--hidden-import", "audiolink", "--hidden-import", "proc_capture", "--hidden-import", "link",
            "--hidden-import", "updater", "--hidden-import", "msstore", "--hidden-import", "minitray", "--collect-data", "certifi",
            os.path.join("src", "AudioLink.pyw")]
    extra = ["--collect-all", "winrt"] + [x for m in ("windows.foundation", "windows.foundation.collections", "windows.applicationmodel",
                                                      "windows.applicationmodel.activation") for x in ("--hidden-import", "winrt." + m)]
    if (not winrt or run(cmd[:-1] + extra + cmd[-1:])) and run(cmd) or not os.path.exists(EXE):      # vướng phần của Store thì bỏ nó
        raise Fail("Dong goi AudioLink.exe that bai")
    return selftest()


def selftest():
    """Mở thử file exe ở chế độ tự kiểm tra: đủ thư viện, giao diện, icon chưa."""
    out = os.path.join(ROOT, "build", "selftest.txt")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if os.path.exists(out):
        os.remove(out)
    run([EXE, "--selftest", out], timeout=180)
    text = "khong co ket qua"
    if os.path.exists(out):
        with open(out, encoding="utf-8") as f:
            text = f.read().strip()
    if text == "OK":
        say("      Tu kiem tra AudioLink.exe: OK")
        if CI:                    # trên máy thật thì thôi, khỏi mở cửa sổ và đụng cấu hình
            probe_window()
            probe_window("--selftest-quiet", "Mo tu khay")
        return True
    say("[!] CANH BAO: AudioLink.exe chua qua duoc buoc tu kiem tra:\n" + text)
    if CI:                        # bản phát hành thì phải chạy được, không cho qua
        raise Fail("AudioLink.exe khong qua buoc tu kiem tra")
    return False


def probe_window(flag="--selftest-window", name="Thu cua so"):
    """Mở cửa sổ thật, thử nút X và Exit. Chỉ ghi lại kết quả, không chặn việc phát hành."""
    out = os.path.join(ROOT, "build", "window.txt")
    if os.path.exists(out):
        os.remove(out)
    code = run([EXE, flag, out], timeout=120)
    text = "khong co ket qua"
    if os.path.exists(out):
        with open(out, encoding="utf-8") as f:
            text = f.read().strip()
    bad = code or "SAI" in text or "mang=ok" not in text and "mo-lai=ok" not in text
    say("      %s%s (ma thoat %s): %s" % ("CANH BAO: " if bad else "", name, code, text))


def find_iscc():
    found = shutil.which("iscc")
    if found:
        return found
    for var, sub in (("ProgramFiles(x86)", ""), ("ProgramFiles", ""), ("LOCALAPPDATA", "Programs")):
        base = os.environ.get(var)
        for name in ("Inno Setup 6", "Inno Setup 7"):
            path = os.path.join(base or "", sub, name, "ISCC.exe")
            if base and os.path.exists(path):
                return path
    return None


def build_setup():
    say("[3/3] Tao bo cai...")
    iscc = find_iscc()
    if not iscc:
        say("      Chua co Inno Setup, dang tu cai. Windows hoi thi bam Yes...")
        if CI:
            run(["choco", "install", "innosetup", "-y", "--no-progress"])
        else:
            run(["winget", "install", "-e", "--id", "JRSoftware.InnoSetup", "--silent",
                 "--accept-package-agreements", "--accept-source-agreements"])
        iscc = find_iscc()
    if not iscc:
        raise Fail("Khong tu cai duoc Inno Setup. Tai o jrsoftware.org/isdl.php roi chay lai.\n"
                   "    Trong luc do co the dung thu muc dist\\AudioLink")
    if os.path.exists(SETUP):
        os.remove(SETUP)
    if run([iscc, "/DAppVer=" + VERSION, os.path.join("tools", "installer.iss")]) or not os.path.exists(SETUP):
        raise Fail("Inno Setup bao loi")


def app_pids():
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq AudioLink.exe", "/FO", "CSV", "/NH"],
                       capture_output=True, text=True, errors="replace")
    return {x.split('","')[1] for x in r.stdout.splitlines() if x.startswith('"AudioLink.exe"')}


def probe_update():
    """GitHub Actions: cài thật, bảo app tự cập nhật bằng chính bộ cài này, xem nó có tự mở lại không."""
    app = os.path.join(os.environ["LOCALAPPDATA"], "Programs", "AudioLink")
    exe = os.path.join(app, "AudioLink.exe")
    result = "SAI: khong cai duoc"
    if run([SETUP, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER"], timeout=180) == 0 and os.path.exists(exe):
        first = str(subprocess.Popen([exe, "--selftest-update", SETUP]).pid)
        result, end = "SAI: app khong tu mo lai", time.time() + 150
        while time.time() < end:
            time.sleep(2)
            now = app_pids()
            if now and first not in now:
                result = "ok"
                break
    run(["taskkill", "/F", "/IM", "AudioLink.exe"])
    time.sleep(3)
    if os.path.exists(os.path.join(app, "unins000.exe")):
        run([os.path.join(app, "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], timeout=120)
    say("      %sThu tu cap nhat: %s" % ("" if result == "ok" else "CANH BAO: ", result))


def probe_two_copies():
    """GitHub Actions: máy còn bản cài cho mọi người thì cài bản riêng tôi phải dọn bản kia, và vẫn mở cùng Windows."""
    import winreg
    key = r"Software\Microsoft\Windows\CurrentVersion\Run"
    new = os.path.join(os.environ["LOCALAPPDATA"], "Programs", "AudioLink")
    quiet = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
    run([SETUP] + quiet + ["/ALLUSERS", "/TASKS=autostart"], timeout=180)
    old = next((p for p in (os.path.join(os.environ[v], "AudioLink") for v in ("ProgramFiles", "ProgramFiles(x86)")) if os.path.exists(p)), "")
    run([SETUP] + quiet + ["/CURRENTUSER", "/MERGETASKS=!autostart"], timeout=240)
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            auto = winreg.QueryValueEx(k, "AudioLink")[0]
    except OSError:
        auto = ""
    good = old and not os.path.exists(os.path.join(old, "AudioLink.exe")) and os.path.exists(os.path.join(new, "AudioLink.exe")) \
        and new.lower() in auto.lower()
    if os.path.exists(os.path.join(new, "unins000.exe")):
        run([os.path.join(new, "unins000.exe")] + quiet, timeout=120)
    say("      %sDon ban cu: %s" % ("" if good else "CANH BAO: ", "ok" if good else "SAI (cu: %s, tu mo: %s)" % (old or "khong cai duoc", auto)))


def main():
    sys.stdout.reconfigure(errors="replace")      # cmd cũ không in được chữ có dấu
    spare = "--spare" in sys.argv
    if not spare:
        open(LOG, "w", encoding="utf-8").close()
    say("Python %s" % sys.version.split()[0])
    try:
        good = False
        try:
            good = build_exe()
        except Fail as e:
            if spare or CI or "dang chay" in str(e):
                raise
            say("[!] %s" % e)
        if not good and not spare and not CI and sys.version_info[:2] != tuple(map(int, SPARE.split("."))):
            # Python quá mới thường là lý do: tự cài thêm bản dự phòng, không đụng bản đang dùng
            say("    Thu lai bang Python %s..." % SPARE)
            run(["py", "install", SPARE])
            if run(["py", "-" + SPARE, "--version"]) == 0:
                return subprocess.run(["py", "-" + SPARE, os.path.abspath(__file__), "--spare"], cwd=ROOT).returncode
        if not os.path.exists(EXE):
            raise Fail("Khong tao duoc AudioLink.exe")
        build_setup()
        if CI:
            probe_update()
            probe_two_copies()
        try:
            if msix.build(run, say, os.path.dirname(EXE), VERSION) and CI:
                msix.probe(run, say)
        except Exception as e:        # noqa: BLE001 — bộ cài thường đã xong, đừng để bản Store làm hỏng
            say("Store: SAI %r" % e)
    except Fail as e:
        print("\n----- cuoi build-log.txt -----\n" + tail().encode("ascii", "replace").decode())
        say("\n[X] %s" % e)
        return 1
    say("\nXONG: Output\\AudioLink-Setup.exe" + ("" if good else "  (co canh bao, xem o tren)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
