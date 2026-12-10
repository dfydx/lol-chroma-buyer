# -*- coding: utf-8 -*-
"""
LCU 炫彩批量购买脚本（蓝色精粹商店）

规则:
  1. 只买可用蓝色精粹(IP)支付、单价 <= --max-price(默认2000) 的炫彩
  2. 必须已拥有对应英雄和原皮肤，且炫彩未拥有
  3. 按英雄"场次"(用精通积分近似)从多到少排序；同一英雄的可买炫彩全部买完再换下一个
  4. 余额不足时自动停止

用法:
  python chroma_buyer.py              # 扫描 + 打印预览，交互式输入 yes 后开始购买
  python chroma_buyer.py --dry-run    # 只扫描预览，不购买
  python chroma_buyer.py --yes        # 跳过确认，直接购买
  python chroma_buyer.py --limit 50   # 最多买 50 个

注意:
  - 客户端需已登录并运行
  - 客户端以管理员权限运行时，本脚本也需要管理员权限（会自动请求 UAC 提权）
"""
import argparse
import colorsys
import csv
import ctypes
import os
import random
import re
import subprocess
import sys
import time

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

INVENTORY_QUERY = '["CHAMPION_SKIN"]'
WALLET_QUERY = '["IP","RP"]'


def is_admin() -> bool:
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def ensure_admin() -> None:
    if os.name != "nt" or is_admin():
        return
    try:
        print("需要管理员权限读取 LCU 凭据，正在请求提权...")
    except Exception:
        pass
    if getattr(sys, "frozen", False):
        params = " ".join('"%s"' % a if " " in a else a for a in sys.argv[1:])
    else:
        params = " ".join('"%s"' % a if " " in a else a for a in sys.argv)
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, None, 1)
    if rc <= 32:
        try:
            print("提权失败或被取消，请右键以管理员身份运行。")
        except Exception:
            pass
    sys.exit(0)


# ---------------------------------------------------------------- LCU 连接

