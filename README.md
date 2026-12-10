# LOL 炫彩批量购买（LCU）

基于英雄联盟客户端 LCU 本地接口，自动用**蓝色精粹（IP）**批量购买炫彩皮肤。

> 只在**蓝色精粹商店**开放、炫彩以蓝色精粹标价时可用；价格以客户端商品目录为准。
> 仅供个人学习与自用，使用风险自负，详见文末免责声明。

## 功能

- 自动读取当前蓝色精粹余额、商店炫彩目录、已拥有皮肤/炫彩、英雄场次（精通积分）
- 只买**未拥有**、且**已拥有对应英雄和原皮肤**的炫彩（读取商品 `itemRequirements` 判断）
- 只买蓝色精粹标价的款，默认单价上限 2000，自动排除 10000 精粹款
- 购买顺序：按英雄场次（精通积分）从多到少；先买颜色命中的款，其余按“**每个皮肤**先买一个”轮换（同一皮肤买第二件前，会先把所有皮肤都买过一件）
- 支持颜色筛选：黑色系 / 白色系 / 粉色系（依据客户端色卡数据）
- 余额不足自动停止；单个购买失败自动跳过并继续
- 输出 CSV 购买日志
- 两种使用方式：图形界面 `gui.py`、命令行 `chroma_buyer.py`

## 购买逻辑

整体分四步：**拉数据 → 筛候选 → 排顺序 → 逐单购买**。

### 1. 拉取数据（只读）

| 数据 | 接口 |
| --- | --- |
| 蓝精粹余额 | `GET /lol-inventory/v1/wallet`（字段 `lol_blue_essence`） |
| 商品目录 | `GET /lol-store/v1/catalog` |
| 已拥有皮肤/炫彩 | `GET /lol-inventory/v1/inventory?inventoryTypes=["CHAMPION_SKIN"]` |
| 已拥有英雄 | `GET /lol-champions/v1/owned-champions-minimal` |
| 英雄熟练度 | `GET /lol-champion-mastery/v1/local-player/champion-mastery`（精通积分近似场次） |
| 炫彩色值 | `GET /lol-game-data/assets/v1/skins.json`（仅颜色筛选时） |

### 2. 筛选候选（全部满足才进入队列）

- 商品为炫彩：`inventoryType=CHAMPION_SKIN` 且 `subInventoryType=RECOLOR`
- `active=true`
- 有蓝色精粹价格：`prices[].currency=IP`
- 单价 ≤ 上限（默认 2000），**10000 精粹的神话炫彩在此被排除**
- 未拥有该炫彩（itemId 不在已拥有列表）
- `itemRequirements` 校验：对应英雄已拥有、原皮肤已拥有，否则不买
- 勾选颜色时，色卡分类需命中：黑（亮度≤0.22）/ 白（亮度≥0.78 且饱和度≤0.18）/ 粉（色相 285°–20°，饱和度≥0.3）

### 3. 排购买顺序

- **阶段一（颜色优先）**：颜色命中的款，按“英雄熟练度从高到低 → 同英雄按 itemId”排序，先全部买完
- **阶段二（按皮肤轮换）**：剩余款按**原皮肤 ID** 分组，组内按 itemId 升序；每轮每个皮肤只取 1 个，所有皮肤都轮过一件后才进入下一轮
  - 皮肤组顺序：所属英雄熟练度从高到低，其次英雄 ID、皮肤 ID
  - 保证每个皮肤先各得 1 个，不会出现某皮肤 5 个、另一个只 1 个

### 4. 逐单购买

- 请求：`POST /lol-purchase-widget/v2/purchaseItems`，body 含 `itemKey`（类型+itemId）、`currencyType=IP`、`price`、`quantity=1`、`source=cdp`
- 成功判定：HTTP 200 且返回包含 `transactions`；失败则记录并跳过
- 节奏：每单之间随机间隔 0.8–1.5 秒；每 10 单重新拉真实余额校准

### 停止条件

- 余额小于下一件价格（自动停止）
- 达到 `--limit` 购买上限
- 清单买完，或手动点击“停止”（当前这一单完成后停止）

### 安全与去重

- 预览阶段只读，不产生任何消耗；确认后才真实下单
- 每次运行都会重新拉取已拥有列表，已买过的不会重复购买
- 购买记录写入 `chroma_buy_*.csv` 日志

## 环境要求

- Windows 10 / 11
- 已登录并运行的英雄联盟客户端（国服客户端实测）
- Python 3.9+
- 依赖：`requests`（`tkinter` 为 Python 自带）

## 安装

### 方式 A：直接下载 exe（无需 Python）

