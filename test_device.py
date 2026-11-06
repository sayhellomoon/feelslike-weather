#!/usr/bin/env python3
"""
Qi温 v1.4.2 真机选项卡性能回归脚本（多机版）

本轮回归机型：红米 K60、红米 K90 MAX
用法：
    python test_device.py                 # 自动识别已连接的目标红米机型并依次测试
    python test_device.py -s <序列号>      # 多设备时只测指定序列号
    python test_device.py --tag K60       # 只测指定机型（K60 / K90MAX）
    python test_device.py --skip-install  # 跳过卸载重装（已装好时使用）

MIUI / Redmi 真机前置条件（设置 → 更多设置 → 开发者选项）：
    1. USB 调试：已开启
    2. USB 安装：已开启（允许通过 USB 安装应用，否则 adb install 被拦截）
    3. USB 调试（安全设置）：已开启（允许通过 USB 调试修改权限/模拟点击）
    4. USB 连接模式选择：传输文件（MTP），不要用「仅充电」
    5. 弹出「是否允许 USB 调试」勾选一律允许；adb install 时手机端需手动点继续

检测项（8 组用例，覆盖远距离跳转 + 首入速查表懒加载）：
    (0→5),(5→0),(0→2),(3→5),(4→1),(2→0),(0→3),(1→4)
    - 读取 window.__qiwenPerf.lastSwitch：t0 / tVisual / tSettled
      判定：tSettled - t0 ≤ 150ms
    - adb shell dumpsys gfxinfo framestats：
      原生总帧/Janky%/P50-P99（参考）+ FrameTimeline 迟到帧硬判：
      ≥2 vsync 预算=掉帧（记录），≥4 vsync=严重卡顿（不允许）
    - 吸附精度 / 指示器对位 / 轨道高度 / backdrop-filter / 控制台错误
    - 每台手机独立报告，截图 test_<机型标识>_screenshot.png
"""
import subprocess, json, time, sys, re, os
import threading, socket, base64, struct, urllib.request

PKG = "com.weather.feelslike"
ACTIVITY = f"{PKG}/.MainActivity"
APK_NAME = "Qi温-v1.4.2.apk"
CDP_PORT = 9222  # 多机串行执行，复用同一转发端口
LATENCY_TARGET_MS = 150
# 帧率口径（120Hz 高刷）：
#   gfxinfo 原生 Janky% 按 vsync 预算判定，120Hz 下 12ms 帧（=60fps 流畅）也被计 jank，
#   该数值只作参考、不参与 PASS。真正肉眼可察的卡顿用 FrameTimeline 迟到帧：
#   VSync 晚于 IntendedVsync ≥2 个 vsync 预算 = 掉帧（记录），≥4 个预算 = 严重卡顿。
#   硬判规则：单用例窗口内严重帧 ≤1（真机实测约 0.2% 帧为 HyperOS 后台调度孤立抖动），
#   且不允许任何 ≥6 预算（≈50ms）的冻结帧、不允许连续严重卡顿。
SEVERE_JANK_LIMIT = 1    # 单用例允许的严重卡顿帧数（≥4 vsync，≈33ms@120Hz）
FREEZE_BUDGETS = 6       # 单帧迟到 ≥6 预算（≈50ms）无论如何判失败

TESTS = [(0, 5), (5, 0), (0, 2), (3, 5), (4, 1), (2, 0), (0, 3), (1, 4)]
EXPECTED_TABS = ['5', '0', '2', '5', '1', '0', '3', '4']

# ---------------------------------------------------------------------------
# 机型配置：本轮回归范围 = 红米 K60 / 红米 K90 MAX
# 匹配优先级：ro.product.marketname > ro.product.device(codename) > model
# ---------------------------------------------------------------------------
TARGET_PROFILES = [
    {
        "tag": "K60",
        "name": "Redmi K60",
        "market_re": r"^Redmi K60$",
        "codenames": ["mondrian"],
        "models": ["23013RK75C"],
    },
    {
        "tag": "K90MAX",
        "name": "Redmi K90 MAX",
        "market_re": r"Redmi K90\s*MAX",
        "codenames": [],  # K90 MAX 首次接入后用 getprop ro.product.device 补充
        "models": [],
    },
    # --- iQOO Neo8 Pro 分支（本轮暂停测试；后续需要时整体取消注释即可启用，无需重写）---
    # {
    #     "tag": "NEO8PRO",
    #     "name": "iQOO Neo8 Pro",
    #     "market_re": r"iQOO Neo8\s*Pro",
    #     "codenames": [],  # 接入后补充：getprop ro.product.device
    #     "models": [],     # 接入后补充：getprop ro.product.model（如 V2302A）
    # },
]


# ---------------------------------------------------------------------------
# ADB 封装：兼容 PATH 中的 adb 与 android-tc 缓存目录；所有调用可带 -s 序列号
# ---------------------------------------------------------------------------
def find_adb():
    """优先 PATH 中的 adb，其次 android-tc / 常见 SDK 缓存路径"""
    try:
        r = subprocess.run(["adb", "version"], capture_output=True, text=True, timeout=5)
        if r.returncode == 0:
            return ["adb"]
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    candidates = [
        os.path.expanduser(r"~\.cache\android-tc\sdk\platform-tools\adb.exe"),
        os.path.expanduser(r"~\AppData\Local\Android\Sdk\platform-tools\adb.exe"),
    ]
    for p in candidates:
        if os.path.isfile(p):
            return [p]
    return ["adb"]


ADB_CMD = find_adb()


