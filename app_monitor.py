"""Windows 按应用实时流量监控 (ETW + psutil + tkinter)
需要管理员权限运行。 pip install psutil pywintrace
"""
import ctypes
import sys
import threading
import time
import tkinter as tk
from collections import defaultdict
from tkinter import ttk, messagebox

import psutil

# Microsoft-Windows-Kernel-Network
KERNEL_NETWORK = "{7DD42A49-5329-4832-8DFD-43D979153A88}"
SEND_IDS = {10, 26, 42, 58}  # TCPv4/TCPv6/UDPv4/UDPv6 send
RECV_IDS = {11, 27, 43, 59}  # 对应 recv

lock = threading.Lock()
sent = defaultdict(int)  # pid -> 累计上传字节
recv = defaultdict(int)  # pid -> 累计下载字节


def fmt_speed(b):
    for u in ("B/s", "KB/s", "MB/s", "GB/s"):
        if b < 1024:
            return f"{b:.1f} {u}"
        b /= 1024
    return f"{b:.1f} TB/s"


def fmt_size(b):
    for u in ("B", "KB", "MB", "GB"):
        if b < 1024:
            return f"{b:.1f} {u}"
        b /= 1024
    return f"{b:.1f} TB"


def link_speed_mbps():
    """已连接网卡的协商带宽(Mbps), 只读系统信息, 不耗流量"""
    best = 0
    try:
        for name, st in psutil.net_if_stats().items():
            if st.isup and st.speed and "loopback" not in name.lower():
                best = max(best, st.speed)
    except Exception:
        pass
    return best


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def on_event(event):
    try:
        eid, d = event
        if eid in SEND_IDS:
            target = sent
        elif eid in RECV_IDS:
            target = recv
        else:
            return
        pid = d.get("PID")
        if pid is None:
            pid = d.get("EventHeader", {}).get("ProcessId")
        size = int(d.get("size", 0))
        if pid is None:
            return
        with lock:
            target[int(pid)] += size
    except Exception:
        pass


def start_etw():
    import etw
    providers = [etw.ProviderInfo("Kernel-Network", etw.GUID(KERNEL_NETWORK))]
    job = etw.ETW(providers=providers, event_callback=on_event)
    job.start()
    return job


TOP_N = 5  # 悬浮窗显示的应用数
BG = "#1e1e1e"


class App:
    def __init__(self):
        self.root = tk.Tk()
        r = self.root
        r.overrideredirect(True)           # 无边框
        r.attributes("-topmost", True)
        r.attributes("-alpha", 0.78)       # 半透明
        r.configure(bg=BG)
        r.geometry("+80+80")

        mono = ("Consolas", 9)
        self.head = tk.Label(r, bg=BG, fg="#ffffff", font=("Consolas", 10, "bold"), anchor="w")
        self.rows = [tk.Label(r, bg=BG, fg="#cccccc", font=mono, anchor="w") for _ in range(TOP_N)]
        self.foot = tk.Label(r, bg=BG, fg="#7ee787", font=("Consolas", 9, "bold"), anchor="w")
        for w in [self.head, *self.rows, self.foot]:
            w.pack(fill="x", padx=6, pady=0)

        # 拖动 + 右键菜单
        menu = tk.Menu(r, tearoff=0)
        menu.add_command(label="退出", command=r.destroy)
        for w in [r, self.head, self.foot, *self.rows]:
            w.bind("<ButtonPress-1>", self.start_drag)
            w.bind("<B1-Motion>", self.drag)
            w.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))

        self.t0 = time.time()
        self.link = link_speed_mbps()
        self.names = {}
        self.last = {}
        self.last_t = time.time()
        self.tick()

    def start_drag(self, e):
        self.dx, self.dy = e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y()

    def drag(self, e):
        self.root.geometry(f"+{e.x_root - self.dx}+{e.y_root - self.dy}")

    def name_of(self, pid):
        if pid not in self.names:
            try:
                self.names[pid] = psutil.Process(pid).name()
            except Exception:
                self.names[pid] = "System" if pid in (0, 4) else "(已退出)"
        return self.names[pid]

    def tick(self):
        now = time.time()
        dt = max(now - self.last_t, 1e-6)
        with lock:
            s, v = dict(sent), dict(recv)
        rows = []
        tu = td = 0
        for pid in set(s) | set(v):
            ps, pr = s.get(pid, 0), v.get(pid, 0)
            ls, lr = self.last.get(pid, (ps, pr))
            up, down = (ps - ls) / dt, (pr - lr) / dt
            tu += up
            td += down
            rows.append((up + down, pid, up, down, ps + pr))
            self.last[pid] = (ps, pr)
        self.last_t = now
        rows.sort(reverse=True)

        pct = ""
        if self.link:
            cap = self.link * 1e6 / 8
            pct = f" {(tu + td) / cap * 100:.0f}%/{self.link}M"
        self.head.config(text=f"↑{fmt_speed(tu)} ↓{fmt_speed(td)}{pct}")
        for i, lab in enumerate(self.rows):
            if i < len(rows):
                _, pid, up, down, tot = rows[i]
                lab.config(text=f"{self.name_of(pid)[:14]:<14} ↑{fmt_speed(up):>9} ↓{fmt_speed(down):>9}")
            else:
                lab.config(text="")
        all_up, all_down = sum(s.values()), sum(v.values())
        el = int(now - self.t0)
        self.foot.config(text=f"总 {fmt_size(all_up + all_down)} ↑{fmt_size(all_up)} ↓{fmt_size(all_down)} {el // 3600:02d}:{el % 3600 // 60:02d}:{el % 60:02d}")
        self.root.after(1000, self.tick)



def main():
    if sys.platform != "win32":
        print("仅支持 Windows")
        return
    if not is_admin():
        # 以管理员身份重新启动
        ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, " ".join(f'"{a}"' for a in sys.argv), None, 1)
        return
    try:
        job = start_etw()
    except Exception as e:
        messagebox.showerror("启动失败", f"无法启动 ETW 监听:\n{e}")
        return
    app = App()
    try:
        app.root.mainloop()
    finally:
        try:
            job.stop()
        except Exception:
            pass


if __name__ == "__main__":
    main()
