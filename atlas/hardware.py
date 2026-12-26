import ctypes
import glob
import os
import re
import shutil
import subprocess
import threading
import time


def _read(path, fallback=""):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read().strip()
    except OSError:
        return fallback


class _Memory(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


class _Rates(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


class Nvidia:
    def __init__(self):
        self.lib = None
        self.handles = []
        try:
            lib = ctypes.CDLL("libnvidia-ml.so.1")
            if lib.nvmlInit_v2() != 0:
                return
            count = ctypes.c_uint()
            lib.nvmlDeviceGetCount_v2(ctypes.byref(count))
            for index in range(count.value):
                handle = ctypes.c_void_p()
                if lib.nvmlDeviceGetHandleByIndex_v2(index, ctypes.byref(handle)) == 0:
                    self.handles.append(handle)
            self.lib = lib
        except OSError:
            pass

    def cuda(self):
        if not self.lib:
            return 0
        version = ctypes.c_int()
        if self.lib.nvmlSystemGetCudaDriverVersion_v2(ctypes.byref(version)) != 0:
            return 0
        return version.value // 1000 + version.value % 1000 // 10 / 10

    def read(self):
        found = []
        for handle in self.handles:
            name = ctypes.create_string_buffer(96)
            self.lib.nvmlDeviceGetName(handle, name, 96)
            memory = _Memory()
            self.lib.nvmlDeviceGetMemoryInfo(handle, ctypes.byref(memory))
            rates = _Rates()
            busy = rates.gpu if self.lib.nvmlDeviceGetUtilizationRates(handle, ctypes.byref(rates)) != 0 else rates.gpu
            heat = ctypes.c_uint()
            self.lib.nvmlDeviceGetTemperature(handle, 0, ctypes.byref(heat))
            power = ctypes.c_uint()
            self.lib.nvmlDeviceGetPowerUsage(handle, ctypes.byref(power))
            found.append({
                "name": name.value.decode("utf-8", "replace").replace("NVIDIA ", ""), "vendor": "nvidia",
                "total": memory.total, "used": memory.used, "free": memory.free,
                "busy": busy, "heat": heat.value, "watts": round(power.value / 1000, 1), "shared": False,
            })
        return found


def _pci_name(device):
    slot = os.path.basename(os.path.realpath(device))
    tool = shutil.which("lspci")
    if tool:
        try:
            line = subprocess.run([tool, "-s", slot], capture_output=True, text=True, timeout=3).stdout
            names = re.findall(r"\[([^\]]+)\]", line)
            if names:
                return names[-1]
            if ": " in line:
                return line.split(": ", 1)[1].split("(rev")[0].strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return "Graphics"


class Hardware:
    def __init__(self):
        self.nvidia = Nvidia()
        self.previous = None
        self.names = {}
        self.lock = threading.Lock()
        self.static = self._static()

    def _static(self):
        info = _read("/proc/cpuinfo")
        name = re.search(r"model name\s*:\s*(.+)", info) or re.search(r"Model\s*:\s*(.+)", info)
        flags = re.search(r"flags\s*:\s*(.+)", info)
        cores = set()
        fast = {}
        for folder in glob.glob("/sys/devices/system/cpu/cpu[0-9]*"):
            siblings = _read(folder + "/topology/thread_siblings_list")
            if siblings:
                cores.add(siblings)
                fast[siblings] = int(_read(folder + "/cpufreq/cpuinfo_max_freq", "0") or 0)
        top = max(fast.values(), default=0)
        strong = sum(1 for value in fast.values() if value >= top * 0.8) if top else len(cores)
        label = name.group(1) if name else os.uname().machine
        label = re.sub(r"\((R|TM)\)|\bCPU\b|\d+th Gen |@.*", "", label)
        return {
            "cpu": re.sub(r"\s+", " ", label).strip(),
            "threads": os.cpu_count() or 1,
            "cores": len(cores) or max(1, (os.cpu_count() or 2) // 2),
            "fast_cores": strong or len(cores) or 1,
            "avx2": bool(flags and "avx2" in flags.group(1).split()),
            "machine": os.uname().machine,
        }

    def memory(self):
        values = {}
        for line in _read("/proc/meminfo").splitlines():
            key, _, rest = line.partition(":")
            values[key] = int(rest.split()[0]) * 1024
        total = values.get("MemTotal", 0)
        free = values.get("MemAvailable", 0)
        return {
            "total": total, "free": free, "used": total - free,
            "swap_total": values.get("SwapTotal", 0),
            "swap_used": values.get("SwapTotal", 0) - values.get("SwapFree", 0),
        }

    def cpu_busy(self):
        fields = [int(value) for value in _read("/proc/stat").splitlines()[0].split()[1:9]]
        idle, total = fields[3] + fields[4], sum(fields)
        with self.lock:
            previous, self.previous = self.previous, (idle, total)
        if not previous or total == previous[1]:
            return 0.0
        return round(100 * (1 - (idle - previous[0]) / (total - previous[1])), 1)

    def cpu_heat(self):
        for folder in glob.glob("/sys/class/hwmon/hwmon*"):
            if _read(folder + "/name") in ("coretemp", "k10temp", "zenpower", "cpu_thermal"):
                value = _read(folder + "/temp1_input")
                if value.isdigit():
                    return round(int(value) / 1000)
        return None

    def gpus(self):
        found = self.nvidia.read()
        for card in sorted(glob.glob("/sys/class/drm/card[0-9]*")):
            if "-" in os.path.basename(card):
                continue
            device = card + "/device"
            vendor = _read(device + "/vendor")
            if vendor not in ("0x1002", "0x8086"):
                continue
            if card not in self.names:
                self.names[card] = _pci_name(device)
            total = int(_read(device + "/mem_info_vram_total", "0") or 0)
            used = int(_read(device + "/mem_info_vram_used", "0") or 0)
            shared = total < 2 * 1024 ** 3
            if shared:
                memory = self.memory()
                total = int(_read(device + "/mem_info_gtt_total", "0") or 0) or memory["total"] // 2
                used = int(_read(device + "/mem_info_gtt_used", "0") or 0)
            busy = _read(device + "/gpu_busy_percent")
            found.append({
                "name": self.names[card], "vendor": "amd" if vendor == "0x1002" else "intel",
                "total": total, "used": used, "free": max(0, total - used),
                "busy": int(busy) if busy.isdigit() else None, "heat": None, "watts": None, "shared": shared,
            })
        return found

    def disk(self, folder):
        usage = shutil.disk_usage(folder)
        return {"total": usage.total, "free": usage.free, "used": usage.used}

    def snapshot(self, folder="/"):
        return {
            **self.static, "busy": self.cpu_busy(), "heat": self.cpu_heat(),
            "memory": self.memory(), "gpus": self.gpus(), "disk": self.disk(folder), "time": time.time(),
        }


hardware = Hardware()
