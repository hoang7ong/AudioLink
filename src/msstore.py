# -*- coding: utf-8 -*-
"""
msstore.py — phần chỉ dùng cho bản cài từ Microsoft Store (gói MSIX).

Trong gói MSIX, Windows không cho dùng khoá Run để mở cùng Windows mà có cơ chế riêng (StartupTask),
và Store lo việc cập nhật. Bản cài thường không đụng tới file này, trừ câu hỏi PACKAGED.
"""

TASK = "AudioLinkStartup"                    # trùng TaskId trong store/AppxManifest.xml
OFF, BLOCKED, ON, POLICY_OFF, POLICY_ON = range(5)       # StartupTaskState; BLOCKED: người dùng đã tắt trong Task Manager


def _packaged():
    try:
        import ctypes
        n = ctypes.c_uint32(0)
        return ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(n), None) == 122      # 122: có tên, chỉ là chưa đủ chỗ chứa
    except (AttributeError, OSError):        # không phải Windows, hoặc Windows 7
        return False


PACKAGED = _packaged()


def _run(make):
    """Chạy một việc bất đồng bộ của Windows ở luồng riêng, chờ tối đa 10 giây"""
    import asyncio
    import threading
    out = {}

    def go():
        try:
            out["ok"] = asyncio.run(asyncio.wait_for(make(), 8))
        except Exception as e:               # noqa: BLE001 — đưa lỗi về luồng gọi
            out["err"] = e
    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(10)
    if "ok" not in out:
        raise OSError("StartupTask: %r" % (out.get("err") or "không trả lời"))
    return out["ok"]


async def _state():
    from winrt.windows.applicationmodel import StartupTask
    return int((await StartupTask.get_async(TASK)).state)


async def _change(on):
    from winrt.windows.applicationmodel import StartupTask
    task = await StartupTask.get_async(TASK)
    if on:
        return int(await task.request_enable_async())
    task.disable()
    return int(task.state)


def autostart():
    return _run(_state) in (ON, POLICY_ON)


def set_autostart(on):
    """→ trạng thái sau khi đổi. Người dùng đã tắt trong Task Manager thì app không tự bật lại được, chỉ mở giúp đúng trang."""
    state = _run(lambda: _change(on))
    if on and state == BLOCKED:
        import os
        os.startfile("ms-settings:startupapps")
    return state


def opened_by_windows():
    """App được Windows mở lúc đăng nhập, không phải người dùng bấm"""
    from winrt.windows.applicationmodel import AppInstance
    import winrt.windows.applicationmodel.activation as activation
    args = AppInstance.get_activated_event_args()
    return args is not None and int(args.kind) == int(activation.ActivationKind.STARTUP_TASK)
