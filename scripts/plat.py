"""Small OS layer so the factory runs on macOS, Windows and Linux: venv paths, .exe names, detached processes, killing
a process tree, "is that pid still ours", RAM/GPU detection and a keep-the-computer-awake hold."""
import os, pathlib, platform, shutil, signal, subprocess, sys, threading

IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
IS_APPLE_SILICON = IS_MAC and platform.machine() == "arm64"
EXE = ".exe" if IS_WIN else ""
NPX = "npx.cmd" if IS_WIN else "npx"  # Windows can't start npx without its .cmd shim
NPM = "npm.cmd" if IS_WIN else "npm"

try:
    import psutil
except ImportError:  # optional on macOS (older installs); required on Windows (setup installs it)
    psutil = None


def venv_python(venv):
    venv = pathlib.Path(venv)
    return venv / "Scripts" / "python.exe" if IS_WIN else venv / "bin" / "python"


def venv_bin(venv, name):
    venv = pathlib.Path(venv)
    return venv / "Scripts" / f"{name}.exe" if IS_WIN else venv / "bin" / name


def detached():
    """Popen kwargs: the child gets its own process group/session (so it can be killed as a tree and survives us)."""
    if IS_WIN:
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {"start_new_session": True}


def kill_tree(pid, hard=False):
    """Stop a process and everything it started."""
    if IS_WIN:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        return
    try:
        os.killpg(pid, signal.SIGKILL if hard else signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        try:
            os.kill(pid, signal.SIGKILL if hard else signal.SIGTERM)
        except OSError:
            pass


def pid_cmdline(pid):
    """The command line of a live pid ('' if it's gone). Never signals the process (on Windows os.kill(pid, 0) would)."""
    if psutil:
        try:
            return " ".join(psutil.Process(int(pid)).cmdline())
        except Exception:
            return ""
    if IS_WIN:
        return ""
    try:
        os.kill(int(pid), 0)
    except OSError:
        return ""
    r = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=10)
    return r.stdout.strip()


def ram_gb():
    if psutil:
        return psutil.virtual_memory().total / 1024 ** 3
    if IS_MAC:
        return int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout) / 1024 ** 3
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024 ** 3
    except (ValueError, OSError, AttributeError):
        return 0.0


def ram_used_pct():
    if psutil:
        return psutil.virtual_memory().percent
    return None


def gpu():
    """{'kind': apple|nvidia|amd|intel|none, 'name': str, 'vram_gb': float} — best effort, never raises."""
    if IS_APPLE_SILICON:
        return {"kind": "apple", "name": platform.processor() or "Apple Silicon", "vram_gb": round(ram_gb(), 1)}
    if shutil.which("nvidia-smi"):
        try:
            r = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, timeout=15)
            name, mem = r.stdout.strip().splitlines()[0].rsplit(",", 1)
            return {"kind": "nvidia", "name": name.strip(), "vram_gb": round(float(mem) / 1024, 1)}
        except Exception:
            pass
    names = ""
    try:
        if IS_WIN:
            names = subprocess.run(["powershell", "-NoProfile", "-Command",
                                    "(Get-CimInstance Win32_VideoController).Name"],
                                   capture_output=True, text=True, timeout=20).stdout
        elif shutil.which("lspci"):
            names = "\n".join(l for l in subprocess.run(["lspci"], capture_output=True, text=True, timeout=10)
                              .stdout.splitlines() if "VGA" in l or "3D" in l)
    except Exception:
        pass
    low = names.lower()
    for kind, keys in (("nvidia", ("nvidia", "geforce", "rtx")), ("amd", ("amd", "radeon")), ("intel", ("intel", "arc"))):
        if any(k in low for k in keys):
            return {"kind": kind, "name": names.strip().splitlines()[0], "vram_gb": 0.0}
    return {"kind": "none", "name": names.strip().splitlines()[0] if names.strip() else "", "vram_gb": 0.0}


class _WinAwake:
    """Windows: SetThreadExecutionState from a helper thread while `pid` lives (released when stopped)."""
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001

    def __init__(self, pid):
        self.pid, self._stop = pid, threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    def _run(self):
        import ctypes
        k = ctypes.windll.kernel32
        k.SetThreadExecutionState(self.ES_CONTINUOUS | self.ES_SYSTEM_REQUIRED)
        while not self._stop.wait(30) and pid_cmdline(self.pid):
            pass
        k.SetThreadExecutionState(self.ES_CONTINUOUS)

    def poll(self):
        return 0 if not self._t.is_alive() else None

    def terminate(self):
        self._stop.set()


def keep_awake(pid):
    """Hold a no-sleep assertion for as long as `pid` lives. Returns an object with poll()/terminate(), or None."""
    try:
        if IS_MAC:  # idle sleep; system sleep on AC. Closing the lid still sleeps.
            return subprocess.Popen(["caffeinate", "-i", "-s", "-w", str(pid)], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if IS_WIN:
            return _WinAwake(pid)
        if shutil.which("systemd-inhibit"):
            return subprocess.Popen(["systemd-inhibit", "--what=idle:sleep", "--why=content factory",
                                     "tail", f"--pid={pid}", "-f", os.devnull],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass
    return None
