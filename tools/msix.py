# -*- coding: utf-8 -*-
"""Tạo gói MSIX cho Microsoft Store từ dist/AudioLink. tools/build.py gọi file này sau khi có bộ cài thường.

Gói không ký: Microsoft tự ký khi duyệt, nên nó chỉ để gửi lên Partner Center, không cài trực tiếp được.
Hỏng ở đây không ảnh hưởng bản phát hành trên GitHub, nên mọi kết quả ghi bằng chữ "Store:", không dùng "CANH BAO".
"""

import glob
import json
import os
import re
import shutil
from xml.sax.saxutils import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC, WORK = os.path.join(ROOT, "store"), os.path.join(ROOT, "build", "store")
OUT = os.path.join(ROOT, "Output", "AudioLink-Store.msix")
WINRT = ["winrt-runtime", "winrt-Windows.Foundation", "winrt-Windows.Foundation.Collections", "winrt-Windows.ApplicationModel",
         "winrt-Windows.ApplicationModel.Activation"]
TRIAL = {"name": "Long.AudioLinkTest", "publisher": "CN=AudioLinkTest", "owner": "Long", "title": "AudioLink"}


def identity():
    """→ (danh tính của app, đã có danh tính thật từ Partner Center chưa)"""
    with open(os.path.join(SRC, "identity.json"), encoding="utf-8") as f:
        got = {k: str(v).strip() for k, v in json.load(f).items() if str(v).strip()}
    real = all(got.get(k) for k in ("name", "publisher", "owner"))
    return dict(TRIAL, **got) if real else dict(TRIAL, title=got.get("title", TRIAL["title"])), real


def manifest(who, version):
    with open(os.path.join(SRC, "AppxManifest.xml"), encoding="utf-8") as f:
        text = f.read()
    nums = (version.split(".") + ["0"] * 3)[:3]                      # số thứ tư là của Store, phải để 0
    for k, v in {"NAME": who["name"], "PUBLISHER": who["publisher"], "OWNER": who["owner"], "TITLE": who["title"],
                 "VERSION": ".".join(nums) + ".0"}.items():
        text = text.replace("{%s}" % k, escape(v, {'"': "&quot;"}))
    return text


def kit(name):
    base = os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)"
    found = glob.glob(os.path.join(base, "Windows Kits", "10", "bin", "10.*", "x64", name))
    return max(found, key=lambda p: [int(x) for x in re.findall(r"10\.\d+\.(\d+)\.(\d+)", p)[-1]]) if found else None