在 [Releases](https://github.com/dfydx/lol-chroma-buyer/releases) 下载 `LoLChromaBuyer.exe`，双击运行（会请求管理员权限）。

### 方式 B：源码运行

```bash
pip install -r requirements.txt
```

## 使用方式一：图形界面（推荐给其他人用）

```bash
python gui.py
```

1. 保持游戏客户端已登录、停在客户端界面
2. 点击 **扫描（只读预览）**，查看余额、候选数量与清单
3. 勾选颜色筛选（黑色系 / 粉色系），可设置单价上限与最多购买数量
4. 点击 **开始购买**，确认后开始逐单购买；随时可点 **停止**

> 客户端以管理员权限运行时，脚本也需要管理员权限，界面启动时会自动请求 UAC 提权。

## 使用方式二：命令行

```bash
# 只扫描预览，不购买
python chroma_buyer.py --dry-run

# 只买黑色+白色+粉色系
python chroma_buyer.py --dry-run --colors black,white,pink

# 真实购买（交互输入 yes 确认）
python chroma_buyer.py --colors black,white,pink

# 跳过确认、最多买 50 个
python chroma_buyer.py --colors black,white,pink --yes --limit 50
```

### 参数说明

| 参数 | 说明 | 默认 |
| --- | --- | --- |
| `--dry-run` | 只扫描预览，不购买 | 关闭 |
| `--yes` | 跳过确认直接购买 | 关闭 |
| `--colors` | 颜色筛选，可选 `black,white,pink` 的组合，留空为不筛选 | 空 |
| `--max-price` | 单价上限（蓝色精粹） | 2000 |
| `--limit` | 最多购买数量，0 表示不限 | 0 |
| `--min-interval` / `--max-interval` | 每单之间的随机间隔（秒） | 0.8 / 1.5 |

## 工作原理（LCU 接口）

脚本以管理员权限读取 `LeagueClientUx.exe` 命令行中的 `--app-port` 与 `--remoting-auth-token`，
使用 `https://127.0.0.1:<port>` + Basic Auth `riot:<token>` 调用本地接口：

| 用途 | 接口 |
| --- | --- |
| 蓝色精粹/点券余额 | `GET /lol-inventory/v1/wallet?currencyTypes=["IP","RP"]` |
| 商店商品目录 | `GET /lol-store/v1/catalog` |
| 已拥有皮肤/炫彩 | `GET /lol-inventory/v1/inventory?inventoryTypes=["CHAMPION_SKIN"]` |
| 已拥有英雄 | `GET /lol-champions/v1/owned-champions-minimal` |
| 英雄场次（精通积分） | `GET /lol-champion-mastery/v1/local-player/champion-mastery` |
| 炫彩色值（颜色筛选） | `GET /lol-game-data/assets/v1/skins.json` |
| 购买 | `POST /lol-purchase-widget/v2/purchaseItems` |

炫彩在商品目录中为 `inventoryType=CHAMPION_SKIN`、`subInventoryType=RECOLOR`，
蓝色精粹价格字段为 `prices[].currency = "IP"`。

购买请求体示例：

```json
{
  "items": [{
    "itemKey": {"inventoryType": "CHAMPION_SKIN", "itemId": 10035},
    "purchaseCurrencyInfo": {"currencyType": "IP", "price": 2000, "purchasable": true},
    "quantity": 1,
    "source": "cdp"
  }]
}
```

返回 `200` 且包含 `transactions` 即购买成功。

## 常见问题

**提示找不到 LCU 连接信息？**
客户端没有登录/没有启动，或脚本没有管理员权限。右键“以管理员身份运行”，或在启动时允许 UAC 提权。

**扫描结果为空？**
- 蓝色精粹商店未开放，炫彩当前不是蓝色精粹标价
- 你已拥有全部符合条件的炫彩
- 原皮肤/英雄未拥有（脚本不会买没有原皮肤的炫彩）

**为什么“彩色”筛选不了？**
客户端游戏数据里每个炫彩只有 1 个色值（`colors` 数组），不存在“多色/彩色”数据，因此只能按色卡识别黑色系、白色系与粉色系。

**10000 精粹的炫彩会被买吗？**
不会。默认 `--max-price 2000`，目录中单价高于上限的炫彩（如 10000 精粹的神话炫彩「魔女 乐芙兰 嫉妒」）会被直接排除，预览里会显示“已按单价排除 N 个”。

**为什么没有买 10000 精粹的炫彩？**
默认 `--max-price 2000`，需要时可自行调整。

**会不会重复购买？**
不会。每次运行都会重新拉取已拥有列表并跳过已拥有项。

## 免责声明

本工具通过客户端本地接口实现自动化，可能违反游戏服务条款，存在账号风险，请自行评估并承担后果。
请勿用于商业用途或批量账号操作。因使用本工具造成的任何损失，作者不承担责任。
