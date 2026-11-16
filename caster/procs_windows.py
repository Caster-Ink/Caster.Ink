"""Windows: child processes in a Job Object, and the machine's free memory (moved unchanged from engines/comfy.py,
2026-11-16). caster/procs_linux.py offers the same names on Linux; engines/comfy.py imports the right one.

A process and everything it starts go in a Windows Job Object that kills them when the job is closed, so they can't
outlive the process that started them, even if that one crashes.
"""
import ctypes
import ctypes.wintypes as wt
import subprocess

SYSTEM = ("windows", "Windows")  # (the value stored for "the system ran low", the name shown in messages)

CREATE_SUSPENDED = 0x00000004
CREATE_NO_WINDOW = 0x08000000
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x100
EXTENDED_LIMIT_INFORMATION = 9
ASSOCIATE_COMPLETION_PORT_INFORMATION = 7
JOB_OBJECT_MSG_PROCESS_MEMORY_LIMIT = 9  # tested 2026-11-16: sent when a process in the job hits its memory cap
_INVALID_HANDLE = wt.HANDLE(-1)


class _Port(ctypes.Structure):
    _fields_ = [("CompletionKey", ctypes.c_void_p), ("CompletionPort", wt.HANDLE)]


class _Basic(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", wt.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wt.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wt.DWORD), ("SchedulingClass", wt.DWORD)]


class _Extended(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", _Basic), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


class KillOnCloseJob:
    """Windows Job Object: every process in it is killed when `close()` runs or this process dies.

    `memory_limit` (bytes, optional): each process in the job can commit at most this much; allocations beyond it
    fail inside that process (it gets an out-of-memory error) instead of starving the whole machine. With a limit,
    the job also gets a completion port, so `hit_memory_limit()` can tell whether the cap was what stopped it."""

    def __init__(self, memory_limit: int = None):
        k = self._k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wt.HANDLE
        k.CreateJobObjectW.argtypes = [wt.LPVOID, wt.LPCWSTR]
        k.SetInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, wt.LPVOID, wt.DWORD]
        k.QueryInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, wt.LPVOID, wt.DWORD, wt.LPVOID]
        k.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
        k.CloseHandle.argtypes = [wt.HANDLE]
        k.CreateIoCompletionPort.restype = wt.HANDLE
        k.CreateIoCompletionPort.argtypes = [wt.HANDLE, wt.HANDLE, ctypes.c_size_t, wt.DWORD]
        k.GetQueuedCompletionStatus.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD), ctypes.POINTER(ctypes.c_size_t),
                                                ctypes.POINTER(ctypes.c_void_p), wt.DWORD]
        self.port = None
        self._messages = []
        self.handle = k.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        info = _Extended()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if memory_limit:
            info.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_PROCESS_MEMORY
            info.ProcessMemoryLimit = int(memory_limit)
        if not k.SetInformationJobObject(self.handle, EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        if memory_limit:
            port = k.CreateIoCompletionPort(_INVALID_HANDLE, None, 0, 1)
            if port:
                assoc = _Port(None, port)
                if k.SetInformationJobObject(self.handle, ASSOCIATE_COMPLETION_PORT_INFORMATION, ctypes.byref(assoc),
                                             ctypes.sizeof(assoc)):
                    self.port = port
                else:
                    k.CloseHandle(port)  # no port: hit_memory_limit() answers None and the caller falls back

    def peak_process_commit(self) -> int:
        """The most memory (bytes) any process in this job has committed so far."""
        info = _Extended()
        if not self.handle or not self._k.QueryInformationJobObject(self.handle, EXTENDED_LIMIT_INFORMATION, ctypes.byref(info),
                                                                     ctypes.sizeof(info), None):
            return 0
        return int(info.PeakProcessMemoryUsed)

    def hit_memory_limit(self):
        """True if Windows reported that a process in this job hit its memory cap, False if not, None when this job
        has no completion port. Windows doesn't promise to deliver every message, so False is "almost certainly not"."""
        if self.port is None:
            return None
        n, key, overlapped = wt.DWORD(), ctypes.c_size_t(), ctypes.c_void_p()
        while self._k.GetQueuedCompletionStatus(self.port, ctypes.byref(n), ctypes.byref(key), ctypes.byref(overlapped), 0):
            self._messages.append(n.value)
        return JOB_OBJECT_MSG_PROCESS_MEMORY_LIMIT in self._messages

    def add(self, process_handle) -> None:
        if not self._k.AssignProcessToJobObject(self.handle, wt.HANDLE(int(process_handle))):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self) -> None:
        if self.handle:
            self._k.CloseHandle(self.handle)
            self.handle = None
        if self.port:
            self._k.CloseHandle(self.port)
            self.port = None


def start_in_job(args, memory_limit: int = None, **kwargs):
    """Start a process suspended, put it in a new job, then let it run, so anything it starts is in the job too."""
    proc = subprocess.Popen(args, creationflags=CREATE_SUSPENDED | CREATE_NO_WINDOW, **kwargs)
    job = KillOnCloseJob(memory_limit)
    try:
        job.add(proc._handle)
        ntdll = ctypes.WinDLL("ntdll")
        ntdll.NtResumeProcess.argtypes = [wt.HANDLE]
        ntdll.NtResumeProcess(wt.HANDLE(int(proc._handle)))
    except Exception:
        job.close()
        proc.kill()
        raise
    return proc, job


class _MemoryStatus(ctypes.Structure):
    _fields_ = [("dwLength", wt.DWORD), ("dwMemoryLoad", wt.DWORD), ("ullTotalPhys", ctypes.c_uint64), ("ullAvailPhys", ctypes.c_uint64),
                ("ullTotalPageFile", ctypes.c_uint64), ("ullAvailPageFile", ctypes.c_uint64), ("ullTotalVirtual", ctypes.c_uint64),
                ("ullAvailVirtual", ctypes.c_uint64), ("ullAvailExtendedVirtual", ctypes.c_uint64)]


def _memory_status() -> _MemoryStatus:
    status = _MemoryStatus()
    status.dwLength = ctypes.sizeof(_MemoryStatus)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status


def available_ram_gb() -> float:
    return _memory_status().ullAvailPhys / 2**30


def available_commit_gb() -> float:
    """System commit free (RAM plus page file still promisable): what runs out when Windows says "not enough memory"."""
    return _memory_status().ullAvailPageFile / 2**30


def oom_kills():
    """Linux only (the kernel's count of out-of-memory kills). Windows has no such count: always None."""
    return None
