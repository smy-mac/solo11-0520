# 地下连续墙成槽、钢筋笼浸入与导管成墙实绩簿

这是离线合成交班练习。几何、材料、载荷与灌注阈值均为虚构训练定义，适用范围是训练计量和交接裁定。

## 本地运行

将项目目录放在本机，进入仓库根目录。需要 Python 3.11 或更新版本和随附的 SQLite 标准库。直接执行以下命令即可。

```sh
python3 -B -m wallbook --help
work=$(mktemp -d)
python3 -B -m wallbook --db "$work/shift.sqlite" init
python3 -B -m wallbook --db "$work/shift.sqlite" seed --name trench
python3 -B -m wallbook --db "$work/shift.sqlite" show --case trench --target A
python3 -B -m wallbook --db "$work/shift.sqlite" audit --case trench --through 1 1
python3 -B -m unittest
```

`init` 实际回执为 `{"schema_version":1,"status":"ACCEPTED"}`。可重复执行。`seed --name` 支持 `trench`、`cage`、`concrete`，分别以同名训练案从不同期初事实开账。`seed --file` 接受 `{"name":"期初凭证名","events":[["trench.open",{…}]]}`，其中每份输入使用下述公共信封与动作字段。批内事实以正式入口依次校验，任一笔未通过则整张期初凭证回滚。具名凭证重发返回原结果。

下列演示省略 `--db` 时各自创建并清理临时库。每条联动演示返回两个独立案的原始回执及实体状态。

```sh
for name in trench cage concrete narrow-to-wall collapse-to-strip interrupted-neighbor; do
    python3 -B -m wallbook demo --case "$name"
done
```

`show --case CASE [--target ID] [--at MINUTE] [--through MINUTE SEQUENCE]` 查询状态。`--at` 评估指定分钟的阻断情况。`audit --case CASE [--through MINUTE SEQUENCE]` 从已提交原始输入重算决策与状态，返回回执、证据和状态，截止顺序包含指定事件。

## 写入契约

使用 `python3 -B -m wallbook --db "$work/shift.sqlite" 域 动作 --file "$work/input.json"`。每个文件是 UTF-8 JSON 对象。公共必填字段如下，动作在命令行指定。可选 `case` 缺省为 `training`。

```json
{"request_id":"shift-A-1","physical_id":"actual-A-1","target":"A","minute":1,"sequence":1}
```

将下表的最小业务对象与公共信封合并。示例中的实体、签认和批号须引用本案真实已入账的数据。`target` 列表示对象名称所指。`plan` 直接作为一级命令使用。

