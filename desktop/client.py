"""Windows portable Guardian for the V3 Edge service and its isolated browser."""

from __future__ import annotations

import ctypes
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from ctypes import wintypes
from pathlib import Path


APP_FAMILY = "kookmusic-v3"
APP_TITLE = "gen Music V3"
DEFAULT_PORT = 18483
DEFAULT_MUSIC_API_PORT = 18484
DEFAULT_QQ_API_PORT = 18485
STILL_ACTIVE = 259
ERROR_ALREADY_EXISTS = 183
CREATE_SUSPENDED = 0x00000004
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
CREATE_UNICODE_ENVIRONMENT = 0x00000400
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JobObjectExtendedLimitInformation = 9
PROCESS_SET_QUOTA = 0x0100
PROCESS_TERMINATE = 0x0001
WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 0x00000102


class ClientUnavailable(RuntimeError):
    """The portable client cannot safely start or attach to its Edge service."""


class _IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulonglong) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
    )]


class _BasicLimitInformation(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _ExtendedLimitInformation(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimitInformation),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.POINTER(ctypes.c_ubyte)),
        ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class _ProcessInformation(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD),
    ]


class ManagedProcess:
    def __init__(self, handle: int, pid: int):
        self.handle = wintypes.HANDLE(handle)
        self.pid = int(pid)
        self._kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        self._kernel.GetExitCodeProcess.restype = wintypes.BOOL
        self._kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self._kernel.WaitForSingleObject.restype = wintypes.DWORD
        self._kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        self._kernel.TerminateProcess.restype = wintypes.BOOL
        self._kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self._kernel.CloseHandle.restype = wintypes.BOOL

    def poll(self) -> int | None:
        code = wintypes.DWORD()
        if not self._kernel.GetExitCodeProcess(self.handle, ctypes.byref(code)):
            raise ctypes.WinError(ctypes.get_last_error())
        return None if code.value == STILL_ACTIVE else int(code.value)

    def wait(self, timeout: float | None = None) -> int | None:
        milliseconds = 0xFFFFFFFF if timeout is None else max(0, int(timeout * 1000))
        result = self._kernel.WaitForSingleObject(self.handle, milliseconds)
        if result == WAIT_TIMEOUT:
            return None
        if result != WAIT_OBJECT_0:
            raise ctypes.WinError(ctypes.get_last_error())
        return self.poll()

    def terminate(self) -> None:
        if self.poll() is None:
            self._kernel.TerminateProcess(self.handle, 1)

    def close(self) -> None:
        if self.handle:
            self._kernel.CloseHandle(self.handle)
            self.handle = wintypes.HANDLE()


class ProcessJob:
    """Own only child processes created by this portable app instance."""

    def __init__(self):
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel.SetInformationJobObject.restype = wintypes.BOOL
        kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel.AssignProcessToJobObject.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        self._kernel = kernel
        self.handle = kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = _ExtendedLimitInformation()
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(
            self.handle, JobObjectExtendedLimitInformation, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            error = ctypes.get_last_error()
            self.close()
            raise ctypes.WinError(error)

    def assign(self, process: ManagedProcess) -> None:
        if not self._kernel.AssignProcessToJobObject(self.handle, process.handle):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self) -> None:
        if self.handle:
            self._kernel.CloseHandle(self.handle)
            self.handle = wintypes.HANDLE()


