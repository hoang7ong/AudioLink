# -*- coding: utf-8 -*-
"""Đẩy AudioLink lên GitHub (kho riêng tư), chờ GitHub tạo bộ cài rồi tải về Output.

DAY-LEN-GITHUB.bat chạy file này. Đăng nhập diễn ra trên trang GitHub trong trình duyệt,
file này không thấy và không lưu mật khẩu.
"""

import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "AudioLink"
SETUP = os.path.join(ROOT, "Output", "AudioLink-Setup.exe")
SECRET = ("may-da-ghep.json", "audiolink.ini", "audiolink_app.log")   # khoá ghép máy, cấu hình riêng


class Fail(Exception):
    pass


def call(*cmd):
    """Chạy và cho hiện ra màn hình. Trả về mã thoát."""
    return subprocess.run(cmd, cwd=ROOT).returncode


def read(*cmd):
    """Chạy và lấy đầu ra; lỗi thì trả None."""
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return (r.stdout + r.stderr).strip() if r.returncode == 0 else None


def need(exe, package, *folders):
    for d in folders:
        d = os.path.expandvars(d)
        if d not in os.environ["PATH"]:
            os.environ["PATH"] += os.pathsep + d
    if shutil.which(exe):
        return
    print("Chua co %s, dang tu cai. Windows hoi thi bam Yes..." % exe)
    if shutil.which("winget"):
        call("winget", "install", "-e", "--id", package,
             "--accept-package-agreements", "--accept-source-agreements")
    if not shutil.which(exe):
        raise Fail("Khong tu cai duoc %s. Dong cua so nay, mo lai file va thu lan nua" % exe)


def login():
    if read("gh", "auth", "status", "--hostname", "github.com") is None:
        print("\nDang nhap GitHub: chep ma hien ben duoi, trinh duyet se mo ra de ban dan vao.")
        if call("gh", "auth", "login", "--hostname", "github.com", "--git-protocol", "https",
                "--web", "--scopes", "workflow"):
            raise Fail("Chua dang nhap duoc GitHub")
    elif "workflow" not in (read("gh", "auth", "status", "--hostname", "github.com") or ""):
        print("\nCan cap them quyen 'workflow' de GitHub tao bo cai giup ban.")
        if call("gh", "auth", "refresh", "--hostname", "github.com", "--scopes", "workflow"):
            raise Fail("Chua cap duoc quyen")
    call("gh", "auth", "setup-git", "--hostname", "github.com")
    user = read("gh", "api", "user", "--jq", ".login")
    if not user:
        raise Fail("Khong doc duoc ten tai khoan GitHub")
    return user


def commit(user):
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        if call("git", "init", "-q", "-b", "main"):
            raise Fail("Khong tao duoc kho git")
    call("git", "config", "user.name", user)
    call("git", "config", "user.email", user + "@users.noreply.github.com")    # không lộ email thật
    if call("git", "add", "-A"):
        raise Fail("git add bao loi")
    tracked = (read("git", "ls-files") or "").splitlines()
    leaked = [f for f in tracked if os.path.basename(f) in SECRET]
    if leaked:
        raise Fail("Dung lai: file rieng tu sap bi day len: " + ", ".join(leaked))
    if call("git", "diff", "--cached", "--quiet"):
        if call("git", "commit", "-q", "-m", "Update AudioLink"):
            raise Fail("git commit bao loi")


def push(user):
    if read("git", "remote", "get-url", "origin") is None:
        print("\nTao kho rieng tu github.com/%s/%s ..." % (user, REPO))
        if call("gh", "repo", "create", REPO, "--private", "--source", ".", "--remote", "origin"):
            raise Fail("Khong tao duoc kho. Co the tai khoan cua ban da co san kho ten %s" % REPO)
    if call("git", "push", "-u", "origin", "HEAD:main"):
        raise Fail("Day code len bi loi")


def fetch_setup():
    sha = read("git", "rev-parse", "HEAD")
    print("\nGitHub dang tao bo cai (thuong mat vai phut). Cu de cua so nay mo...")
    run = None
    for _ in range(30):
        run = read("gh", "run", "list", "--commit", sha, "--limit", "1",
                   "--json", "databaseId", "--jq", ".[].databaseId")
        if run:
            break
        time.sleep(3)
    if not run:
        raise Fail("Code da len GitHub nhung chua thay GitHub chay. Mo muc Actions tren trang kho de xem")
    ok = call("gh", "run", "watch", run, "--exit-status", "--interval", "10") == 0
    out = os.path.dirname(SETUP)
    for name in ("AudioLink-Setup.exe", "build-log.txt"):
        if os.path.exists(os.path.join(out, name)):
            os.remove(os.path.join(out, name))
    call("gh", "run", "download", run, "--name", "build-log", "--dir", out)
    if not ok:
        raise Fail("GitHub tao bo cai bi loi. Chi tiet trong Output\\build-log.txt")
    if call("gh", "run", "download", run, "--name", "AudioLink-Setup", "--dir", out) or not os.path.exists(SETUP):
        raise Fail("Bo cai da tao xong nhung tai ve bi loi. Vao muc Actions tren trang kho de tai")
    log = os.path.join(out, "build-log.txt")
    if os.path.exists(log):
        with open(log, encoding="utf-8", errors="replace") as f:
            if "CANH BAO" in f.read():
                print("\n[!] Bo cai co canh bao, app cai ra co the khong mo duoc. Gui lai file Output\\build-log.txt")


def main():
    sys.stdout.reconfigure(errors="replace")      # cmd cũ không in được chữ có dấu
    try:
        need("git", "Git.Git", r"%ProgramFiles%\Git\cmd", r"%LOCALAPPDATA%\Programs\Git\cmd")
        need("gh", "GitHub.cli", r"%ProgramFiles%\GitHub CLI", r"%LOCALAPPDATA%\Programs\GitHub CLI")
        user = login()
        commit(user)
        push(user)
        print("\nCode da len: https://github.com/%s/%s (rieng tu)" % (user, REPO))
        fetch_setup()
    except Fail as e:
        print("\n[X] %s" % e)
        return 1
    print("\nXONG: Output\\AudioLink-Setup.exe")
    return 0


if __name__ == "__main__":
    sys.exit(main())
