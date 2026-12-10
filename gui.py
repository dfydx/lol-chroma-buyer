# -*- coding: utf-8 -*-
"""图形界面入口：python gui.py"""
import queue
import random
import threading
import time
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

import chroma_buyer as cb


class App:
    def __init__(self, root):
        self.root = root
        root.title("LOL 炫彩批量购买（LCU）")
        root.geometry("920x640")
        self.msgs = queue.Queue()
        self.lcu = None
        self.items = []
        self.stop_flag = threading.Event()
        self.busy = False
        self._build()
        root.after(120, self._drain)

    # ---------------------------------------------------------------- UI
    def _build(self):
        top = ttk.Frame(self.root, padding=8)
        top.pack(fill=tk.X)
        self.lbl_balance = ttk.Label(top, text="余额: -")
        self.lbl_balance.pack(side=tk.LEFT, padx=(0, 16))
        self.lbl_cand = ttk.Label(top, text="候选: -")
        self.lbl_cand.pack(side=tk.LEFT, padx=(0, 16))
        self.lbl_afford = ttk.Label(top, text="可买: -")
        self.lbl_afford.pack(side=tk.LEFT)

        opt = ttk.Frame(self.root, padding=(8, 0))
        opt.pack(fill=tk.X)
        self.var_black = tk.BooleanVar(value=True)
        self.var_white = tk.BooleanVar(value=True)
        self.var_pink = tk.BooleanVar(value=True)
        ttk.Checkbutton(opt, text="黑色系", variable=self.var_black).pack(side=tk.LEFT)
        ttk.Checkbutton(opt, text="白色系", variable=self.var_white).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Checkbutton(opt, text="粉色系", variable=self.var_pink).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Label(opt, text="单价上限").pack(side=tk.LEFT, padx=(20, 4))
        self.var_price = tk.StringVar(value="2000")
        ttk.Entry(opt, textvariable=self.var_price, width=8).pack(side=tk.LEFT)
        ttk.Label(opt, text="最多购买（0=不限）").pack(side=tk.LEFT, padx=(20, 4))
        self.var_limit = tk.StringVar(value="0")
        ttk.Entry(opt, textvariable=self.var_limit, width=8).pack(side=tk.LEFT)

        btns = ttk.Frame(self.root, padding=8)
        btns.pack(fill=tk.X)
        self.btn_scan = ttk.Button(btns, text="扫描（只读预览）", command=self.scan)
        self.btn_scan.pack(side=tk.LEFT)
        self.btn_buy = ttk.Button(btns, text="开始购买", command=self.buy, state=tk.DISABLED)
        self.btn_buy.pack(side=tk.LEFT, padx=8)
        self.btn_stop = ttk.Button(btns, text="停止", command=self.stop, state=tk.DISABLED)
        self.btn_stop.pack(side=tk.LEFT)

        self.txt = scrolledtext.ScrolledText(self.root, height=28)
        self.txt.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))
        self.txt.configure(state=tk.DISABLED)

    def _log(self, s):
        self.msgs.put(("log", s))

    def _status(self, key, val):
        self.msgs.put(("status", key, val))

    def _drain(self):
        try:
            while True:
                m = self.msgs.get_nowait()
                if m[0] == "log":
                    self.txt.configure(state=tk.NORMAL)
                    self.txt.insert(tk.END, m[1] + "\n")
                    self.txt.see(tk.END)
                    self.txt.configure(state=tk.DISABLED)
                elif m[0] == "status":
                    key, val = m[1], m[2]
                    if key == "balance":
                        self.lbl_balance.config(text="余额: %s" % format(val, ","))
                    elif key == "cand":
                        self.lbl_cand.config(text="候选: %d" % val)
                    elif key == "afford":
                        self.lbl_afford.config(text="可买: %d" % val)
                elif m[0] == "busy":
                    self._set_busy(m[1])
        except queue.Empty:
            pass
        self.root.after(120, self._drain)

    def _set_busy(self, b):
        self.busy = b
        self.btn_scan.config(state=tk.DISABLED if b else tk.NORMAL)
        self.btn_stop.config(state=tk.NORMAL if b else tk.DISABLED)
        if b:
            self.btn_buy.config(state=tk.DISABLED)
        elif self.items:
            self.btn_buy.config(state=tk.NORMAL)

    def _clear(self):
        self.txt.configure(state=tk.NORMAL)
        self.txt.delete("1.0", tk.END)
        self.txt.configure(state=tk.DISABLED)

    # ---------------------------------------------------------------- 动作
    def _colors(self):
        c = set()
        if self.var_black.get():
            c.add("black")
        if self.var_white.get():
            c.add("white")
        if self.var_pink.get():
            c.add("pink")
        return c or None

    def scan(self):
        if self.busy:
            return
        self._clear()
        self.msgs.put(("busy", True))
        threading.Thread(target=self._scan, daemon=True).start()

    def _scan(self):
        try:
            self._log("正在连接客户端...")
            lcu = cb.connect()
            self.lcu = lcu
            bal = cb.get_balance(lcu)
            self._status("balance", bal)
            max_price = int(self.var_price.get() or 2000)
            q, stats = cb.build_queue(lcu, max_price, self._colors())
            self.items = q
            if self._colors():
                self._log("候选: %d 个；颜色筛选后: %d 个（优先）；按皮肤轮换补充: %d 个"
                          % (stats["base"], stats.get("color", 0), stats.get("rest", 0)))
            else:
                self._log("候选: %d 个（未按颜色筛选）" % stats["base"])
            if stats.get("excluded"):
                self._log("目录中已按单价排除（>%d 精粹）的炫彩: %d 个"
                          % (max_price, stats["excluded"]))
            affordable = min(len(q), bal // max(1, max_price))
            self._status("cand", len(q))
            self._status("afford", affordable)
            for i, it in enumerate(q[:200], 1):
                self._log("%3d. [%s] %s (%d 精粹)"
                          % (i, it["champion"], it["name"], it["price"]))
            if len(q) > 200:
                self._log("... 其余 %d 个略" % (len(q) - 200))
            if not q:
                self._log("没有可购买的炫彩。")
        except Exception as e:
            self._log("扫描失败: %s" % e)
        finally:
            self.msgs.put(("busy", False))

    def buy(self):
        if self.busy or not self.items:
            return
        if not messagebox.askyesno("确认购买", "将按清单顺序真实购买，可能花费大量蓝色精粹。继续？"):
            return
        self.stop_flag.clear()
        self.msgs.put(("busy", True))
        threading.Thread(target=self._buy, daemon=True).start()

    def _buy(self):
        try:
            lcu = self.lcu or cb.connect()
            bal = cb.get_balance(lcu)
            limit = int(self.var_limit.get() or 0)
            n_ok = n_fail = 0
            for idx, it in enumerate(self.items, 1):
                if self.stop_flag.is_set():
                    self._log("已手动停止。")
                    break
                if it["price"] > bal:
                    self._log("余额不足（%s < %d），停止。" % (format(bal, ","), it["price"]))
                    break
                if limit and n_ok >= limit:
                    self._log("达到购买上限 %d，停止。" % limit)
                    break

                ok, detail = cb.purchase(lcu, it)
                if ok:
                    n_ok += 1
                    bal -= it["price"]
                    self._log("[%d] 成功 [%s] %s  余额≈%s"
                              % (idx, it["champion"], it["name"], format(bal, ",")))
                else:
                    n_fail += 1
                    self._log("[%d] 失败 [%s] %s : %s"
                              % (idx, it["champion"], it["name"], detail))
                self._status("balance", bal)

                if idx % 10 == 0:
                    try:
                        bal = cb.get_balance(lcu)
                    except Exception:
                        pass
                time.sleep(random.uniform(0.8, 1.5))

            self._log("完成: 成功 %d，失败 %d，余额≈%s" % (n_ok, n_fail, format(bal, ",")))
            self.items = []
            self._status("afford", 0)
        except Exception as e:
            self._log("购买出错: %s" % e)
        finally:
            self.msgs.put(("busy", False))

    def stop(self):
        self.stop_flag.set()
        self._log("已请求停止，当前这一单完成后停止。")


def main():
    cb.ensure_admin()
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