| 命令 | `target` | 最小业务对象或无额外字段 |
|---|---|---|
| `trench rule` | 新规则版本 | `{"source":"training-v1","label":"交班版"}`。派生同一训练限值的具名冻结版本。 |
| `trench open` | 槽道 | `{"depth":6000,"layer_size":500,"length":1400}`。可选 `rule`、`wall`、`datum`、`datum_depth`。 |
| `trench excavate` | 槽道 | `{"layer":1,"start":0,"end":500,"left":-325,"right":325}`。可选 `length` 须与开立相同。 |
| `trench widen` | 槽道 | `{"start":0,"end":500,"left":-390,"right":390}` |
| `trench collapse` | 槽道 | `{"start":0,"end":500,"left":-390,"right":390,"inner_left":-290,"inner_right":290}` |
| `trench clear` | 槽道 | `{"start":0,"end":500,"collapse":"fall-1"}` |
| `trench remeasure` | 待核槽道 | `{"start":0,"end":500,"left":-390,"right":390,"evidence":"fall-1"}`。可同时提供 `inner_left`、`inner_right` 作为复测有效边界。 |
| `trench liquid` | 槽道 | `{"direction":"add","amount":460}`。实排用 `drain`。 |
| `trench initial-liquid` | 槽道 | `{"amount":5460}` |
| `trench finish` | 槽道 | `{}` |
| `cage section` | 笼节 | `{"length":3200,"mass":"798.8","bottom":"lap","top":"lap","profile":[[0,3200,540,"1/50"]]}` |
| `cage join` | 笼组合 | `{"lower":"lower-section","upper":"upper-section","overlap":400}`。可选 `rule`。 |
| `cage lower` | 笼组合 | `{"trench":"A","order":"A-lower","goal":6000,"end":3000,"limit":1600}`。可选 `original`、`plan`；凭几何依据复用时在业务对象中带 `"geometry_reuse":"depth"`（或 `"span"`，须与所引预演一致）。 |
| `concrete set-pipe` | 槽道 | `{"top":0,"pieces":[{"id":"base","length":5100},{"id":"top","length":700}]}`。自下向上。 |
| `concrete receive` | 批号 | `{"amount":6000}` |
| `concrete pour` | 槽道 | 首灌 `{"order":"A-pour","batch":"mix","amount":"934.5","finish":"finish-1","cage":"lower-1","pipe":"set-1"}`。续灌必填 `order`、`batch`、`amount`，可选 `direct`、`plan`、`original`。开工单时可选 `rule`。 |
| `concrete remove` | 槽道 | `{"order":"A-pour","piece":"top"}`。可选 `plan`。 |
| `concrete interruption` | 槽道 | `{}` |
| `concrete treat` | 槽道 | `{"interruption":"stop-1","order":"A-pour","start":4850,"end":4950,"conflict_free":true,"review_passed":true}` |
| `concrete close` | 槽道 | `{}` |
| `concrete define-joint` | 接头名 | `{"left":"A","right":"N","start":0,"end":600,"datum":"training-zero"}` |
| `concrete joint` | 接头名 | `{}` |
| `concrete wall-close` | 墙段名 | `{}` |
| `plan` | 拟执行目标 | `{"action":"cage.lower","input":{"trench":"A","order":"A-lower","goal":6000,"end":3000,"limit":1600,"geometry_reuse":"depth"}}`。`geometry_reuse` 为显式几何依据复用选项，取 `depth`（分深度担保，日常默认口径）或 `span`（全程余量担保）；不带该字段的预演照旧规则办理。同样支持 `concrete.pour` 与 `concrete.remove`。 |

下列是独立演示中的实际结果字段摘录。其他字段保留身份、目标及依赖版本，`audit` 还提供相应原始对象。

