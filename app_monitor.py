"""Windows 按应用实时流量监控 (ETW + psutil + tkinter)
需要管理员权限运行。 pip install psutil pywintrace
"""
import csv
import ctypes
import sys
import threading
import time
import tkinter as tk
from collections import defaultdict
from tkinter import filedialog, messagebox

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

        # 顶栏: 红黄绿按钮 + 导出
        bar = tk.Frame(r, bg=BG)
        bar.pack(fill="x", padx=6, pady=(5, 2))
        self.dots = tk.Canvas(bar, width=58, height=14, bg=BG, highlightthickness=0)
        self.dots.pack(side="left")
        for i, (color, cmd) in enumerate((("#ff5f57", self.close),
                                          ("#febc2e", self.minimize),
                                          ("#28c840", self.maximize))):
            tag = f"d{i}"
            self.dots.create_oval(2 + i * 19, 2, 14 + i * 19, 14, fill=color, outline="", tags=tag)
            self.dots.tag_bind(tag, "<Button-1>", lambda e, c=cmd: c())
        self.export_btn = tk.Label(bar, text="导出", bg="#333333", fg="#dddddd",
                                   font=("Microsoft YaHei UI", 8), padx=6, cursor="hand2")
        self.export_btn.pack(side="right")
        self.export_btn.bind("<Button-1>", lambda e: self.export_csv())

        mono = ("Consolas", 9)
        self.head = tk.Label(r, bg=BG, fg="#ffffff", font=("Consolas", 10, "bold"), anchor="w")
        self.body = tk.Frame(r, bg=BG)
        self.rows = [tk.Label(self.body, bg=BG, fg="#cccccc", font=mono, anchor="w") for _ in range(TOP_N)]
        self.foot = tk.Label(self.body, bg=BG, fg="#7ee787", font=("Consolas", 9, "bold"), anchor="w")
        self.head.pack(fill="x", padx=6)
        self.body.pack(fill="x")
        for w in [*self.rows, self.foot]:
            w.pack(fill="x", padx=6)

        # 拖动 (点击空白/文字处)
        for w in [r, bar, self.head, self.body, self.foot, *self.rows]:
            w.bind("<ButtonPress-1>", self.start_drag)
            w.bind("<B1-Motion>", self.drag)

        self.t0 = time.time()
        self.nic0 = psutil.net_io_counters()
        self.link = link_speed_mbps()
        self.names = {}
        self.last = {}
        self.last_t = time.time()
        self.snapshot = {}
        self.tick()

    # --- 窗口控制 ---
    def close(self):
        self.root.destroy()

    def minimize(self):
        self.body.pack_forget()

    def maximize(self):
        if not self.body.winfo_manager():
            self.body.pack(fill="x")

    def start_drag(self, e):
        self.dx, self.dy = e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y()

    def drag(self, e):
        self.root.geometry(f"+{e.x_root - self.dx}+{e.y_root - self.dy}")

    # --- 导出 ---
    def export_csv(self):
        with lock:
            s, v = dict(sent), dict(recv)
        agg = {}  # 应用名 -> [上传, 下载]
        for pid in set(s) | set(v):
            d = agg.setdefault(self.name_of(pid), [0, 0])
            d[0] += s.get(pid, 0)
            d[1] += v.get(pid, 0)
        rows = sorted(agg.items(), key=lambda kv: kv[1][0] + kv[1][1], reverse=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        self.root.attributes("-topmost", False)
        path = filedialog.asksaveasfilename(
            parent=self.root, defaultextension=".csv", initialfile=f"流量明细_{stamp}.csv",
            filetypes=[("CSV 文件", "*.csv")])
        self.root.attributes("-topmost", True)
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["应用", "上传(字节)", "下载(字节)", "总计(字节)", "上传", "下载", "总计"])
                for name, (u, d) in rows:
                    w.writerow([name, u, d, u + d, fmt_size(u), fmt_size(d), fmt_size(u + d)])
                tu, td = sum(x[0] for _, x in rows), sum(x[1] for _, x in rows)
                w.writerow(["合计", tu, td, tu + td, fmt_size(tu), fmt_size(td), fmt_size(tu + td)])
                w.writerow([])
                nic = psutil.net_io_counters()
                nu, nd = nic.bytes_sent - self.nic0.bytes_sent, nic.bytes_recv - self.nic0.bytes_recv
                w.writerow(["流量总消耗(所有应用合计)", tu, td, tu + td, fmt_size(tu), fmt_size(td), fmt_size(tu + td)])
                w.writerow(["流量总消耗(整机网卡)", nu, nd, nu + nd, fmt_size(nu), fmt_size(nd), fmt_size(nu + nd)])
                w.writerow(["统计开始", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.t0))])
                w.writerow(["导出时间", time.strftime("%Y-%m-%d %H:%M:%S")])
            messagebox.showinfo("导出成功", f"已保存到:\n{path}", parent=self.root)
        except Exception as e:
            messagebox.showerror("导出失败", str(e), parent=self.root)

    def name_of(self, pid):
        if pid not in self.names:
            try:
                self.names[pid] = psutil.Process(pid).name()
            except Exception:
                self.names[pid] = "System" if pid in (0, 4) else f"(已退出 PID {pid})"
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
