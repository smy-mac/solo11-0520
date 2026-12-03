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
| `trench open` | 槽道 | `{"depth":6000,"layer_size":500,"length":1400}`。可选 `rule`、`wall`、`datum`、`datum_depth`；显式给 `"buckets":true` 启用接收桶记账。 |
| `trench excavate` | 槽道 | `{"layer":1,"start":0,"end":500,"left":-325,"right":325}`。可选 `length` 须与开立相同。 |
| `trench widen` | 槽道 | `{"start":0,"end":500,"left":-390,"right":390}` |
| `trench collapse` | 槽道 | `{"start":0,"end":500,"left":-390,"right":390,"inner_left":-290,"inner_right":290}` |
| `trench clear` | 槽道 | `{"start":0,"end":500,"collapse":"fall-1"}` |
| `trench remeasure` | 待核槽道 | `{"start":0,"end":500,"left":-390,"right":390,"evidence":"fall-1"}`。可同时提供 `inner_left`、`inner_right` 作为复测有效边界。 |
| `trench liquid` | 槽道 | `{"direction":"add","amount":460}`。实排用 `drain`。启用接收桶的槽道入液须带 `source`、`low`、`high`（非负浓度闭区间）。 |
| `trench initial-liquid` | 槽道 | `{"amount":5460}`。接收桶槽道同样带 `source`、`low`、`high`。 |
| `trench finish` | 槽道 | `{}` |
| `cage section` | 笼节 | `{"length":3200,"mass":"798.8","bottom":"lap","top":"lap","profile":[[0,3200,540,"1/50"]]}` |
| `cage join` | 笼组合 | `{"lower":"lower-section","upper":"upper-section","overlap":400}`。可选 `rule`。 |
| `cage lower` | 笼组合 | `{"trench":"A","order":"A-lower","goal":6000,"end":3000,"limit":1600}`。可选 `original`、`plan`。 |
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
| `reclaim sample` | 化验报告名 | `{"low":4,"high":4,"parts":[{"bucket":"spill-1","amount":5},{"bucket":"spill-2","amount":5}]}`。单桶样只列一只原始桶；多桶按注明取样升数配制混合样。 |
| `reclaim load` | 车次名 | `{"amount":10,"limit":4,"buckets":["spill-1","spill-2"]}`。只报可用桶与接收上限，台账按办理原则给出并办理实际安排。 |
| `plan` | 拟执行目标 | `{"action":"cage.lower","input":{"trench":"A","order":"A-lower","goal":6000,"end":3000,"limit":1600}}`。同样支持 `concrete.pour` 与 `concrete.remove`。 |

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
| `reclaim sample` | `{"low":4,"high":4,"name":"lab-1","status":"ACCEPTED","composition":[["src-jia","1/2"],["src-yi","1/2"]]}` |
| `reclaim load` | `{"amount":10,"mode":"mixed","concentration_upper":4,"principle":"mix-first","status":"ACCEPTED"}` |
| `plan` | `{"action":"plan","status":"ACCEPTED","target":"B"}` |
| `show --case trench --target A` | 首层实挖后 `trench.A.capacity` 为 `455`。 |
| `audit --case trench --through 2 2` | 首层实挖后 `status` 为 `ACCEPTED`，`state.trench.A.capacity` 为 `455`。 |
| `demo --case narrow-to-wall` | `status` 为 `ACCEPTED`，`runs` 中的案名依次为 `narrow-to-wall-normal`、`narrow-to-wall-recovery`。 |

## 接收桶记账（训练算例）

`trench open` 显式带 `"buckets":true` 的槽道启用接收桶记账；旧槽道不启用，溢流仍只累计无来源证据的 `overflow` 总量，不能当成有来源的库存。浓度与接收限值均为训练算例。

* **来源与混合模型**：每笔期初液、补液带具名 `source` 和非负浓度区间 `[low, high]`。同一来源在案内始终代表同一份未知浓度，后续登记的区间须与旧区间相容，否则整笔拒收（`SOURCE_RANGE_CONFLICT`）。槽内液体视为均匀混合，先补入后结算溢流；溢流与实排都按排出前的混合比例扣减，槽内余液保留来源比例（槽道 `blend`）。
* **接收桶**：只有结算实际挤出的升数才进桶。补液本身、剖面变化、钢材或混凝土占位变化，凡未实际挤出都不产生桶。每次溢流生成一只 `bucket`（`kind=raw`），记录升数、来源配比和所属溢流；坍落缩容等无补液动作只要挤出液体也同样另记原始桶。
* **化验报告**：`reclaim sample` 登记单桶样，或从几只原始桶按注明取样升数配制的混合样（训练忽略取样损耗）。报告给浓度闭区间，并永久保留取样配比与所指原始桶；桶事后被混合或提走不影响报告受理，但混合桶不能再当原始桶取样（`MIXED_BUCKET_SAMPLE`）。新报告若让所有相容的来源浓度都消失，则 `EVIDENCE_CONFLICT` 拒收，已有证据、库存与回执保持原样。
* **联立裁决**：来源区间与全部已接受报告组成对未知浓度的线性不等式组，由 `wallbook/evidence.py` 用精确有理数 Fourier–Motzkin 消元求可行性与浓度上界。例如甲∈[1,2]、乙∈[6,7] 且等份混合样恰为 4 时，混合物的真实上界是 4；不能把两个分别可达的上界 2 和 7 拼成 4.5，因为甲=2、乙=7 与共同证据冲突。
* **装车**：`reclaim load` 只报可用桶和接收条件（升数、浓度上限）。实际交出的泥浆在所有与当前证据相容的情况下都不得超限，否则 `NO_ADMISSIBLE_LOAD` 拒收，倒桶与扣量都不发生。日常办理原则 `mix-first`：多桶申请时若整桶混合后的上界不超限，优先把选中的桶整桶倒入空桶匀混再提取（`mode=mixed`），原桶结零并记入 `merged_from`，未装走的部分已是混合物，账上再不能挑出原来某一桶；混合不成立才回退到单桶提取（`mode=single`）。
* **回执**：`shipment` 可查装走升数、来源配比、用于裁决的 `concentration_upper` 和证据快照（来源版本与报告名单）。同报送重发取回原回执，不重扣库存，迟到化验不改写历史回执。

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

`python3 -B -m wallbook --help`、临时库的 `init`、`seed`、`trench excavate`、`show`、`audit` 和六个 `demo --case` 均退出 0。`python3 -B -m unittest` 执行 20 项测试，退出 0。测试输出并核验实际导入的仓内模块路径。