| 入口 | 实际输出字段摘录 |
|---|---|
| `seed --name trench` | `{"status":"ACCEPTED","name":"trench","events":["trench:1"]}` |
| `trench rule` | `{"label":"交班版","source":"training-v1","status":"ACCEPTED"}` |
| `trench open` | `{"capacity":0,"depth":0,"design":6000,"status":"ACCEPTED"}` |
| `trench excavate` | `{"capacity":455,"excavated":455,"status":"ACCEPTED"}` |
| `trench widen` | `{"capacity":5460,"status":"ACCEPTED","widened":455}` |
| `trench collapse` | `{"collapsed":91,"debris":126,"status":"ACCEPTED"}` |
| `trench clear` | `{"collapsed":91,"debris":63,"status":"ACCEPTED"}` |
| `trench remeasure` | `{"capacity":5423,"pending":false,"status":"ACCEPTED"}` |
| `trench liquid` | `{"liquid":455,"overflow":5,"status":"ACCEPTED","surface":0}` |
| `trench initial-liquid` | `{"initial_liquid":5460,"liquid":5460,"status":"ACCEPTED"}` |
| `trench finish` | `{"depth":6000,"finished":"trench:23","status":"ACCEPTED"}` |
| `cage section` | `{"length":3200,"mass":"3994/5","status":"ACCEPTED"}` |
| `cage join` | `{"length":6000,"position":0,"status":"ACCEPTED"}` |
| `cage lower` | `{"end_load":"7668/5","position":3000,"spill":64,"status":"ACCEPTED"}` |
| `concrete set-pipe` | `{"shoe":5800,"status":"ACCEPTED"}` |
| `concrete receive` | `{"remainder":6000,"status":"ACCEPTED"}` |
| `concrete pour` | `{"embedment":850,"height":1050,"interface":4950,"status":"ACCEPTED"}` |
| `concrete remove` | `{"embedment":1200,"shoe":5100,"status":"ACCEPTED"}` |
| `concrete interruption` | `{"band":[4850,4950],"reason":"POUR_INTERRUPTED","status":"FACT_EXCEPTION"}` |
| `concrete treat` | `{"band":[4850,4950],"status":"ACCEPTED","window":[66,85]}` |
| `concrete close` | `{"coverage":[[0,6000]],"status":"ACCEPTED"}` |
| `concrete define-joint` | `{"end":600,"left":"A","right":"N","start":0,"status":"ACCEPTED"}` |
| `concrete joint` | `{"gaps":[],"intersection":[[0,6000]],"status":"ACCEPTED"}` |
| `concrete wall-close` | `{"status":"ACCEPTED","trenches":{"A":"narrow-to-wall-normal:112","B":"narrow-to-wall-normal:38","C":"narrow-to-wall-normal:75"}}` |
| `plan` | `{"action":"plan","status":"ACCEPTED","target":"B"}` |
| `show --case trench --target A` | 首层实挖后 `trench.A.capacity` 为 `455`。 |
| `audit --case trench --through 2 2` | 首层实挖后 `status` 为 `ACCEPTED`，`state.trench.A.capacity` 为 `455`。 |
| `demo --case narrow-to-wall` | `status` 为 `ACCEPTED`，`runs` 中的案名依次为 `narrow-to-wall-normal`、`narrow-to-wall-recovery`。 |

## 几何核定复用（`cage.lower` 预演的显式选项）

槽道版本变化会让引用旧 `plan` 的实降收到 `PLAN_EXPIRED`，即使净距几何没有变。为此给 `cage.lower` 预演增加显式选项 `input.geometry_reuse`：

- `"depth"`：**分深度担保**（选定的日常口径）。初次预演仍做完整的槽壁分段 × 笼分段两两扫掠，通过后把几何依据（证书）随 `plan` 账体持久化：口径、限值、起止笼位、组合笼行几何指纹、当时有效壁线快照、逐对净距证据与全程两侧最小余量。
- `"span"`：**全程余量担保**（更保守的粗口径）。证书只持全程两侧最小净距相对限值的余量预算。
- 不带该字段的预演，以及旧账中已经存下、没有 `geometry` 证书的预演，照旧执行全部依赖版本校验与完整扫掠，行为不变。

实降用既有 `plan` 字段引用预演，并原样回传同一 `geometry_reuse`；`PLAN_TARGET` 仍要求其余预演输入逐字一致，几何依据不替换任何输入。复用前核验适用范围：同一案、同一槽道、同一组合笼几何（合并笼行指纹）、同一工单及其目标三元组、同一规则限值、同一起止笼位（`start` 取当前笼位）。范围不符返回 `GEOMETRY_BASIS_SCOPE`；预演后笼位若已被另一笔已提交实降移动，不能跨笼位变化借用。

通过范围核验后，几何办理跳过整段两两扫掠，改为把当前**有效壁线**（profile 每行第 5、6 列，不是外壁）与证书快照做深度函数 diff：

- 补排液（不改 profile）、扫掠范围外的无关深度改形、扫掠范围内有效壁线只向外移、或仅把同一几何切成等价分段，都不使依据失效。
- `depth` 口径对每个变化格按该深度在整个行程中实际扫过的笼外包络宽度逐段重核两侧净距；`55 mm` 恰好合格，槽口/槽底端点接触沿用原 `sweep` 判定。
- `span` 口径把扫掠覆盖内的向内移动对照全程余量预算：标准账两侧最小净距都是 55，对 55 限值的余量为 0，故任何向内收窄都拒用旧依据并要求重新预演。

