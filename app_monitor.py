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


class App:
    def __init__(self):
        self.root = tk.Tk()
        r = self.root
        r.title("应用流量监控")
        r.geometry("720x480")
        r.attributes("-topmost", True)

        cols = ("name", "pid", "up", "down", "total")
        heads = ("应用", "PID", "上传速度", "下载速度", "累计流量")
        widths = (220, 70, 110, 110, 150)
        self.tree = ttk.Treeview(r, columns=cols, show="headings")
        for c, h, w in zip(cols, heads, widths):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor="w" if c == "name" else "e")
        self.tree.pack(fill="both", expand=True)

        self.status = tk.Label(r, anchor="w", text="")
        self.status.pack(fill="x")
        self.total_label = tk.Label(r, anchor="w", fg="#0a6", font=("", 12, "bold"))
        self.total_label.pack(fill="x")
        self.t0 = time.time()

        self.link = link_speed_mbps()
        self.names = {}
        self.last = {}  # pid -> (sent, recv)
        self.last_t = time.time()
        self.tick()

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
        for pid in set(s) | set(v):
            ps, pr = s.get(pid, 0), v.get(pid, 0)
            ls, lr = self.last.get(pid, (ps, pr))
            up, down = (ps - ls) / dt, (pr - lr) / dt
            rows.append((down + up, pid, up, down, ps + pr))
            self.last[pid] = (ps, pr)
        self.last_t = now
        rows.sort(reverse=True)

        self.tree.delete(*self.tree.get_children())
        tu = td = 0
        for _, pid, up, down, tot in rows[:60]:
            tu += up
            td += down
            self.tree.insert("", "end", values=(
                self.name_of(pid), pid, fmt_speed(up), fmt_speed(down), fmt_size(tot)))
        all_up, all_down = sum(s.values()), sum(v.values())
        elapsed = int(now - self.t0)
        self.total_label.config(text=(
            f"  自打开起 {elapsed // 3600:02d}:{elapsed % 3600 // 60:02d}:{elapsed % 60:02d}  "
            f"总流量 {fmt_size(all_up + all_down)}  (↑ {fmt_size(all_up)}  ↓ {fmt_size(all_down)})"))
        if self.link:
            cap = self.link * 1e6 / 8  # 字节/秒
            bw = f"   |   网卡带宽 {self.link} Mbps   占用 ↑ {tu / cap * 100:.1f}%  ↓ {td / cap * 100:.1f}%"
        else:
            bw = "   |   网卡带宽 未知"
        self.status.config(text=f"  合计  ↑ {fmt_speed(tu)}   ↓ {fmt_speed(td)}" + bw)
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
