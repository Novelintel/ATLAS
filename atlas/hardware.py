import ctypes
import glob
import os
import re
import shutil
import subprocess
import threading
import time

SYS = "/sys"


def read(path, fallback=""):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read().strip()
    except OSError:
        return fallback


def number(path):
    value = read(path)
    return int(value) if value.isdigit() else None


def times():
    fields = [int(value) for value in read("/proc/stat").splitlines()[0].split()[1:9]]
    return sum(fields) - fields[3] - fields[4], sum(fields)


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

    def watts(self):
        found = []
        for handle in self.handles:
            power = ctypes.c_uint()
            if self.lib.nvmlDeviceGetPowerUsage(handle, ctypes.byref(power)) == 0:
                found.append(power.value / 1000)
        return found

    def limits(self):
        found = []
        for handle in self.handles:
            power = ctypes.c_uint()
            if self.lib.nvmlDeviceGetEnforcedPowerLimit(handle, ctypes.byref(power)) == 0:
                found.append(power.value / 1000)
        return found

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
        info = read("/proc/cpuinfo")
        name = re.search(r"model name\s*:\s*(.+)", info) or re.search(r"Model\s*:\s*(.+)", info)
        flags = re.search(r"flags\s*:\s*(.+)", info)
        cores = set()
        fast = {}
        for folder in glob.glob(f"{SYS}/devices/system/cpu/cpu[0-9]*"):
            siblings = read(folder + "/topology/thread_siblings_list")
            if siblings:
                cores.add(siblings)
                fast[siblings] = int(read(folder + "/cpufreq/cpuinfo_max_freq", "0") or 0)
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
        for line in read("/proc/meminfo").splitlines():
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
        now = times()
        with self.lock:
            before, self.previous = self.previous, now
        if not before or now[1] == before[1]:
            return 0.0
        return round(100 * (now[0] - before[0]) / (now[1] - before[1]), 1)

    def cpu_heat(self):
        for folder in glob.glob(f"{SYS}/class/hwmon/hwmon*"):
            if read(folder + "/name") in ("coretemp", "k10temp", "zenpower", "cpu_thermal"):
                value = read(folder + "/temp1_input")
                if value.isdigit():
                    return round(int(value) / 1000)
        return None

    def cards(self):
        for card in sorted(glob.glob(f"{SYS}/class/drm/card[0-9]*")):
            if "-" not in os.path.basename(card) and read(card + "/device/vendor") in ("0x1002", "0x8086"):
                yield card, (number(card + "/device/mem_info_vram_total") or 0) < 2 * 1024 ** 3

    def sensors(self, card):
        place = next(iter(glob.glob(card + "/device/hwmon/hwmon*")), "/nonexistent")
        heat = number(place + "/temp1_input")
        watts = number(place + "/power1_average") or number(place + "/power1_input")
        most = number(place + "/power1_cap") or number(place + "/power1_max") or 0
        return {"heat": round(heat / 1000) if heat else None, "watts": round(watts / 1e6, 1) if watts else None, "energy": number(place + "/energy1_input"), "most": most / 1e6}

    def gpus(self):
        found = self.nvidia.read()
        for card, shared in self.cards():
            device = card + "/device"
            if card not in self.names:
                self.names[card] = _pci_name(device)
            kind = "gtt" if shared else "vram"
            total, used = number(f"{device}/mem_info_{kind}_total") or 0, number(f"{device}/mem_info_{kind}_used") or 0
            total = total or self.memory()["total"] // 2
            busy, sensors = number(device + "/gpu_busy_percent"), self.sensors(card)
            found.append({
                "name": self.names[card], "vendor": "amd" if read(device + "/vendor") == "0x1002" else "intel",
                "total": total, "used": used, "free": max(0, total - used),
                "busy": busy, "heat": sensors["heat"], "watts": sensors["watts"], "shared": shared,
            })
        return found

    def disk(self, folder):
        usage = shutil.disk_usage(folder)
        return {"total": usage.total, "free": usage.free, "used": usage.used}

    def drive(self, path):
        path, place, source = os.path.realpath(path) + "/", "", ""
        for line in read("/proc/self/mountinfo").splitlines():
            left, _, right = line.partition(" - ")
            point = re.sub(r"\\(\d{3})", lambda found: chr(int(found[1], 8)), left.split()[4])
            if path.startswith(point.rstrip("/") + "/") and len(point) >= len(place):
                place, source = point, right.split()[1]
        return self.pace(os.path.basename(os.path.realpath(source)))

    def pace(self, name, depth=0):
        folder = os.path.realpath(f"{SYS}/class/block/{name}")
        if not name or not os.path.isdir(folder):
            return 0
        below = os.listdir(folder + "/slaves") if depth < 6 and os.path.isdir(folder + "/slaves") else []
        if below:
            return min(self.pace(item, depth + 1) for item in below)
        turning = read(folder + "/queue/rotational") or read(os.path.dirname(folder) + "/queue/rotational")
        return 1e8 if turning != "0" or "/usb" in folder or name.startswith("mmcblk") else 2.5e9 if name.startswith("nvme") else 4.5e8

    def snapshot(self, folder="/"):
        return {
            **self.static, "busy": self.cpu_busy(), "heat": self.cpu_heat(),
            "memory": self.memory(), "gpus": self.gpus(), "disk": self.disk(folder), "time": time.time(),
        }


hardware = Hardware()
