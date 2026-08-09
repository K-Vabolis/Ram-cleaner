"""
ram_cleaner.py
---------------
Clears Windows standby/modified memory lists and trims all process
working sets -- same thing RAM cleaner tools in Task Manager do.

Must be run as Administrator.
"""

import ctypes
import ctypes.wintypes as wintypes
import sys
import tkinter as tk

ntdll   = ctypes.windll.ntdll
kernel32 = ctypes.windll.kernel32
psapi   = ctypes.windll.psapi

# NtSetSystemInformation commands
SystemMemoryListInformation = 80
MemoryPurgeStandbyList      = 4
MemoryFlushModifiedList     = 3


def get_ram_usage():
    """Return (used_mb, total_mb)."""
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength",                ctypes.wintypes.DWORD),
            ("dwMemoryLoad",            ctypes.wintypes.DWORD),
            ("ullTotalPhys",            ctypes.c_uint64),
            ("ullAvailPhys",            ctypes.c_uint64),
            ("ullTotalPageFile",        ctypes.c_uint64),
            ("ullAvailPageFile",        ctypes.c_uint64),
            ("ullTotalVirtual",         ctypes.c_uint64),
            ("ullAvailVirtual",         ctypes.c_uint64),
            ("ullAvailExtendedVirtual", ctypes.c_uint64),
        ]
    mem = MEMORYSTATUSEX()
    mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))
    total_mb = mem.ullTotalPhys  // (1024 * 1024)
    avail_mb = mem.ullAvailPhys  // (1024 * 1024)
    used_mb  = total_mb - avail_mb
    return used_mb, total_mb


def enable_privilege(priv_name):
    """Enable a Windows privilege for this process (needed for standby clear)."""
    TOKEN_ADJUST_PRIVILEGES = 0x0020
    TOKEN_QUERY             = 0x0008
    SE_PRIVILEGE_ENABLED    = 0x00000002

    class LUID(ctypes.Structure):
        _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

    class LUID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]

    class TOKEN_PRIVILEGES(ctypes.Structure):
        _fields_ = [("PrivilegeCount", wintypes.DWORD),
                    ("Privileges", LUID_AND_ATTRIBUTES * 1)]

    h_token = wintypes.HANDLE()
    ctypes.windll.advapi32.OpenProcessToken(
        kernel32.GetCurrentProcess(),
        TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY,
        ctypes.byref(h_token)
    )
    luid = LUID()
    ctypes.windll.advapi32.LookupPrivilegeValueW(None, priv_name, ctypes.byref(luid))
    tp = TOKEN_PRIVILEGES()
    tp.PrivilegeCount = 1
    tp.Privileges[0].Luid = luid
    tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED
    ctypes.windll.advapi32.AdjustTokenPrivileges(
        h_token, False, ctypes.byref(tp), 0, None, None
    )
    kernel32.CloseHandle(h_token)


def trim_working_sets():
    """Trim working set of every process."""
    TH32CS_SNAPPROCESS = 0x00000002

    class PROCESSENTRY32(ctypes.Structure):
        _fields_ = [
            ("dwSize",              wintypes.DWORD),
            ("cntUsage",            wintypes.DWORD),
            ("th32ProcessID",       wintypes.DWORD),
            ("th32DefaultHeapID",   ctypes.POINTER(ctypes.c_ulong)),
            ("th32ModuleID",        wintypes.DWORD),
            ("cntThreads",          wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase",      ctypes.c_long),
            ("dwFlags",             wintypes.DWORD),
            ("szExeFile",           ctypes.c_char * 260),
        ]

    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    entry = PROCESSENTRY32()
    entry.dwSize = ctypes.sizeof(PROCESSENTRY32)
    trimmed = 0
    if kernel32.Process32First(snap, ctypes.byref(entry)):
        while True:
            h = kernel32.OpenProcess(0x1F0FFF, False, entry.th32ProcessID)
            if h:
                psapi.EmptyWorkingSet(h)
                kernel32.CloseHandle(h)
                trimmed += 1
            if not kernel32.Process32Next(snap, ctypes.byref(entry)):
                break
    kernel32.CloseHandle(snap)
    return trimmed


def clear_standby():
    """Clear standby and modified memory lists via NtSetSystemInformation."""
    cmd = ctypes.c_int(MemoryPurgeStandbyList)
    ntdll.NtSetSystemInformation(
        SystemMemoryListInformation,
        ctypes.byref(cmd),
        ctypes.sizeof(cmd)
    )
    cmd = ctypes.c_int(MemoryFlushModifiedList)
    ntdll.NtSetSystemInformation(
        SystemMemoryListInformation,
        ctypes.byref(cmd),
        ctypes.sizeof(cmd)
    )


# ── GUI ───────────────────────────────────────────────────────────────────────
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("RAM Cleaner")
        self.resizable(False, False)
        self.configure(bg="#1e1e1e")
        self._build_ui()
        self._update_ram_label()

    def _build_ui(self):
        tk.Label(self, text="RAM Cleaner", bg="#1e1e1e", fg="white",
                 font=("Consolas", 13, "bold")).pack(pady=(16, 4))

        self.ram_var = tk.StringVar(value="Reading...")
        tk.Label(self, textvariable=self.ram_var, bg="#1e1e1e", fg="#aaaaaa",
                 font=("Consolas", 10)).pack()

        self.status_var = tk.StringVar(value="")
        tk.Label(self, textvariable=self.status_var, bg="#1e1e1e", fg="#55cc88",
                 font=("Consolas", 9)).pack(pady=(4, 0))

        tk.Button(self, text="  Clean RAM  ", bg="#444", fg="white",
                  relief="flat", font=("Consolas", 11), cursor="hand2",
                  activebackground="#555", activeforeground="white",
                  command=self._clean).pack(pady=(14, 18), ipadx=10, ipady=4)

    def _update_ram_label(self):
        used, total = get_ram_usage()
        pct = int(used / total * 100) if total else 0
        self.ram_var.set(f"RAM:  {used} MB / {total} MB  ({pct}%)")

    def _clean(self):
        self.status_var.set("Cleaning...")
        self.update()

        before_used, total = get_ram_usage()

        try:
            enable_privilege("SeProfileSingleProcessPrivilege")
            enable_privilege("SeIncreaseQuotaPrivilege")
            trim_working_sets()
            clear_standby()
        except Exception as e:
            self.status_var.set(f"Error: {e}")
            return

        after_used, _ = get_ram_usage()
        freed = before_used - after_used
        self._update_ram_label()
        self.status_var.set(f"Done — freed ~{freed} MB")


if __name__ == "__main__":
    try:
        app = App()
        app.mainloop()
    except Exception:
        import traceback
        traceback.print_exc()
        input("\nPress Enter to close...")