def adb(args, serial=None, timeout=30, binary=False):
    cmd = [*ADB_CMD]
    if serial:
        cmd += ["-s", serial]
    cmd += args
    r = subprocess.run(cmd, capture_output=True, timeout=timeout)
    if binary:
        return r.stdout
    out = r.stdout.decode("utf-8", "replace").strip()
    err = r.stderr.decode("utf-8", "replace").strip()
    return out + (("\n" + err) if err and r.returncode else "")


def shell(cmd, serial=None, timeout=30):
    return adb(["shell", cmd], serial=serial, timeout=timeout)


# ---------------------------------------------------------------------------
# 设备发现与机型识别
# ---------------------------------------------------------------------------
def list_devices():
    """返回 [(serial, state, info)]，state ∈ device/unauthorized/offline/..."""
    out = adb(["devices", "-l"], timeout=10)
    devs = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line or "List of devices" in line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        info = {}
        for kv in parts[2:]:
            if ":" in kv:
                k, v = kv.split(":", 1)
                info[k] = v
        devs.append((serial, state, info))
    return devs


def get_props(serial):
    keys = {
        "market": "ro.product.marketname",
        "codename": "ro.product.device",
        "model": "ro.product.model",
        "brand": "ro.product.brand",
        "android": "ro.build.version.release",
        "miui": "ro.miui.ui.version.name",
    }
    vals = {}
    for k, prop in keys.items():
        vals[k] = shell(f"getprop {prop}", serial=serial, timeout=10)
    return vals


def match_profile(vals):
    for prof in TARGET_PROFILES:
        mkt = vals.get("market", "")
        if mkt and re.search(prof["market_re"], mkt, re.IGNORECASE):
            return prof
        cod = vals.get("codename", "")
        if cod and cod in prof["codenames"]:
            return prof
        mdl = vals.get("model", "")
        if mdl and mdl in prof["models"]:
            return prof
    return None


def select_targets(ready, forced_serial=None, forced_tag=None):
    """ready=[(serial,profile,vals)]；返回最终要测的目标列表。
    多设备且未指定时：交互提示选择（非 TTY 环境默认测全部已识别目标）。"""
    if forced_serial:
        picked = [r for r in ready if r[0] == forced_serial]
        if not picked:
            print(f"❌ 序列号 {forced_serial} 不在已授权设备列表中")
        return picked
    if forced_tag:
        picked = [r for r in ready if r[1] and r[1]["tag"] == forced_tag]
        if not picked:
            print(f"❌ 未找到机型标识 {forced_tag}（已连接："
                  + ", ".join(f"{r[1]['tag'] if r[1] else '未知'}({r[0]})" for r in ready) + "）")
        return picked

    recognized = [r for r in ready if r[1]]
    unknown = [r for r in ready if not r[1]]

    if len(ready) <= 1:
        return recognized  # 0 或 1 台直接返回

    print("\n检测到多台设备：")
    for i, (s, prof, vals) in enumerate(ready):
        name = prof["name"] if prof else (vals.get("market") or vals.get("model") or "未识别机型")
        tag = f" [{prof['tag']}]" if prof else " [非目标机型]"
        print(f"  {i + 1}. {s}  {name}{tag}")
    print("  输入编号测试指定设备，直接回车测试全部目标机型")
    try:
        choice = input("选择 > ").strip()
    except (EOFError, OSError):
        choice = ""
    if not choice:
        # 有已识别目标就只测目标；一台都识别不出时退回全部（让上层报错给出信息）
        return recognized if recognized else (recognized + unknown)
    try:
        idx = int(choice) - 1
        if 0 <= idx < len(ready):
            return [ready[idx]]
    except ValueError:
        pass
    print("输入无效，默认测试全部目标机型")
    return recognized


def print_miui_guidance():
    print("\n" + "=" * 66)
    print(" MIUI / Redmi 真机前置检查清单")
    print("=" * 66)
    print("  1. USB 调试：已开启（开发者选项）")
    print("  2. USB 安装：已开启（否则 adb install 会被系统拦截）")
    print("  3. USB 调试（安全设置）：已开启（允许模拟点击/权限修改）")
    print("  4. USB 连接模式：传输文件（MTP），勿用「仅充电」")
    print("  5. 手机端「允许 USB 调试」弹窗点允许；安装确认页点继续")
    print("=" * 66)


# ---------------------------------------------------------------------------
# 应用安装（先卸载旧版规避版本冲突）
# ---------------------------------------------------------------------------
def uninstall_old(serial):
    print(f"  [{serial}] 卸载旧版本 {PKG} ...", end=" ", flush=True)
    out = adb(["uninstall", PKG], serial=serial, timeout=60)
    if "Success" in out:
        print("已卸载")
    else:
        print("无需卸载（未安装）")


def install_apk(serial, apk_path):
    print(f"  [{serial}] 安装 {os.path.basename(apk_path)} ...", end=" ", flush=True)
    print("\n         ⚠️  若手机弹出安装确认，请在手机上点「继续」", flush=True)
    # -g 授予所有运行时权限；MIUI 安装确认可能耗时较长，给 180s
    out = adb(["install", "-g", apk_path], serial=serial, timeout=180)
    if "Success" in out:
        print("         ✅ 安装成功")
        return True
    print(f"\n         ❌ 安装失败: {out.strip()}")
    print("         请确认开发者选项中「USB 安装」已开启，并在手机端确认安装弹窗")
    return False


def installed_version(serial):
    out = shell(f"dumpsys package {PKG} | grep -E 'versionName|versionCode' | head -2",
                serial=serial, timeout=15)
    return re.sub(r"\s+", " ", out).strip()