def creds_from_cmdline():
    ps = (
        "$p = Get-CimInstance Win32_Process -Filter \"Name='LeagueClientUx.exe'\"; "
        "if ($p) { $p.CommandLine }"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=25,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout or ""
    except Exception:
        return None
    port = re.search(r"--app-port=(\d+)", out)
    token = re.search(r"--remoting-auth-token=([^\s\"]+)", out)
    if port and token:
        return int(port.group(1)), token.group(1)
    return None


def creds_from_lockfile():
    import winreg
    cands = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Tencent\LOL") as k:
            install, _ = winreg.QueryValueEx(k, "InstallPath")
            cands += [os.path.join(install, "LeagueClient", "lockfile"),
                      os.path.join(install, "lockfile")]
    except OSError:
        pass
    cands += [
        r"C:\Riot Games\League of Legends\lockfile",
        r"D:\Riot Games\League of Legends\lockfile",
    ]
    for p in cands:
        try:
            if os.path.getsize(p) > 0:
                with open(p, "r", encoding="utf-8", errors="ignore") as f:
                    parts = f.read().strip().split(":")
                if len(parts) >= 4:
                    return int(parts[2]), parts[3]
        except OSError:
            continue
    return None


class Lcu:
    def __init__(self, port: int, token: str):
        self.base = "https://127.0.0.1:%d" % port
        self.s = requests.Session()
        self.s.auth = ("riot", token)
        self.s.verify = False
        self.s.headers["Accept"] = "application/json"

    def get(self, path, params=None, timeout=60):
        r = self.s.get(self.base + path, params=params, timeout=timeout)
        r.raise_for_status()
        return r.json()

    def post(self, path, payload, timeout=60):
        return self.s.post(self.base + path, json=payload, timeout=timeout)


def connect() -> Lcu:
    creds = creds_from_cmdline() or creds_from_lockfile()
    if not creds:
        raise RuntimeError("未找到 LCU 连接信息：请确认客户端已登录并在运行，且以管理员身份运行。")
    lcu = Lcu(*creds)
    try:
        lcu.get("/lol-summoner/v1/current-summoner", timeout=15)
    except Exception as e:
        raise RuntimeError("连接 LCU 失败: %s" % e)
    return lcu


# ---------------------------------------------------------------- 数据

def get_balance(lcu: Lcu) -> int:
    w = lcu.get("/lol-inventory/v1/wallet", params={"currencyTypes": WALLET_QUERY})
    return int(w.get("lol_blue_essence") or w.get("IP") or 0)


def ip_price(item):
    for p in item.get("prices") or []:
        if p.get("currency") == "IP":
            return int(p.get("cost") or 0)
    return None


def item_name(item) -> str:
    loc = (item.get("localizations") or {}).get("zh_CN") or {}
    return loc.get("name") or "item %s" % item.get("itemId")


def load_chroma_colors(lcu: Lcu) -> dict:
    """chromaId -> 色值列表（来自游戏数据 skins.json）"""
    try:
        data = lcu.get("/lol-game-data/assets/v1/skins.json", timeout=90)
    except Exception:
        return {}
    out = {}
    for s in data.values():
        for ch in (s.get("chromas") or []):
            out[int(ch["id"])] = ch.get("colors") or []
    return out


def classify_color(hex_colors) -> str:
    """按客户端色卡分类: black / white / pink / other / unknown"""
    if not hex_colors:
        return "unknown"
    vals = []
    for hx in hex_colors:
        try:
            r = int(hx[1:3], 16) / 255.0
            g = int(hx[3:5], 16) / 255.0
            b = int(hx[5:7], 16) / 255.0
        except (ValueError, IndexError):
            continue
        h, s, v = colorsys.rgb_to_hsv(r, g, b)
        vals.append((h * 360.0, s, v))
    if not vals:
        return "unknown"
    avg_v = sum(v for _, _, v in vals) / len(vals)
    avg_s = sum(s for _, s, _ in vals) / len(vals)
    if avg_v <= 0.22:
        return "black"
    if avg_v >= 0.78 and avg_s <= 0.18:
        return "white"
    for h, s, v in vals:
        if ((h >= 285 or h <= 20) and s >= 0.30 and v >= 0.25):
            return "pink"
    return "other"


def build_queue(lcu: Lcu, max_price: int, colors_filter=None):
    catalog = lcu.get("/lol-store/v1/catalog")
    owned = {int(x["itemId"]) for x in lcu.get(
        "/lol-inventory/v1/inventory", params={"inventoryTypes": INVENTORY_QUERY}) if x.get("owned")}
    champ_ids = {int(c["id"]) for c in lcu.get("/lol-champions/v1/owned-champions-minimal")}
    try:
        mastery = {int(m["championId"]): int(m.get("championPoints") or 0)
                   for m in lcu.get("/lol-champion-mastery/v1/local-player/champion-mastery")}
    except Exception:
        mastery = {}
    try:
        champ_names = {int(c["id"]): (c.get("name") or c.get("alias") or "")
                       for c in lcu.get("/lol-game-data/assets/v1/champion-summary.json")}
    except Exception:
        champ_names = {}
    chroma_colors = load_chroma_colors(lcu) if colors_filter else {}

    cands = []
    stats = {"base": 0, "color": 0, "excluded": 0}
    for it in catalog:
        if it.get("inventoryType") != "CHAMPION_SKIN" or it.get("subInventoryType") != "RECOLOR":
            continue
        if not it.get("active", True):
            continue
        price = ip_price(it)
        if price is None:
            continue
        if price > max_price:
            stats["excluded"] += 1
            continue
        iid = int(it["itemId"])
        if iid in owned:
            continue
        reqs = it.get("itemRequirements") or []
        champ_id = None
        skin_id = None
        ok = True
        for r in reqs:
            t, v = r.get("inventoryType"), int(r.get("itemId"))
            if t == "CHAMPION":
                champ_id = v
                if v not in champ_ids:
                    ok = False
            elif t == "CHAMPION_SKIN":
                skin_id = v
                if v not in owned:
                    ok = False
        if not ok:
            continue
        stats["base"] += 1
        champ_id = champ_id or -1
        skin_id = skin_id or iid
        champ_name = champ_names.get(champ_id) or (it.get("tags") or ["英雄%s" % champ_id])[0]
        color = classify_color(chroma_colors.get(iid)) if colors_filter else ""
        cands.append({"id": iid, "name": item_name(it), "price": price,
                      "champ_id": champ_id, "skin_id": skin_id, "champion": champ_name,
                      "champion_points": mastery.get(champ_id, 0), "color": color})

    # 阶段1: 颜色命中的款，按英雄场次 + itemId 排序
    if colors_filter:
        phase1 = [c for c in cands if c["color"] in colors_filter]
        stats["color"] = len(phase1)
        phase1.sort(key=lambda c: (-c["champion_points"], c["champ_id"], c["id"]))
    else:
        phase1 = []
    # 阶段2: 其余候选，按"每个皮肤先买一个"轮换（皮肤顺序按英雄场次）
    rest = [c for c in cands if c not in phase1]
    by_skin = {}
    for c in sorted(rest, key=lambda x: x["id"]):
        by_skin.setdefault(c["skin_id"], []).append(c)
    skin_meta = {sid: (items[0]["champ_id"], items[0]["champion_points"])
                 for sid, items in by_skin.items()}
    skin_order = sorted(by_skin, key=lambda s: (-skin_meta[s][1], skin_meta[s][0], s))
    rr = []
    while any(by_skin[s] for s in skin_order):
        for s in skin_order:
            if by_skin[s]:
                rr.append(by_skin[s].pop(0))
    stats["rest"] = len(rr)
    return phase1 + rr, stats


# ---------------------------------------------------------------- 购买

def purchase(lcu: Lcu, item) -> tuple:
    payload = {"items": [{
        "itemKey": {"inventoryType": "CHAMPION_SKIN", "itemId": item["id"]},
        "purchaseCurrencyInfo": {"currencyType": "IP", "price": item["price"], "purchasable": True},
        "quantity": 1,
        "source": "cdp",
    }]}
    r = lcu.post("/lol-purchase-widget/v2/purchaseItems", payload)
    if r.status_code == 200 and (r.json() or {}).get("transactions"):
        return True, r.text
    return False, "HTTP %s %s" % (r.status_code, r.text[:300])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只扫描预览")
    ap.add_argument("--yes", action="store_true", help="跳过确认直接购买")
    ap.add_argument("--max-price", type=int, default=2000, help="单价上限(蓝精粹)，默认2000")
    ap.add_argument("--limit", type=int, default=0, help="最多购买数量，0=不限制")
    ap.add_argument("--min-interval", type=float, default=0.8)
    ap.add_argument("--max-interval", type=float, default=1.5)
    ap.add_argument("--colors", default="", help="颜色筛选: black,pink (留空=不筛选)")
    args = ap.parse_args()

    ensure_admin()
    try:
        lcu = connect()
    except RuntimeError as e:
        sys.exit(str(e))

    colors_filter = {c.strip() for c in args.colors.split(",") if c.strip()} or None
    balance = get_balance(lcu)
    queue, stats = build_queue(lcu, args.max_price, colors_filter)
    champ_count = len({q["champ_id"] for q in queue})
    total_cost = sum(q["price"] for q in queue)
    affordable = min(len(queue), balance // max(args.max_price, 1))

    print("=" * 60)
    print("蓝精粹余额: %s" % format(balance, ","))
    print("候选(未拥有原皮肤已拥有, 单价<=%d, 排除更高价): %d 个" % (args.max_price, stats["base"]))
    if stats.get("excluded"):
        print("目录中已按单价排除(>%d 精粹)的炫彩: %d 个" % (args.max_price, stats["excluded"]))
    if colors_filter:
        print("颜色筛选[%s]后: %d 个（优先购买）" % ("+".join(sorted(colors_filter)), stats["color"]))
        print("其余按每个皮肤先买一个轮换补充: %d 个" % stats.get("rest", 0))
    print("最终购买清单: %d 个 / %d 个英雄，共需 %s 精粹" % (len(queue), champ_count, format(total_cost, ",")))
    print("余额实际可买: %d 个" % affordable)
    print("=" * 60)
    for q in queue[:40]:
        print("  [%s] %s — %s (%d)" % (q["champion"], q["champion_points"], q["name"], q["price"]))
    if len(queue) > 40:
        print("  ... 其余 %d 个略" % (len(queue) - 40))

    if not queue:
        print("没有可购买的炫彩。")
        return
    if args.dry_run:
        print("\n[dry-run] 仅预览，未购买。")
        return

    if not args.yes:
        if not sys.stdin or not sys.stdin.isatty():
            print("\n非交互环境，仅输出预览。确认后加 --yes 执行购买。")
            return
        if input("\n输入 yes 开始购买: ").strip().lower() != "yes":
            print("已取消。")
            return

    log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            time.strftime("chroma_buy_%Y%m%d_%H%M%S.csv"))
    n_ok = n_fail = 0
    with open(log_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["time", "champion", "name", "itemId", "price", "status", "balance_after", "detail"])
        for idx, q in enumerate(queue, 1):
            if q["price"] > balance:
                print("\n余额不足(%s < %s)，停止。" % (format(balance, ","), q["price"]))
                break
            if args.limit and n_ok >= args.limit:
                print("\n达到购买上限 %d，停止。" % args.limit)
                break

            ok, detail = purchase(lcu, q)
            if ok:
                balance -= q["price"]
                n_ok += 1
                print("[%d] 成功 %s — %s  余额≈%s" % (idx, q["champion"], q["name"], format(balance, ",")))
            else:
                n_fail += 1
                print("[%d] 失败 %s — %s : %s" % (idx, q["champion"], q["name"], detail))
            w.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), q["champion"], q["name"],
                        q["id"], q["price"], "OK" if ok else "FAIL", balance, detail])

            if idx % 10 == 0:
                try:
                    balance = get_balance(lcu)
                except Exception:
                    pass
            time.sleep(random.uniform(args.min_interval, args.max_interval))

    print("\n完成: 成功 %d，失败 %d，余额≈%s" % (n_ok, n_fail, format(balance, ",")))
    print("日志: %s" % log_path)


if __name__ == "__main__":
    main()
