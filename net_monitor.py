"""Windows 流量监控 - 实时网速悬浮窗 (Python + tkinter + psutil)
运行: pip install psutil && python net_monitor.py
操作: 左键拖动窗口, 右键菜单(置顶/退出)
"""
import tkinter as tk
import psutil
import time


def fmt_speed(b):
    for u in ("B/s", "KB/s", "MB/s", "GB/s"):
        if b < 1024:
            return f"{b:6.1f} {u}"
        b /= 1024
    return f"{b:6.1f} TB/s"


def fmt_size(b):
    for u in ("B", "KB", "MB", "GB"):
        if b < 1024:
            return f"{b:.1f} {u}"
        b /= 1024
    return f"{b:.1f} TB"


class App:
    def __init__(self):
        self.root = tk.Tk()
        r = self.root
        r.title("网速监控")
        r.overrideredirect(True)
        r.attributes("-topmost", True)
        r.attributes("-alpha", 0.85)
        r.configure(bg="#1e1e1e")
        r.geometry("+100+100")

        kw = dict(bg="#1e1e1e", font=("Consolas", 11), anchor="w")
        self.up = tk.Label(r, fg="#ff7b72", **kw)
        self.down = tk.Label(r, fg="#7ee787", **kw)
        self.total = tk.Label(r, fg="#aaaaaa", **{**kw, "font": ("Consolas", 9)})
        for w in (self.up, self.down, self.total):
            w.pack(fill="x", padx=8, pady=1)
            w.bind("<ButtonPress-1>", self.start_drag)
            w.bind("<B1-Motion>", self.drag)
        r.bind("<ButtonPress-1>", self.start_drag)
        r.bind("<B1-Motion>", self.drag)

        self.menu = tk.Menu(r, tearoff=0)
        self.top = tk.BooleanVar(value=True)
        self.menu.add_checkbutton(label="窗口置顶", variable=self.top,
                                  command=lambda: r.attributes("-topmost", self.top.get()))
        self.menu.add_command(label="退出", command=r.destroy)
        r.bind("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))
        for w in (self.up, self.down, self.total):
            w.bind("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))

        c = psutil.net_io_counters()
        self.last = (c.bytes_sent, c.bytes_recv, time.time())
        self.start = (c.bytes_sent, c.bytes_recv)
        self.tick()

    def start_drag(self, e):
        self.dx, self.dy = e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y()

    def drag(self, e):
        self.root.geometry(f"+{e.x_root - self.dx}+{e.y_root - self.dy}")

    def tick(self):
        c = psutil.net_io_counters()
        now = time.time()
        ls, lr, lt = self.last
        dt = max(now - lt, 1e-6)
        self.up.config(text="↑ " + fmt_speed((c.bytes_sent - ls) / dt))
        self.down.config(text="↓ " + fmt_speed((c.bytes_recv - lr) / dt))
        self.total.config(text=f"本次 ↑{fmt_size(c.bytes_sent - self.start[0])} "
                               f"↓{fmt_size(c.bytes_recv - self.start[1])}")
        self.last = (c.bytes_sent, c.bytes_recv, now)
        self.root.after(1000, self.tick)


if __name__ == "__main__":
    App().root.mainloop()
