"""Windows entrypoint for !todo. The launcher passes no user-controlled arguments."""

import ctypes
from ctypes import wintypes
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import sys


@contextmanager
def activation(thread_id):
    """Keep one window per thread and wake it on subsequent invocations."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateEventW.restype = wintypes.HANDLE
    kernel.SetEvent.argtypes = [wintypes.HANDLE]
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    key = hashlib.sha256(thread_id.encode("utf-8")).hexdigest()
    # Auto-reset. Windows drops the event when the last handle closes.
    ctypes.set_last_error(0)
    handle = kernel.CreateEventW(None, False, False, "Local\\CodexTodo-" + key)
    existed = ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if existed:
            if not kernel.SetEvent(handle):
                raise ctypes.WinError(ctypes.get_last_error())
            yield None
        else:
            yield lambda: kernel.WaitForSingleObject(handle, 0) == 0
    finally:
        kernel.CloseHandle(handle)


def main():
    thread_id = os.environ.get("CODEX_THREAD_ID")
    if not thread_id:
        raise SystemExit("Run !todo inside a local Codex CLI conversation.")
    with activation(thread_id) as requested:
        if requested is None:
            return
        ctypes.windll.user32.SetProcessDPIAware()
        import tkinter as tk

        # pythonw -I omits the script directory as well as the working directory.
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from viewer_ui import TaskViewer

        root = tk.Tk()
        TaskViewer(root, thread_id)

        def check_activation():
            if requested():
                if root.state() != "zoomed":
                    root.deiconify()
                root.lift()
                root.focus_force()
            root.after(150, check_activation)

        check_activation()
        root.mainloop()


if __name__ == "__main__":
    main()