# ---------------------------------------------------------------------------
# 设备唤醒 / 应用启动 / CDP 发现
# ---------------------------------------------------------------------------
def wake_and_unlock(serial):
    adb(["shell", "svc", "power", "stayon", "true"], serial=serial, timeout=10)
    shell("input keyevent KEYCODE_WAKEUP", serial=serial, timeout=10)
    time.sleep(0.4)
    # 无密码锁屏下上滑解锁；有密码时不生效（需用户手动解锁）
    shell("input swipe 720 2600 720 900 120", serial=serial, timeout=10)
    time.sleep(0.4)


def start_app(serial):
    shell(f"am start -n {ACTIVITY}", serial=serial, timeout=15)
    # 冷启动（尤其全新安装后首次）Resumed 可能超过 2.5s，轮询重试 4 次
    for _ in range(4):
        time.sleep(1.5)
        # HyperOS 该版本 dumpsys window 不输出 mCurrentFocus；
        # ResumedActivity 行稳定存在（dumpsys activity activities）
        out = shell("dumpsys activity activities | grep -E 'ResumedActivity' | head -3",
                    serial=serial, timeout=10)
        if re.search(r"ResumedActivity[^}]*" + re.escape(PKG), out):
            return True
    # 兜底：焦点窗口
    win = shell("dumpsys window | grep -iE 'mCurrentFocus|mFocusedApp' | head -3",
                serial=serial, timeout=10)
    return PKG in win


def find_webview_socket(serial):
    """新版 WebView 调试套接字带 PID 后缀，从 /proc/net/unix 里取真实名字。
    注意必须锚定行首抽象命名空间标记 @，否则会把浏览器进程残留的
    @browser_webview_devtools_remote_<pid> 子串误匹配进来（字母序还排在前面），
    导致 forward 到错误进程后 CDP 握手被对端关闭。"""
    out = shell("cat /proc/net/unix", serial=serial, timeout=10)
    names = sorted(set(re.findall(r"@(webview_devtools_remote(?:_\d+)?)", out)))
    return names[0] if names else None


def setup_cdp(serial, port):
    adb(["forward", "--remove", f"tcp:{port}"], serial=serial, timeout=5)
    sock = None
    for _ in range(10):
        sock = find_webview_socket(serial)
        if sock:
            break
        time.sleep(0.5)
    if not sock:
        print("❌ 未发现 WebView 调试套接字（webview_devtools_remote_*）")
        return None
    adb(["forward", f"tcp:{port}", f"localabstract:{sock}"], serial=serial, timeout=5)
    time.sleep(0.5)
    try:
        resp = urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5)
        tabs = json.loads(resp.read())
    except Exception as e:
        print(f"❌ CDP 连接失败: {e}")
        return None
    page = None
    for t in tabs:
        if t.get("type") == "page" and ("index.html" in t.get("url", "") or "file://" in t.get("url", "")):
            page = t
            break
    if not page:
        page = next((t for t in tabs if t.get("type") == "page"), None)
    if not page:
        print("❌ 未找到 WebView 页面；/json = " + str(tabs)[:200])
        return None
    print(f"  CDP 已连接: {page.get('title', '?')[:30]}")
    return page["webSocketDebuggerUrl"]


def get_screen_info(serial):
    """返回 (宽px, 高px, 刷新率Hz)"""
    size_out = shell("wm size", serial=serial, timeout=10)
    m = re.search(r"(\d+)x(\d+)", size_out)
    w, h = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    hz = 60.0
    disp = shell("dumpsys display | grep -m1 'renderFrameRate'", serial=serial, timeout=15)
    mh = re.search(r"renderFrameRate\s+([\d.]+)", disp)
    if mh:
        hz = float(mh.group(1))
    else:
        sf = shell("dumpsys SurfaceFlinger --display", serial=serial, timeout=15)
        rates = [float(x) for x in re.findall(r"([\d.]+)\s*Hz", sf + disp) if float(x) > 1]
        if rates:
            hz = max(rates)
    return w, h, hz


# ---------------------------------------------------------------------------
# gfxinfo 采集（兼容新旧两种 MIUI / Android 输出格式）
# ---------------------------------------------------------------------------
def gfxinfo_reset(serial):
    shell(f"dumpsys gfxinfo {PKG} reset", serial=serial, timeout=15)