验收账（`tests/test_geometry_basis.py`）中的对照：标准 6000 槽 + 540 笼、预演 500→1000 时，预演前把 `[900,1000)` 左壁外扩到 −375；具名坍落把该小段有效左壁改为 −330（右壁 +325）后，`depth` 口径对上该深度实际包络 540 mm，左净距 60 mm，同一笔实降凭原预演办成；`span` 口径因 45 mm 内移超出 0 余量而返回 `GEOMETRY_BASIS_STALE`（`rehearse_required:true`），须重新预演。同一初态改成 −320 时左净距 50 mm，两种口径都拒绝旧预演（`depth` 路径报 `CLEARANCE gap=50 interval=[900,1000]`），不带 `plan` 的普通实降同样报这 50 mm 左侧净距不足。只核液面/签底或误用外壁 −375（会算成 105 mm）都会放过该障碍。

回执信号让班组区分依据可否接着用：

- 带选项的预演回执 `forecast.geometry` 为 `{"status":"FULL","caliber":...,"pair_checks":N,"pair_iterations":M}`，证书在回执与 `plan` 实体的 `geometry` 字段。
- 凭依据成功的实降回执带 `geometry: {"status":"REUSED","caliber":...,"basis":<预演 physical_id>,"pair_checks":0,"local_checks":k,"rechecked":[...],"changed_cells":[...]}`。
- 依据被拒的实降为 `REJECTED`，细节带 `geometry_reuse:"REFUSED"` 与 `rehearse_required:true`（`GEOMETRY_BASIS_STALE` 或 `CLEARANCE`）；几何通过但后续按当前账裁定失败（如排浆后起点钢材全露、吊钩净载 1597.6 > 1590 的 `HOOK_LOAD`）的拒绝回执，其 `geometry.status` 仍是 `REUSED`。
- 吊钩净载（当前起点液面）、槽底签认、待核状态、工单段、湿钢积分、净容量与终点钢材浸入结算溢流，始终由实降按当时账簿重算；被拒实降不写入事件、工单段、笼位或溢流。

工作量计数只统计净距核定的分段配对（`immersion.PairMeter`）：初次预演完整核定；几何未变的重复报送 `pair_checks=0`；局部几何变化只定点核对变化格，`pair_checks` 仍为 0，不再扫描全部壁段×笼段配对。湿钢、净容量与溢流计算不受计数影响、照常执行。证书全部落在 SQLite 账内，重开库后用原报送号重送拿回原回执，`audit` 从已提交报送重放出同样决定，不依赖进程内存缓存。

## 单位与状态

| 字段 | 计量约定 |
|---|---|
| 深度、位置、边界、长度 | mm。槽口为 0，向下为正。剖面区段为 `[start,end)`。 |
| `profile`（笼节） | 每行依次为节底向上的起点、终点、外宽 mm、钢位移 L/mm。 |
| 空腔、溢流、实排、钢位移、库存 | L。剖面体积 mm³ 除以 1000000。 |
| 质量与模型吊钩净载 | kg。训练液为 1 kg/L。 |
| `minute`、`sequence` | 非负整数。分钟相同可按案内唯一序号接续，时间差为零。 |
| 精度 | JSON 整数、有限十进制字符串或分数字符串。回执分数约分，整数直接输出。 |

| 状态 | 账务结果 | 命令退出码 |
|---|---|---|
| `ACCEPTED` | 提交动作或返回原回执。计划仅保存预测和依赖。 | 0 |
| `FACT_EXCEPTION` | 观察事实已提交，进入待核或中断状态。 | 0 |
| `REJECTED` | 保存裁定与可查依据，实物维持最后已提交状态。 | 2 |
| `CONFLICT` | 请求、物理身份或序号与既存事实冲突。 | 3 |
| `RETRY_STORAGE` | 存储故障，可用原身份重发。 | 4 |
| `AUDIT_MISMATCH` | 回放结果与持久账不一致。 | 5 |

## 计量公式与原算例勘误