def _absolute_directory(value: str, label: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ClientUnavailable(f"{label} 必须是绝对路径。")
    return path.resolve()


def install_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def data_directory() -> Path:
    # Keep a portable install isolated from user/global environment overrides
    # that could redirect it into a running v2 or another V3 instance.
    return install_root() / "userdata"


def local_port(value: str | None = None) -> int:
    raw = str(DEFAULT_PORT) if value is None else value
    if not raw.isdecimal() or not 1024 <= int(raw) <= 65535:
        raise ClientUnavailable("本地 Edge 端口配置无效。")
    return int(raw)


def installation_id(data_dir: Path) -> str:
    path = data_dir / "install-id.txt"
    try:
        value = path.read_text(encoding="ascii").strip()
        if len(value) == 36:
            return str(uuid.UUID(value))
    except FileNotFoundError:
        pass
    except (OSError, ValueError, UnicodeError) as exc:
        raise ClientUnavailable("绿色版身份文件无法读取，请检查 userdata 权限。") from exc
    value = str(uuid.uuid4())
    data_dir.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(value + "\n", encoding="ascii")
    os.replace(temporary, path)
    return value


def service_environment(data_dir: Path, instance_id: str, port: int) -> dict[str, str]:
    environment = os.environ.copy()
    blocked_prefixes = (
        "ALLOW", "AUTH_", "BILI_", "BOT_", "CLOUD_", "EDGE_", "INITIAL_ADMIN_",
        "KOOK_MUSIC_", "MUSIC_API_", "NETEASE_", "QQ_", "SECRET_", "WATCHDOG_",
    )
    for key in list(environment):
        if key.upper().startswith(blocked_prefixes) or key.upper() in {"HOST", "PORT", "PYTHONHOME", "PYTHONPATH"}:
            environment.pop(key, None)
    environment.update({
        "KOOK_MUSIC_V3_DATA_DIR": str(data_dir.resolve()),
        "KOOK_MUSIC_INSTANCE_ID": instance_id,
        "KOOK_MUSIC_SKIP_DOTENV": "1",
        "KOOK_MUSIC_PORTABLE_GUARDIAN": "1",
        "APP_VERSION": "v3.0.0-alpha1",
        "EDGE_LOCAL_WEB_HOST": "127.0.0.1",
        "EDGE_LOCAL_PORT": str(port),
        "HOST": "127.0.0.1",
        "PORT": str(port),
        "MUSIC_API_PORT": str(DEFAULT_MUSIC_API_PORT),
        "QQ_MUSIC_API_PORT": str(DEFAULT_QQ_API_PORT),
        "AUTH_COOKIE_SECURE": "false",
        "AUTH_TRUST_PROXY_HEADERS": "false",
        "INITIAL_ADMIN_USERNAME": "gen",
    })
    return environment


def valid_initial_password(value: str) -> bool:
    return bool(re.fullmatch(r"(?=.{8,128}$)(?=.*[a-z])(?=.*[A-Z])(?=.*[^A-Za-z0-9]).+", value or ""))


def prompt_initial_password() -> str:
    try:
        import tkinter as tk
        from tkinter import simpledialog
    except Exception as exc:
        raise ClientUnavailable("无法显示首次管理员密码输入框。请重新解压完整绿色版。") from exc

    root = tk.Tk()
    root.withdraw()
    root.title(APP_TITLE)
    root.attributes("-topmost", True)
    try:
        while True:
            first = simpledialog.askstring(
                "创建本地管理员",
                "请输入初始管理员密码（8–128 位，含大小写字母和特殊字符）。\n请记住此密码；首次登录后还需按提示修改。",
                parent=root,
                show="*",
            )
            if first is None:
                raise ClientUnavailable("已取消首次管理员设置。")
            second = simpledialog.askstring(
                "确认管理员密码", "请再次输入相同密码。", parent=root, show="*"
            )
            if second is None:
                raise ClientUnavailable("已取消首次管理员设置。")
            if first != second:
                ctypes.windll.user32.MessageBoxW(None, "两次输入的密码不一致，请重试。", APP_TITLE, 0x10)
                continue
            if not valid_initial_password(first):
                ctypes.windll.user32.MessageBoxW(
                    None, "密码需为 8–128 位，并同时包含小写字母、大写字母和特殊字符。", APP_TITLE, 0x10
                )
                continue
            return first
    finally:
        root.destroy()


def local_url(port: int) -> str:
    return f"http://127.0.0.1:{port}"


def _health_payload(port: int) -> dict | None:
    request = urllib.request.Request(
        f"{local_url(port)}/healthz", headers={"Accept": "application/json"}
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=1.5) as response:
            if response.status != 200:
                return None
            payload = json.load(response)
            return payload if isinstance(payload, dict) else None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None


def require_edge_service(port: int, instance_id: str) -> None:
    payload = _health_payload(port)
    if not payload or payload.get("status") != "ok" or payload.get("role") != "edge":
        raise ClientUnavailable(f"端口 {port} 上没有可用的 Edge 服务。")
    if payload.get("app_family") != APP_FAMILY or payload.get("instance_id") != instance_id:
        raise ClientUnavailable(f"端口 {port} 被其他程序或另一套 KOOK Music 实例占用。")


def _port_in_use(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.4):
            return True
    except OSError:
        return False


def find_edge_browser() -> Path:
    candidates = []
    for variable in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        location = os.environ.get(variable, "").strip()
        if location:
            base = Path(location)
            if variable == "LOCALAPPDATA":
                candidates.append(base / "Microsoft" / "Edge" / "Application" / "msedge.exe")
            else:
                candidates.append(base / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise ClientUnavailable("未找到 Microsoft Edge。请安装或修复系统浏览器。")


def profile_directory(data_dir: Path) -> Path:
    return data_dir / "browser-profile"


def browser_command(browser: Path, profile: Path, port: int) -> list[str]:
    return [
        str(browser), "--no-first-run", "--no-default-browser-check", "--disable-extensions",
        "--disable-background-mode", f"--user-data-dir={profile}", "--window-size=1280,820",
        f"--app={local_url(port)}/dashboard",
    ]


def create_suspended_process(
    command: list[str], *, environment: dict[str, str], cwd: Path, hidden: bool,
    job: ProcessJob,
) -> ManagedProcess:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateProcessW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
        wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
        ctypes.POINTER(_StartupInfo), ctypes.POINTER(_ProcessInformation),
    ]
    kernel.CreateProcessW.restype = wintypes.BOOL
    kernel.ResumeThread.argtypes = [wintypes.HANDLE]
    kernel.ResumeThread.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL

    startup = _StartupInfo()
    startup.cb = ctypes.sizeof(startup)
    info = _ProcessInformation()
    command_buffer = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
    environment_text = "\0".join(
        f"{key}={value}" for key, value in sorted(environment.items(), key=lambda item: item[0].upper())
    ) + "\0\0"
    environment_buffer = ctypes.create_unicode_buffer(environment_text)
    flags = CREATE_SUSPENDED | CREATE_NEW_PROCESS_GROUP | CREATE_UNICODE_ENVIRONMENT
    if hidden:
        flags |= CREATE_NO_WINDOW
    ok = kernel.CreateProcessW(
        command[0], command_buffer, None, None, False, flags,
        ctypes.cast(environment_buffer, ctypes.c_void_p), str(cwd),
        ctypes.byref(startup), ctypes.byref(info),
    )
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    process = ManagedProcess(info.hProcess, info.dwProcessId)
    try:
        job.assign(process)
    except OSError:
        process.terminate()
        process.wait(timeout=3)
        process.close()
        kernel.CloseHandle(info.hThread)
        raise
    if kernel.ResumeThread(info.hThread) == 0xFFFFFFFF:
        error = ctypes.get_last_error()
        process.terminate()
        process.wait(timeout=3)
        process.close()
        kernel.CloseHandle(info.hThread)
        raise ctypes.WinError(error)
    kernel.CloseHandle(info.hThread)
    return process


def _mutex(name: str):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    ctypes.set_last_error(0)
    handle = kernel.CreateMutexW(None, False, name)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        kernel.CloseHandle(handle)
        raise ClientUnavailable("该绿色版已经在运行。")
    return kernel, handle


def _wait_for_service(service: ManagedProcess, port: int, instance_id: str) -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if service.poll() is not None:
            raise ClientUnavailable("Edge 服务启动失败。请检查绿色版是否完整，以及系统 Node/npm 音乐 API 是否就绪。")
        payload = _health_payload(port)
        if payload:
            require_edge_service(port, instance_id)
            return
        time.sleep(0.5)
    raise ClientUnavailable("Edge 服务启动超时。请检查本机 Node/npm、音乐 API 和端口配置。")


def run_portable() -> int:
    if sys.platform != "win32":
        raise ClientUnavailable("Windows 绿色版只能在 Windows 上运行。")
    data_dir = data_directory()
    data_dir.mkdir(parents=True, exist_ok=True)
    instance_id = installation_id(data_dir)
    port = local_port()
    browser = find_edge_browser()
    profile = profile_directory(data_dir)
    profile.mkdir(parents=True, exist_ok=True)
    mutex = None
    job = None
    service = None
    browser_process = None
    try:
        mutex = _mutex(f"Local\\KookMusicV3Portable-{instance_id}")
        job = ProcessJob()
        payload = _health_payload(port)
        attached = bool(
            payload and payload.get("status") == "ok" and payload.get("role") == "edge"
            and payload.get("app_family") == APP_FAMILY and payload.get("instance_id") == instance_id
        )
        if payload and not attached:
            raise ClientUnavailable(f"端口 {port} 被其他程序或另一套 KOOK Music 实例占用。")
        if not payload and _port_in_use(port):
            raise ClientUnavailable(f"端口 {port} 正被无法识别的程序占用，已停止启动。")
        if attached:
            require_edge_service(port, instance_id)
        else:
            environment = service_environment(data_dir, instance_id, port)
            if not (data_dir / "control.db").exists():
                initial_password = prompt_initial_password()
                environment["INITIAL_ADMIN_PASSWORD"] = initial_password
            service_command = [sys.executable, "--edge-service"]
            if not getattr(sys, "frozen", False):
                service_command.insert(1, str(install_root() / "desktop" / "entrypoint.py"))
            service = create_suspended_process(
                service_command,
                environment=environment,
                cwd=install_root(), hidden=True, job=job,
            )
            environment.pop("INITIAL_ADMIN_PASSWORD", None)
            initial_password = None
            _wait_for_service(service, port, instance_id)
        browser_process = create_suspended_process(
            browser_command(browser, profile, port), environment=os.environ.copy(),
            cwd=data_dir, hidden=False, job=job,
        )
        while browser_process.poll() is None:
            if not attached and service and service.poll() is not None:
                raise ClientUnavailable("Edge 服务已停止。")
            time.sleep(0.5)
        return int(browser_process.poll() or 0)
    finally:
        # Closing the job reclaims only this instance's suspended/assigned process tree.
        if job is not None:
            job.close()
        if service is not None:
            service.close()
        if browser_process is not None:
            browser_process.close()
        if mutex is not None:
            mutex[0].CloseHandle(mutex[1])


def show_error(message: str) -> None:
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(None, message, APP_TITLE, 0x10)
    else:
        print(message, file=sys.stderr)


def main() -> int:
    try:
        if "--edge-service" in sys.argv[1:] or any(
            arg.lower().replace("\\", "/").endswith("/edge/run.py") for arg in sys.argv[1:2]
        ):
            from edge.run import main as edge_main
            edge_main()
            return 0
        return run_portable()
    except (ClientUnavailable, OSError, ValueError) as exc:
        show_error(str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