def gfxinfo_collect(serial, hz=60.0):
    """framestats 输出同时包含统计段（Total/Janky/百分位）与逐帧 PROFILEDATA。

    返回：
      total/janky/jank_pct_raw/p50/p90/p95/p99 —— 系统原生口径（120Hz 下偏严，仅参考）
      interval_ms                              —— 实测 vsync 周期
      missed                                   —— VSync 晚于 IntendedVsync 的预算数明细
      dropped                                  —— ≥2 预算的迟到帧（肉眼可察掉帧）
      severe                                   —— ≥4 预算的迟到帧（严重卡顿，硬判项）
    """
    gfx = shell(f"dumpsys gfxinfo {PKG} framestats", serial=serial, timeout=15)

    def grab(pat, default=-1):
        m = re.search(pat, gfx)
        return int(m.group(1)) if m else default

    total = grab(r"Total frames rendered:\s*(\d+)")
    janky = grab(r"(?:Number Janky Frames|Janky frames):\s*(\d+)")
    mp = re.search(r"Janky frames:\s*\d+\s*\(([\d.]+)%\)", gfx)
    pct = float(mp.group(1)) if mp else -1.0
    pvals = {}
    if total > 0:  # 无帧（熄屏/后台）时百分位无意义，直接给 -1，避免正则误匹配
        for label, key in (("50", "p50"), ("90", "p90"), ("95", "p95"), ("99", "p99")):
            m = re.search(rf"{label}(?:st|nd|rd|th)\s*percentile:\s*(\d+)ms", gfx)
            if not m:  # 部分 HyperOS 简写为 "95th: 12"
                m = re.search(rf"{label}(?:st|nd|rd|th):\s*(\d+)(?:ms)?", gfx)
            pvals[key] = int(m.group(1)) if m else -1
    else:
        pvals = {"p50": -1, "p90": -1, "p95": -1, "p99": -1}

    # ---- 逐帧解析（FrameTimeline 新版 23 列；老版 14 列做兜底）----
    rows, in_prof, new_layout = [], False, True
    for line in gfx.splitlines():
        s = line.strip()
        if s == "---PROFILEDATA---":
            in_prof = not in_prof
            continue
        if not in_prof or not s or not s[0].isdigit():
            continue
        p = s.split(",")
        if len(p) >= 14 and all(x.lstrip("-").isdigit() for x in p if x):
            v = [int(x) if x else 0 for x in p]
            if len(v) < 23:
                new_layout = False
            rows.append(v)

    # 新版列：2 IntendedVsync / 3 VSync / 11 FrameInterval(ns)
    # 老版列：1 IntendedVsync / 2 VSync，无 FrameInterval
    iv_i, vs_i = (2, 3) if new_layout else (1, 2)
    intervals = [v[11] / 1e6 for v in rows if len(v) > 11 and 3e6 < v[11] < 34e6]
    interval_ms = sorted(intervals)[len(intervals) // 2] if intervals else 1000.0 / hz

    dropped = severe = 0
    missed = []
    for v in rows:
        if len(v) <= max(iv_i, vs_i):
            continue
        late_ms = max(0.0, (v[vs_i] - v[iv_i]) / 1e6)
        budgets = late_ms / interval_ms if interval_ms else 0
        if budgets >= 1.5:
            missed.append(int(round(budgets)))
        if budgets >= 1.5:
            dropped += 1
        if budgets >= 3.5:
            severe += 1

    return {"total": total, "janky": janky, "jank_pct_raw": pct,
            "interval_ms": round(interval_ms, 2),
            "dropped": dropped, "severe": severe, "missed": missed, **pvals}


# ---------------------------------------------------------------------------
# CDP WebSocket 客户端（纯标准库，RFC 6455）
# ---------------------------------------------------------------------------
class WSClient:
    def __init__(self, url):
        m = re.match(r"ws://([^:/]+):(\d+)(/.*)", url)
        if not m:
            raise ValueError(f"bad url: {url}")
        self.host, self.port, self.path = m.group(1), int(m.group(2)), m.group(3)
        self._sock = None
        self._lock = threading.Lock()
        self._id = 0
        self._pending = {}

    def connect(self):
        self._sock = socket.create_connection((self.host, self.port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {self.host}:{self.port}\r\n"
            f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self._sock.sendall(req.encode())
        resp = self._sock.recv(4096).decode()
        if "101" not in resp.splitlines()[0]:
            raise ConnectionError(f"WS handshake failed: {resp[:200]}")
        threading.Thread(target=self._recv_loop, daemon=True).start()

    def _recv_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self._sock.recv(n - len(buf))
            if not chunk:
                return None
            buf += chunk
        return buf

    def _recv_loop(self):
        try:
            while True:
                hdr = self._recv_exact(2)
                if not hdr:
                    break
                opcode = hdr[0] & 0x0F
                masked = (hdr[1] & 0x80) != 0
                length = hdr[1] & 0x7F
                if length == 126:
                    length = struct.unpack(">H", self._recv_exact(2))[0]
                elif length == 127:
                    length = struct.unpack(">Q", self._recv_exact(8))[0]
                mask_key = self._recv_exact(4) if masked else b""
                data = self._recv_exact(length)
                if masked:
                    data = bytes(b ^ mask_key[i % 4] for i, b in enumerate(data))
                if opcode == 0x1:
                    msg = json.loads(data.decode())
                    if "id" in msg and msg["id"] in self._pending:
                        self._pending[msg["id"]] = msg
        except Exception:
            pass

    def send(self, method, params=None):
        with self._lock:
            self._id += 1
            mid = self._id
            self._pending[mid] = None
        payload = json.dumps({"id": mid, "method": method, "params": params or {}}).encode()
        header = bytes([0x81])
        if len(payload) < 126:
            header += bytes([0x80 | len(payload)])
        elif len(payload) < 65536:
            header += bytes([0x80 | 126]) + struct.pack(">H", len(payload))
        else:
            header += bytes([0x80 | 127]) + struct.pack(">Q", len(payload))
        mask = os.urandom(4)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self._sock.sendall(header + masked)
        for _ in range(200):
            if self._pending[mid] is not None:
                return self._pending.pop(mid)
            time.sleep(0.05)
        self._pending.pop(mid, None)
        return None

    def eval(self, expr):
        r = self.send("Runtime.evaluate",
                      {"expression": expr, "awaitPromise": True, "returnByValue": True})
        if not r:
            return {"error": "CDP timeout"}
        if "error" in r:
            return {"error": str(r["error"])}
        res = r.get("result", {}).get("result", {})
        if res.get("type") == "undefined":
            return {"value": None}
        return res

    def screenshot(self, path):
        shot = self.send("Page.captureScreenshot", {"format": "png"})
        if shot and "result" in shot and "data" in shot["result"]:
            with open(path, "wb") as f:
                f.write(base64.b64decode(shot["result"]["data"]))
            return True
        return False

    def close(self):
        try:
            self._sock.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 单机完整测试
# ---------------------------------------------------------------------------
def run_device(serial, profile, vals, apk_path, skip_install=False):
    tag, name = profile["tag"], profile["name"]
    print("\n" + "#" * 70)
    print(f"# 机型: {name} [{tag}]   序列号: {serial}")
    print(f"# 系统: Android {vals.get('android','?')} / MIUI {vals.get('miui','?')} / "
          f"{vals.get('market','') or vals.get('model','')}")
    print("#" * 70)

    result = {"tag": tag, "name": name, "serial": serial, "passed": False,
              "cases": [], "error": None, "max_lat": None, "over": 0, "hz": None}

    # 1) 安装
    if not skip_install:
        uninstall_old(serial)
        if not install_apk(serial, apk_path):
            result["error"] = "APK 安装失败（检查 MIUI「USB 安装」开关与手机端确认弹窗）"
            return result
    ver = installed_version(serial)
    print(f"  当前版本: {ver or '未知'}")

    # 2) 唤醒 + 启动
    wake_and_unlock(serial)
    # HyperOS 实测不遵守 svc power stayon，屏幕仍会按系统超时熄屏导致 rAF 停跑；
    # 测试窗口内把熄屏超时延长到 10 分钟（finally 恢复原值）
    try:
        old_timeout = shell("settings get system screen_off_timeout",
                            serial=serial, timeout=5).strip()
        int(old_timeout)
    except (TypeError, ValueError):
        old_timeout = ""
    shell("settings put system screen_off_timeout 600000", serial=serial, timeout=5)
    if not start_app(serial):
        print("⚠️  未能确认应用在前台（如有锁屏密码请先解锁），继续尝试...")

    # 3) 屏幕信息
    sw, sh, hz = get_screen_info(serial)
    result["hz"] = hz
    print(f"  屏幕: {sw}x{sh} @ {hz:.0f}Hz" + ("  ⚠️ 建议开启高刷新率" if hz < 100 else ""))

    # 4) CDP
    ws_url = setup_cdp(serial, CDP_PORT)
    if not ws_url:
        result["error"] = "WebView CDP 不可用"
        if old_timeout:
            shell(f"settings put system screen_off_timeout {old_timeout}",
                  serial=serial, timeout=5)
        return result

    ws = WSClient(ws_url)
    try:
        ws.connect()
        ws.send("Page.enable")
        ws.send("Runtime.enable")
        time.sleep(1.5)

        init = ws.eval("JSON.stringify({panels:document.querySelectorAll('.panel').length,"
                           "tabs:document.querySelectorAll('.tab').length})").get("value")
        print(f"  页面状态: {init}")

        # 探针安装：长任务 + 控制台错误
        ws.eval("""window.__test={longTasks:[],errs:[]};
        window.onerror=function(m){window.__test.errs.push(m);return false;};
        if(window.PerformanceObserver){try{new PerformanceObserver(function(l){
          for(var e of l.getEntries())window.__test.longTasks.push(Math.round(e.duration));
        }).observe({entryTypes:['longtask']});}catch(e){}}
        window.__qiwenPerf=window.__qiwenPerf||{lastSwitch:null};'ok'""")

        def transition(to_idx):
            retried = False

            def fire():
                """reset + goTo + 轮询 tSettled；返回动画是否真实跑完（rAF 是否在跑）"""
                gfxinfo_reset(serial)
                ws.eval(f"""(function(){{
                  window.__test.longTasks=[];
                  window.__qiwenPerf.lastSwitch=null;
                  window.goTo({to_idx});
                  return 'ok';
                }})()""")
                # 窄窗口：轮询 tSettled，一旦落位立刻采集 gfx（统计窗口≈点击→视觉落位，
                # 不把后续空闲帧/探针强制布局帧计入动画掉帧）
                for _ in range(14):  # 最多 350ms
                    time.sleep(0.025)
                    pv = ws.eval("(window.__qiwenPerf.lastSwitch||0)&&"
                                 "window.__qiwenPerf.lastSwitch.tSettled||0").get("value")
                    if isinstance(pv, (int, float)) and pv > 0:
                        return True
                return False

            settled = fire()
            if not settled:
                # 350ms 内 tSettled 始终为 0：rAF 链路一帧未跑，几乎只可能是熄屏/锁屏
                # （合成器停止发 begin-frame）。唤醒设备后对本用例重试一次
                retried = True
                print(" ↻停滞唤醒重试", end="", flush=True)
                wake_and_unlock(serial)
                time.sleep(0.5)
                fire()
            gfx = gfxinfo_collect(serial, hz)
            # 落位收尾帧（contentVisibility 复位等）约 1-2 个 vsync，等它完成再做功能读取
            time.sleep(0.08)
            raw = ws.eval(f"""(function(){{
              var track=document.getElementById('panels');
              var w=track.clientWidth;
              var panels=document.querySelectorAll('.panel');
              var ind=document.getElementById('tabIndicator');
              var indR=ind.getBoundingClientRect();
              var tabR=document.querySelectorAll('.tab')[{to_idx}].getBoundingClientRect();
              var cs=getComputedStyle(ind);
              var bd=cs.backdropFilter||cs.webkitBackdropFilter||'';
              var pf=window.__qiwenPerf.lastSwitch;
              return JSON.stringify({{
                scrollDiff:Math.round(Math.abs(track.scrollLeft-{to_idx}*w)),
                activeTab:document.querySelectorAll('.tab.is-active')[0]
                  ?document.querySelectorAll('.tab.is-active')[0].dataset.tab:null,
                alignDiff:+(indR.left-tabR.left).toFixed(1),
                motionOn:document.querySelector('.tabs').classList.contains('tabs--motion'),
                bodyMotion:document.body.classList.contains('ui-motion'),
                trackH:Math.round(track.getBoundingClientRect().height),
                panelH:Math.round(panels[{to_idx}].getBoundingClientRect().height),
                backdrop:bd,
                longTasks:window.__test.longTasks.slice(),
                errs:window.__test.errs.slice(),
                perf:pf?JSON.stringify(pf):null,
              }});
            }})()""")
            data = json.loads(raw.get("value", "{}")) if raw.get("value") else {"error": raw}
            data["gfxinfo"] = gfx
            data["retried"] = retried
            return data

        # 预热：真实往返一次 0→5→0。作用：
        # 1) 保证第一组 0→5 产生真实动画（同 tab 时 goTo 早退不写探针）；
        # 2) 触发 GPU 升频/合成器首帧冷成本（实测安装后首次动画可达 190ms，
        #    属冷启动一次性开销，不计入稳态切换 SLA）
        ws.eval("window.goTo(5);'ok'")
        time.sleep(0.5)
        ws.eval("window.goTo(0);'ok'")
        time.sleep(0.6)

        print(f"\n  {'切换':>6} | {'t0→tVis→tSet':>18} | {'时延':>5} | "
              f"gfx(帧/迟帧/严重/P95) | {'吸附':>3} {'对位':>4} {'长任务':>4} | 结果")
        print("  " + "-" * 96)
        print("  口径：迟帧=迟到≥2个vsync预算；严重=迟到≥4预算（@120Hz≈33ms，肉眼可察卡顿）")

        all_pass = True
        for i, (frm, to) in enumerate(TESTS):
            d = transition(to)
            if "error" in d:
                print(f"  {frm}→{to}  CDP 错误: {d.get('error')}")
                all_pass = False
                result["cases"].append({"case": f"{frm}→{to}", "passed": False,
                                        "latency": None, "reason": "CDP error"})
                continue

            # __qiwenPerf 三时刻（兼容 CDP 返回嵌套对象或 JSON 字符串两种形态）
            t0 = tVis = tSet = None
            latency = None
            pf_raw = d.get("perf")
            if pf_raw:
                try:
                    pf = json.loads(pf_raw) if isinstance(pf_raw, str) else pf_raw
                    if isinstance(pf, dict):
                        t0, tVis, tSet = pf.get("t0"), pf.get("tVisual"), pf.get("tSettled")
                        if t0 is not None and tSet:
                            latency = round(float(tSet) - float(t0), 1)
                except (json.JSONDecodeError, TypeError, ValueError):
                    pass
            latency_ok = latency is not None and latency <= LATENCY_TARGET_MS

            def _ts(v):
                """时间戳显示：整数毫秒，异常值显示 N/A"""
                try:
                    return str(int(round(float(v))))
                except (TypeError, ValueError):
                    return "N/A"

            g = d["gfxinfo"]
            gt, gj = g["total"], g["janky"]
            jp = (gj / gt * 100) if gt > 0 and gj >= 0 else 0.0
            if g["jank_pct_raw"] >= 0:
                jp = g["jank_pct_raw"]
            gdrop, gsev = g["dropped"], g["severe"]
            gfreeze = any(b >= FREEZE_BUDGETS for b in g.get("missed", []))
            severe_ok = gsev <= SEVERE_JANK_LIMIT and not gfreeze

            scroll_ok = d.get("scrollDiff", 999) <= 2
            tab_ok = str(d.get("activeTab")) == EXPECTED_TABS[i]
            align_ok = abs(d.get("alignDiff", 999)) <= 2
            motion_off = not d.get("motionOn", True)
            height_ok = d.get("trackH") == d.get("panelH")
            no_long = len(d.get("longTasks", [])) == 0
            no_err = len(d.get("errs", [])) == 0

            ok = all([latency_ok, severe_ok, scroll_ok, tab_ok, align_ok,
                      motion_off, height_ok, no_long, no_err])
            if not ok:
                all_pass = False

            chain = (f"{_ts(t0)}→{_ts(tVis)}→{_ts(tSet)}"
                     if None not in (t0, tVis, tSet) else "N/A")
            print(f"  {frm}→{to:<4} | {chain:>18} | "
                  f"{(str(round(latency)) if latency is not None else 'N/A'):>5} | "
                  f"{gt:>4}/{gdrop:>3}/{gsev:>3}/{g['p95']:>4}ms "
                  f"[{jp:4.1f}%] | {d.get('scrollDiff','?'):>3} "
                  f"{d.get('alignDiff','?'):>4.0f} {len(d.get('longTasks',[])):>4} | "
                  f"{'✅' if ok else '❌'}")

            result["cases"].append({
                "case": f"{frm}→{to}", "passed": ok, "latency": latency,
                "t0": t0, "tVisual": tVis, "tSettled": tSet,
                "gfx_total": gt, "gfx_janky": gj, "jank_pct": round(jp, 1),
                "gfx_p95": g["p95"], "gfx_p99": g["p99"],
                "dropped": gdrop, "severe": gsev, "freeze": gfreeze,
                "long_tasks": d.get("longTasks", []),
                "errs": d.get("errs", []),
                "scroll_diff": d.get("scrollDiff"),
                "align_diff": d.get("alignDiff"),
            })

        # backdrop-filter 运动挂起验证（指示器 + 面板内 .card/.lw-btn，切到 tab1 让 .card 在场）
        ws.eval("window.goTo(0);'ok'")
        time.sleep(0.5)
        ws.eval("window.goTo(1);'ok'")
        time.sleep(0.05)  # 动画中段（90ms 动画，50ms 时处于中后段）
        mid_b = json.loads(ws.eval("""JSON.stringify({
          bodyMotion:document.body.classList.contains('ui-motion'),
          ind:getComputedStyle(document.getElementById('tabIndicator')).backdropFilter
            ||getComputedStyle(document.getElementById('tabIndicator')).webkitBackdropFilter,
          card:(function(){var c=document.querySelector('.card');return c?
            (getComputedStyle(c).backdropFilter||getComputedStyle(c).webkitBackdropFilter):'N/A';})()})""")
                          .get("value", "{}"))
        time.sleep(0.6)
        end_b = json.loads(ws.eval("""JSON.stringify({
          bodyMotion:document.body.classList.contains('ui-motion'),
          ind:getComputedStyle(document.getElementById('tabIndicator')).backdropFilter
            ||getComputedStyle(document.getElementById('tabIndicator')).webkitBackdropFilter,
          card:(function(){var c=document.querySelector('.card');return c?
            (getComputedStyle(c).backdropFilter||getComputedStyle(c).webkitBackdropFilter):'N/A';})()})""")
                          .get("value", "{}"))
        # backdrop 验证：blur 开启时运动中=none、静止恢复=blur；
        # blur 禁用时（body.no-blur，K90 MAX 自动或用户手动关闭）静止也=none，属正确行为
        blur_off = ws.eval("document.body.classList.contains('no-blur')").get("value") is True
        if blur_off:
            bd_ok = (mid_b.get("bodyMotion") is True
                     and mid_b.get("ind") == "none" and mid_b.get("card") == "none"
                     and end_b.get("bodyMotion") is False)
        else:
            bd_ok = (mid_b.get("bodyMotion") is True
                     and mid_b.get("ind") == "none" and mid_b.get("card") == "none"
                     and end_b.get("bodyMotion") is False
                     and "blur" in str(end_b.get("ind", ""))
                     and "blur" in str(end_b.get("card", "")))
        if not bd_ok:
            all_pass = False
        blur_tag = "（模糊已禁用 no-blur）" if blur_off else ""
        print(f"\n  backdrop-filter 运动挂起{blur_tag}：运动中 body.ui-motion={mid_b.get('bodyMotion')} "
              f"指示器={mid_b.get('ind','?')} 卡片={mid_b.get('card','?')}")
        print(f"                        静止恢复：body.ui-motion={end_b.get('bodyMotion')} "
              f"指示器={end_b.get('ind','?')} 卡片={end_b.get('card','?')} "
              f"{'✅' if bd_ok else '❌'}")

        # 汇总数据
        lats = [c["latency"] for c in result["cases"] if c["latency"] is not None]
        result["max_lat"] = max(lats) if lats else None
        result["over"] = sum(1 for x in lats if x > LATENCY_TARGET_MS)
        result["passed"] = all_pass

        # 单机报告
        print_device_report(result)

        # 截图（机型标识）
        shot_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 f"test_{tag}_screenshot.png")
        if ws.screenshot(shot_path):
            print(f"  截图已保存: {shot_path}")
        else:
            # 回退：adb 原生截屏
            png = adb(["exec-out", "screencap", "-p"], serial=serial, timeout=20, binary=True)
            if png[:4] == b"\x89PNG":
                with open(shot_path, "wb") as f:
                    f.write(png)
                print(f"  截图已保存(adb): {shot_path}")

    finally:
        ws.close()
        adb(["forward", "--remove", f"tcp:{CDP_PORT}"], serial=serial, timeout=5)
        adb(["shell", "svc", "power", "stayon", "false"], serial=serial, timeout=5)
        if old_timeout:  # 恢复系统原熄屏超时
            shell(f"settings put system screen_off_timeout {old_timeout}",
                  serial=serial, timeout=5)

    return result


def print_device_report(r):
    print("\n  " + "=" * 64)
    print(f"  {r['name']} [{r['tag']}] 性能报告")
    print("  " + "=" * 64)
    print(f"  刷新率: {r['hz']:.0f}Hz    判定: tSettled-t0 ≤ {LATENCY_TARGET_MS}ms；"
          f"严重卡顿帧(≥4 vsync)≤{SEVERE_JANK_LIMIT} 且无≥{FREEZE_BUDGETS}预算冻结帧")
    print(f"  {'Case':<6} | {'时延(ms)':>8} | {'总帧':>4} {'迟帧':>4} {'严重':>4} | "
          f"{'原生Jank':>8} | {'P95':>4} {'P99':>4} | 结果")
    print("  " + "-" * 72)
    for c in r["cases"]:
        lat = f"{c['latency']:.1f}" if c["latency"] is not None else "N/A"
        print(f"  {c['case']:<6} | {lat:>8} | {c['gfx_total']:>4} {c.get('dropped',0):>4} "
              f"{c.get('severe',0):>4} | {c['jank_pct']:>6.1f}% | "
              f"{c['gfx_p95']:>4} {c['gfx_p99']:>4} | {'✅' if c['passed'] else '❌'}")
    print("  " + "-" * 72)
    if r["max_lat"] is not None:
        print(f"  最大时延: {r['max_lat']:.1f}ms    超标: {r['over']}/{len(r['cases'])}")
    tf = sum(max(c["gfx_total"], 0) for c in r["cases"])
    df = sum(max(c.get("dropped", 0), 0) for c in r["cases"])
    sf = sum(max(c.get("severe", 0), 0) for c in r["cases"])
    if tf:
        print(f"  FrameTimeline: 迟帧(≥2预算) {df} / 严重(≥4预算) {sf}，窗口总帧 {tf}")
    jf = sum(max(c["gfx_janky"], 0) for c in r["cases"])
    if tf:
        print(f"  原生 Janky（{r['hz']:.0f}Hz 口径，仅参考）: {jf}/{tf} ({jf/tf*100:.1f}%)")
    fails = [c for c in r["cases"] if not c["passed"]]
    if fails:
        print("  失败明细:")
        for c in fails:
            reasons = []
            if c["latency"] is None:
                reasons.append("无探针数据")
            elif c["latency"] > LATENCY_TARGET_MS:
                reasons.append(f"时延 {c['latency']:.1f}ms > {LATENCY_TARGET_MS}ms")
            if c.get("freeze"):
                reasons.append("出现≥50ms冻结帧(≥6 vsync)")
            elif c.get("severe", 0) > SEVERE_JANK_LIMIT:
                reasons.append(f"严重卡顿 {c['severe']} 帧(≥4 vsync)")
            if c.get("long_tasks"):
                reasons.append(f"长任务{c['long_tasks']}ms")
            if c.get("errs"):
                reasons.append(f"JS错误{c['errs']}")
            if not reasons:
                reasons.append("吸附/对位/高度/运动态状态异常")
            print(f"    - {c['case']}: {' / '.join(reasons)}")
    print(f"  结论: {'✅ PASS' if r['passed'] else '❌ FAIL'}")
    print("  " + "=" * 64)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main():
    forced_serial = None
    forced_tag = None
    skip_install = False
    argv = sys.argv[1:]
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "-s" and i + 1 < len(argv):
            forced_serial = argv[i + 1]; i += 2
        elif a == "--tag" and i + 1 < len(argv):
            forced_tag = argv[i + 1]; i += 2
        elif a == "--skip-install":
            skip_install = True; i += 1
        else:
            i += 1

    print("=" * 66)
    print(" Qi温 v1.4.2 真机回归（红米 K60 / K90 MAX）")
    print("=" * 66)
    print(f" ADB: {ADB_CMD[0]}")
    print_miui_guidance()

    apk_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dist", APK_NAME)
    if not os.path.isfile(apk_path):
        print(f"❌ 未找到安装包: {apk_path}")
        sys.exit(2)

    devs = list_devices()
    if not devs:
        print("❌ 未检测到任何设备。请检查 USB 连接 / MTP 模式 / ADB 驱动")
        sys.exit(1)

    print("\n已连接设备:")
    ready = []
    for serial, state, info in devs:
        extra = info.get("model", "")
        print(f"  - {serial}  [{state}]  {extra}")
        if state == "unauthorized":
            print("    ⚠️  请在手机上勾选「允许 USB 调试」")
        elif state == "offline":
            print("    ⚠️  设备 offline，请重插 USB 或重开调试开关")
        elif state == "device":
            vals = get_props(serial)
            prof = match_profile(vals)
            if prof:
                print(f"    → 识别为目标机型: {prof['name']} [{prof['tag']}]")
            else:
                print(f"    → 非目标机型: {vals.get('market','') or vals.get('model','')}")
            ready.append((serial, prof, vals))

    targets = select_targets(ready, forced_serial, forced_tag)
    # 非目标机型（如未启用的 iQOO）即使被选中也不给跑
    targets = [t for t in targets if t[1]]
    if not targets:
        print("\n❌ 没有可测的目标红米机型（K60 / K90 MAX 均未授权连接）")
        connected_tags = {p["tag"] for _, p, _ in ready if p}
        for prof in TARGET_PROFILES:
            status = "已连接" if prof["tag"] in connected_tags else "未连接(SKIP)"
            print(f"    {prof['name']}: {status}")
        summary_skiplist(ready)
        sys.exit(1)

    results = []
    for serial, prof, vals in targets:
        r = run_device(serial, prof, vals, apk_path, skip_install=skip_install)
        results.append(r)

    print_aggregate(results, ready)
    sys.exit(0 if all(r["passed"] and not r["error"] for r in results) else 1)


def summary_skiplist(ready):
    connected = {p["tag"] for _, p, _ in ready if p}
    for prof in TARGET_PROFILES:
        print(f"    {prof['name']}: {'已连接' if prof['tag'] in connected else '未连接'}")
    # iQOO 分支当前处于注释禁用状态
    print("    iQOO Neo8 Pro: 本轮禁用（代码分支已注释保留）")


def print_aggregate(results, ready=None):
    print("\n" + "=" * 66)
    print(" 双机回归汇总")
    print("=" * 66)
    for prof in TARGET_PROFILES:
        r = next((x for x in results if x["tag"] == prof["tag"]), None)
        if r:
            if r["error"]:
                print(f"  {prof['name']:<16} ❌ ERROR  {r['error']}")
            else:
                timeout_cases = [c["case"] for c in r["cases"]
                                 if c["latency"] is not None and c["latency"] > LATENCY_TARGET_MS]
                other_fail = [c["case"] for c in r["cases"]
                              if not c["passed"] and c["case"] not in timeout_cases]
                maxlat = f"{r['max_lat']:.1f}ms" if r["max_lat"] is not None else "N/A"
                mark = "✅ PASS" if r["passed"] else "❌ FAIL"
                print(f"  {prof['name']:<16} {mark}  最大时延={maxlat}  "
                      f"超时={r['over']}/{len(r['cases'])}  超时case={timeout_cases or '无'}")
                if other_fail:
                    print(f"  {'':<16}     其它失败case={other_fail}（卡顿/功能项，详见单机报告）")
        else:
            print(f"  {prof['name']:<16} ⏭️  SKIP  设备未连接/未授权")
    # iQOO 分支保留提示
    print("  iQOO Neo8 Pro    ⏸️  已禁用（test_device.py 中 Profile 分支注释保留，启用即可测）")
    print("=" * 66)
    if all(r["passed"] and not r["error"] for r in results):
        print(" ✅ 已测机型全部达标（tSettled-t0 ≤ 150ms，无超时 case）")
    else:
        print(" ❌ 存在未达标机型/错误，请查看上方失败明细")
    print("=" * 66)


if __name__ == "__main__":
    main()
