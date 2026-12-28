# 双号资源审计

用途是比较两份**实际持有**清单、现用技能与魂印，筛选双向试验候选。命令不会建房、开战、治疗、换阵、调整技能、移动刻印或消耗道具。研究客户端并非官方客户端，登录可能使其他会话下线。请与同账号上的历史读取和房间任务错开，参见[登录说明](rooms.md)。

## 读取

在项目根目录运行。使用既有的单对配置，不运行参考项目的 WebUI。默认只离线预览，指定 `--execute` 才会登录。限定一个别名时只登录该账号。

```bash
python3 -B -m seertrace.resources
python3 -B -m seertrace.resources --execute
python3 -B -m seertrace.resources --alias ALPHA --execute
```

每次写入新的私有目录 `~/workspace/data/seer-trace/inventories/<时间>/`。每个别名一份 JSONL，保留时间、命令、长度、摘要与清单数据。资料页和阵容仅保留所需字段，省略昵称、个人编号、分享码和原始返回内容。不会记录密码、会话凭据、登录应答或网络头。原始精灵、刻印实例号仍属私有数据。

每号依次读取清单与详情。若会话中断，程序保留已写行，退出且不自动重登。确认账号空闲后，可用 `--extend` 指定该号按时间排序的已有分段。需要完整的初始清单，后续段以摘要链接前一段，使用相同的物种和实例集合，仅读缺失的详情。离线合并还要求位置、等级、背包、刻印、资料和阵容等字段一致。清单未读完或已变化时应另取新快照。

```bash
python3 -B -m seertrace.resources --extend "$first/ALPHA.jsonl" --execute
```

## 离线复算

以下变量为上一步输出的目录，每个 `--account` 后可接一个或多个文件。此命令不读账号配置、不联网、不覆盖已有结果。

```bash
python3 -B -m seertrace.resource_audit \
    --account "$first/ALPHA.jsonl" "$continuation/ALPHA.jsonl" \
    --account "$second/BETA.jsonl"
```

输出在 `~/workspace/runs/seer-trace/<时间>_resources/`。先看 `audit.md` 和 `coverage.csv`，再按账号打开 `pets.csv` 或 `pets.jsonl`。用 `source.segment` 和 `source.line` 定位原始记录，二者均从 1 开始。实例编号根据本号本次清单排序，仅在这组快照内稳定。原始跨期比较须在私有数据中按别名与 catchTime 联合定位。所有表格和试验草案都应留在本地。

没有结束行时保留已取得的详情，缺测配置为 null。缺页、摘要错误、身份冲突和不相容分段会中止离线合并。已生成报告但有未结束分段链、总数不符或前后面板核对失败时，命令返回 1。即使所有索引一致，也只说明多次读取相符，无法排除采集期间个别仓库存量配置发生变化。

## 口径与证据

- [PySeer 的背包和仓库说明](https://github.com/ubreakifix0925/PySeer/blob/be7e736b478a1c1d1afc60b0d45ce71e4defcf3e/docs/PySeer.md)与[精灵结构](https://github.com/ubreakifix0925/PySeer/blob/be7e736b478a1c1d1afc60b0d45ce71e4defcf3e/app/seer/petinfo.py)提供 43706、2303、2361、2301 的字段依据。每只详情要求全长、实例、物种和可比等级正确。背包还与单只详情逐字段比较。顺序按出战、待命各自从 1 开始。
- 独立位置表（`internal/lua/petbag/storage.go`）与位置含义（`internal/lua/petbag/position.go`）用于区分仓库、精英收藏与派遣。把两类旧清单作交叉核对，保留重叠关系，禁止按物种去重实例。排除放生记录。额外用 2052 总数字段核平，并将 41921 在用阵容与背包、2051 部件和 2052 称号比较。
- 刻印表（`internal/protocol/schema/mark.go`）按获取时间关联三孔。短编号只有同宠同 ID 候选时仍列待核。按槽保留空值 0、已关联记录与未解析引用。技能零编号、零 PP、缺失配置分别处理。药品仅核对 300011 至 300020，服务端未返回条目时数量未知。
- Suffocat 静态表（`internal/protocol/schema/const.go`）提供性格、特性候选和技能石名称。特性按 status 1 与完整有效参数比对。技能石采用 Fight Lab 的实服编号解释，单独标注，未混入普通技能的效果集合。
- 直接读取 SeerJAX 锁定快照（`seer-jax/config/effects.lock.json`）和本地 Fight Lab 的 skill-limitations、soul-coverage。图鉴不证明解锁，缺少限制记录也不证明已实现。分段限制保留原范围。技能覆盖不按 PP、房间规则或派遣状态筛除，另列出战、两背包与满级范围。
- 以 [DeepSee-R 中的 status 5 解释](https://github.com/twangrbag/DeepSee-R/blob/506749fd23a7d5f425b01c82121bbfb3a06aa192/assistant/engine/policy.py)筛出魂印候选。只在实际物种的图鉴列表中，按 SeerAPI 的 effect 号与八个实测参数匹配。严格口径要求参数尾部补零后唯一命中。未给出参考参数的唯一效果号仅进宽口径。将所得魂印 ID 和物种 ID 对接 Fight Lab 的 effectIcon。保留未分类、建模假设、支持条件和未解析记录。
- 公开表补充文件由整表读取生成，版本须与锁定快照一致。仅当本地缺少该文件且同一版本依然可用时，使用 `python3 -B -c 'from seertrace.resource_rules import supplement; supplement()'`。该操作不读取账号或精灵，输入仅为公开表名与分页位置，不改 SeerJAX 数据或锁文件。
- 两向搜索限于能用已装技能进行短对照、当前满血满级、无刻印与附加效果、无可见抗性且速度相差至少 25 的实例。差值是筛选条件，先手仍待验证。触发与对照交换轮次，对方固定同一技能。技能参数独有性基于全部已装技能，与物种独有性分开。未收录常用率证据，不能推断全服稀有度。草案须先完成[双端核验](trials.md)，再补齐队伍、版本和实际规则。

离线合成测试可运行 `TMPDIR="$HOME/workspace/scratch" python3 -B -m unittest discover -s tests -p test_resources.py`。

## 离线复核结果

两份清单各由两个分段组成。续读前先核对实例集合，复算时再比对初始面板和最终面板。两号的背包记录分别与独立预检记录逐字节相同。第二次离线生成的 32 项文件摘要与初次报告的 `digests.json` 一致。官方界面仍待对照。