def build(run, say, dist, version):
    """→ có tạo được gói không"""
    makeappx, makepri = kit("makeappx.exe"), kit("makepri.exe")
    if not makeappx or not makepri:
        say("Store: bo qua, may nay khong co Windows SDK")
        return False
    who, real = identity()
    layout, icons = os.path.join(WORK, "layout"), os.path.join(WORK, "icons")
    shutil.rmtree(WORK, ignore_errors=True)
    shutil.copytree(dist, layout)
    for d in (layout, icons):
        shutil.copytree(os.path.join(SRC, "Assets"), os.path.join(d, "Assets"))
        with open(os.path.join(d, "AppxManifest.xml"), "w", encoding="utf-8") as f:
            f.write(manifest(who, version))
    # resources.pri chỉ cho Windows biết icon nào dùng ở cỡ nào, nên chỉ quét thư mục icon
    cfg = os.path.join(WORK, "priconfig.xml")
    if run([makepri, "createconfig", "/cf", cfg, "/dq", "en-US", "/o"]):
        say("Store: SAI o makepri createconfig")
        return False
    with open(cfg, "rb") as f:
        raw = f.read()
    text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    text = re.sub(r"<packaging>.*?</packaging>", "", text, flags=re.S)       # đừng tách riêng theo ngôn ngữ và tỉ lệ
    text = re.sub(r"<\?xml.*?\?>\s*", "", text, count=1, flags=re.S)
    with open(cfg, "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="utf-8"?>\n' + text)
    if run([makepri, "new", "/pr", icons, "/cf", cfg, "/mn", os.path.join(icons, "AppxManifest.xml"),
            "/of", os.path.join(layout, "resources.pri"), "/o"]):
        say("Store: SAI o makepri new")
        return False
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    if os.path.exists(OUT):
        os.remove(OUT)
    if run([makeappx, "pack", "/d", layout, "/p", OUT, "/o"]) or not os.path.exists(OUT):
        say("Store: SAI o makeappx")
        return False
    say("Store: da tao goi %s (%s)" % (version, who["name"] if real else "danh tinh thu, chua gui duoc"))
    return True


TRY = r"""
$ErrorActionPreference = 'Stop'
$msix, $out, $signtool, $name, $publisher = $env:T_MSIX, $env:T_OUT, $env:T_SIGN, $env:T_NAME, $env:T_PUB
$cert = New-SelfSignedCertificate -Type Custom -Subject $publisher -KeyUsage DigitalSignature -FriendlyName AudioLinkTest `
  -CertStoreLocation Cert:\CurrentUser\My -TextExtension @('2.5.29.37={text}1.3.6.1.5.5.7.3.3', '2.5.29.19={text}')
$cer = "$msix.cer"
Export-Certificate -Cert $cert -FilePath $cer | Out-Null
Import-Certificate -FilePath $cer -CertStoreLocation Cert:\LocalMachine\TrustedPeople | Out-Null
$say = @()
try {
  & $signtool sign /fd SHA256 /sha1 $cert.Thumbprint $msix
  if ($LASTEXITCODE) { throw 'signtool' }
  Add-AppxPackage -Path $msix
  $p = Get-AppxPackage -Name $name
  $say += 'cai=ok'
  $exe = Join-Path $p.InstallLocation 'AudioLink.exe'
  $fw = @(Get-NetFirewallApplicationFilter -PolicyStore ActiveStore | Where-Object { $_.Program -like '*AudioLink*' })
  $say += 'tuong-lua=' + $fw.Count
  Invoke-CommandInDesktopPackage -PackageFamilyName $p.PackageFamilyName -AppId AudioLink -Command $exe -Args ('--selftest-window "' + $out + '"')
  for ($i = 0; $i -lt 90 -and -not (Test-Path $out); $i++) { Start-Sleep 1 }
  Start-Sleep 2
  if (Test-Path $out) { $say += (Get-Content $out -Raw -Encoding UTF8) } else { $say += 'SAI: app khong tra loi' }
} catch { $say += 'SAI: ' + $_ }
Get-Process AudioLink -ErrorAction SilentlyContinue | Stop-Process -Force
Get-AppxPackage -Name $name | Remove-AppxPackage
Remove-Item "Cert:\LocalMachine\TrustedPeople\$($cert.Thumbprint)", "Cert:\CurrentUser\My\$($cert.Thumbprint)"
$say -join ' ' | Set-Content "$out.txt" -Encoding UTF8
"""


def probe(run, say):
    """GitHub Actions: tự ký một bản sao, cài như từ Store rồi chạy thử app trong gói"""
    who, _ = identity()
    msix, out, ps = (os.path.join(WORK, n) for n in ("test.msix", "test-window.txt", "try.ps1"))
    shutil.copyfile(OUT, msix)
    with open(ps, "w", encoding="utf-8-sig") as f:
        f.write(TRY)
    os.environ.update(T_MSIX=msix, T_OUT=out, T_SIGN=kit("signtool.exe") or "", T_NAME=who["name"], T_PUB=who["publisher"])
    os.environ.pop("PSModulePath", None)      # GitHub chạy bằng PowerShell 7, đường dẫn của nó làm PowerShell 5 nạp nhầm module
    run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps], timeout=300)
    text = "SAI: khong co ket qua"
    if os.path.exists(out + ".txt"):
        with open(out + ".txt", encoding="utf-8-sig") as f:
            text = f.read().strip()
    say("Store: thu goi: " + text)