保存的原提示词与初始要求保留原文。以下修正数例的算术，沿用原剖面积、扣钢积分、搭接双钢和限值规则。

| 原算例 | 采用的公式与纠正值 |
|---|---|
| 标准段把 910 L/m 当成净容量，初始要求也用 910 L/m 断言界面 | `1400 × 650 × 1000 / 1000000 = 910 L` 是每米毛容量，扣单份钢 20 L/m 得 890 L/m。搭接双份钢段为 870 L/m。 |
| 标准首灌 955.5 L，累计 1911 L，越界增量 0.91 L | `Q(h)=∫[D−h,D) (A(z)/1000000−s(z)) dz`。单份钢段 `Q(h)=0.89h`。首灌 **934.5 L** 得高 1050、埋深 850，累计 **1869 L** 得高 2100、埋深 1900；再入 **0.89 L** 对应 2101 和 1901，应拒绝。高 1750 与 1749 分别对应 1557.5 L 与 1556.61 L，拆后埋深分别为 850 与 849。 |
| 3000 mm 处湿钢 60 L，吊钩净载 1537.6 kg | 下节 60 L，加上节搭入液中的 4 L 得 64 L。`1597.6−64=1533.6 kg`。全浸 128 L，净载仍为 1469.6 kg。 |
| 坍落首笔 1046.5 L，再入 546 L，累计 1592.5 L，恢复再入 91 L | 扩腔实增 `1400 × 130 × 500 / 1000000=91 L`。越过底部 500 mm 后且未达搭接时 `Q(h)=91+0.89h`。首笔 **1025.5 L**，再入 **534 L** 累计 **1559.5 L** 得高 1650，拆后埋深 750。再入 **89 L** 累计 **1648.5 L** 得高 1750，拆后埋深 850。标准剖面以同累计 1559.5 L 实入，拆后埋深为 `75850/89 mm`，可以拆节。 |

完整 6000 mm 标准毛容量 5460 L，搭接段 `[2800,3200)` 的钢占位为两份。全槽扣钢后标准净容量 **5332 L**，清落料的扩腔道为 **5423 L**。首灌鞋距底 240 和 241 的对照分别以 970.1 L 和 970.99 L 固定相同试算埋深 850，仅第一个满足鞋距底限值。

## 本次自检结果

`python3 -B -m wallbook --help`、临时库的 `init`、`seed`、`trench excavate`、`show`、`audit` 和六个 `demo --case` 均退出 0。`python3 -B -m unittest` 执行 24 项测试（原 `tests/test_wallbook.py` 12 项 + `tests/test_geometry_basis.py` 12 项），退出 0。测试输出并核验实际导入的仓内模块路径。

`tests/test_geometry_basis.py` 用本地 SQLite 留下几何依据复用回归：标准 6000 槽与 540 组合笼的完整验收账（满槽 1600 kg 实降 500 mm；1590 kg 预演 1000 mm 时起吊净载 `7938/5`=1587.6 kg；实排 455 L 后重开账簿凭原预演报实降，几何 `REUSED` 而因净载 `7988/5`=1597.6 kg 被 `HOOK_LOAD` 拒绝，账仍为 500 mm、排浆有效且无新增下笼段/溢流；补 455 L 后以新报送号引用同一预演办成 1000 mm 并多记 10 L 溢流，终账溢流 20 L；重开重送拿回原回执、审计回放 `ACCEPTED`、预演预测与两笔实降回执均可在历史账况查回）；`[900,1000)` 有效左壁 −375→−330 的 `span` 拒用/重新预演与 `depth` 对上 60 mm 办成两种口径；−320 时两口径均拒且普通实降报 `CLEARANCE gap=50`；跨已提交笼位变化借用报 `GEOMETRY_BASIS_SCOPE`；多段非恒宽笼（5 个宽度带）与 11/14 断点槽壁的配对计数（全量 `iterations=壁段×笼段`、复用 `pair_checks=0`、局部变化只做定点核对且与完整扫掠裁定一致）。
