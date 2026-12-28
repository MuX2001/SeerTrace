# SeerTrace

SeerTrace turns saved Seer battle evidence into versioned, inspectable JSON Lines on Linux or WSL2. Run from this directory with Python 3.11 or newer. The offline readers use the standard library. Optional battle simulation also uses Node.js 24 and the local Fight Lab reference.

## 离线快速验证

从仓库根目录运行。以下命令使用自带的虚构样例，无需账号、游戏客户端或第三方依赖。

```bash
python3 -B -m seertrace ingest notes examples/fixture-notes.json
python3 -B -m seertrace schedule examples/private-plan.json --side player
python3 -B -m unittest discover -s tests
```

第一条命令输出一条 JSON 轨迹，第二条输出四张单方操作卡。需要本地参考库或私有归档的测试会自动跳过。

**发布范围与隐私**　仓库只提供源码、说明、测试和示例。第三方参考库、账号配置、原始回放、库存与实验交接包均需单独保管。即使移除了账号编号，阵容、时间和文件摘要仍可能关联到具体对局。请将原件和衍生文件保留在仓库外。可选依赖及其固定版本见[参考库说明](docs/audit.md#local-dependencies)。

## 双账号同房与保活

大陆服免窗口运行。用本机 `.env` 填写测试账号，格式见 [.env.example](.env.example)。已有文件请直接编辑，首次创建可运行 `test -e .env || install -m 600 .env.example .env`。Git 已忽略 `.env`。在线功能需要自行准备指定版本的 PySeer，仅限有权操作的账号。请先阅读[使用说明和账号风险](docs/rooms.md)。

```bash
python3 -B -m seertrace rooms --list                # 离线检查，只显示别名与配对
python3 -B -m seertrace rooms --execute             # 单组持续保活，Ctrl+C 退房
python3 -B -m seertrace rooms --pair BETA:ALPHA --execute --duration 360
python3 -B -m seertrace rooms --all --execute       # 按 SEER_PAIRS 批量开房
```

每对账号单独建一个传统自由房，双方都确认同房后输出 `paired`。默认每 30 秒核对一次，保持未准备状态，不会开始战斗。

## 双号判定实验

[第二批、晨曦对照与自动技复核](docs/duel-batch.md)使用 `python3 -B -m seertrace.duel_batch`。默认只核对计划。批次工具依赖原实验的私有交接包、库存快照和[本地授权配置](docs/duel-batch.md#本地授权配置)。执行时限定两号、指定个体和编号私房。道具组会消耗库存，部分实验会临时调整阵容、技能或装备。

首批 [P0/P1 八局实服对打](docs/duel.md)已完成，共 109 回合，八场均有双方战绩及回放。专用命令 `python3 -B -m seertrace.duel` 默认离线，显式执行会临时换队、开战、选招、补位和恢复阵容。仅支持本批两个授权账号的指定私房计划。

可用 `python3 -B -m seertrace.probes` 核对两号库存和计划，加上 `--simulate` 在本地执行双方的短脚本。见[输入参数、对照设计和模拟结果](docs/probes.md)。

## 双号资源审计

使用已有配对。先确认同账号没有其他登录任务。只查询精灵、刻印、阵容和相关装备，不调整配置。见[审计口径、分段续读与离线复算](docs/resources.md)。

```bash
python3 -B -m seertrace.resources                     # 离线预览
python3 -B -m seertrace.resources --execute           # 逐号采集，两份私有清单
python3 -B -m seertrace.resource_audit --account "$snapshot/ALPHA.jsonl" --account "$snapshot/BETA.jsonl"
```

将 `snapshot` 指向采集输出的目录。打开报告目录中的 `audit.md` 和 `coverage.csv` 查看共有、独有、映射缺口与试验候选。

## 无头读取对战记录和完整回放

用同一份本地 `.env` 选择一个有权使用的账号。只登录指定别名，取回当前“所有”列表后断开游戏连接。无需开窗口、配对或开战。回放服务使用明文 HTTP，路径中含参战编号。请在可信网络使用，见[操作说明、数据范围和账号风险](docs/history.md)。

```bash
python3 -B -m seertrace history --account BETA                 # 离线预览
python3 -B -m seertrace history --account BETA --execute       # 列表和全部可获取的回放
python3 -B -m seertrace history --account BETA --execute --list-only
python3 -B -m seertrace history --account BETA --execute --resume "$previous_run"
python3 -B -m seertrace history --verify "$previous_run"       # 离线复核
```

打开输出目录里的 `history.csv` 查看战绩和阵容，`review.csv` 查看各回合读数。BETA 实测取得当时可见的 20 场、532 回合，全部通过校验。服务端保留期限和更早记录的可用性未知。

### 多账号回放库

```bash
python3 -B -m seertrace library ALPHA BETA             # 离线合并全部历史批次
python3 -B -m seertrace library ALPHA BETA --execute   # 逐号增量获取，再合并
python3 -B -m seertrace library --verify "$library"    # 离线复核指定总表目录
```

在输出目录中打开 `history.csv` 看每场唯一记录，`accounts.csv` 按账号筛选战绩。ALPHA 和 BETA 首次合并后共有 40 场、1,216 回合。重复采集会保留来源，同一场对战只写一份轨迹。详见[多账号合并和去重](docs/history.md#多账号合并和去重)。

## Retrieve a historical Unity replay

For a **batch** on the tested Windows client, sign in, open **头像 → 对战记录 → 所有**, then run the following in WSL. Leave the 1600×900 game window in front. This mode moves the mouse. Switching windows interrupts the run. Using automated input can put the account at risk under [Taomee's terms](https://www.61.com/about/service.html). See the [playback guide](docs/playback.md) for limits and recovery.

```bash
python3 -B -m seertrace.playback             # inspect, no input
python3 -B -m seertrace.playback --scan      # scroll only
python3 -B -m seertrace.playback --execute   # open rows and archive
```

For **manual playback** with offline collection, use the following steps.

1. Sign in with your own Taomee account **in the official Windows SeerLauncher / 赛尔号巅峰之战 client**. Keep passwords, verification codes and session data there. The [official FAQ](https://www.taptap.cn/moment/677238891467507739) describes the account requirement.
2. Use **头像 → 对战记录 → 回放** for a match you may access. The [replay announcement](https://www.taptap.cn/moment/733374714159826778) documents this entry point. Keep the replay open through the end if possible. Note its mode, client build, turn count and a few entries from 详细战报 for cross-checking. Opening several records is fine.
3. Run the collector after the files settle.

```bash
python3 -B -m seertrace collect
```

After opening more replays, run `python3 -B -m seertrace collect --since "$previous_run"` with the previous output directory. The `changes` result counts added, removed, modified and unchanged files and identifies groups that gained a closing marker.

On WSL this locates the current Windows profile and reads `AppData/LocalLow/taomee/赛尔号/record`. For an authorized copy on Linux, pass the record directory or one dated subdirectory as the last argument. The command archives **all replay groups in that directory**, including incomplete ones. See [the narrower single-group workflow](docs/unity.md#repeatable-commands) for selective collection. No sign-in automation or connection to the game server is involved. An empty cache cannot enumerate the account's server history.

The printed `output` directory is under `~/workspace/runs/seer-trace/`. Open `summary.json` and `review.csv` first. There are two rows per round in file order. A skill ID of zero is an opaque placeholder. The `hurt` and `real_hurt` fields may differ. See [native evidence and limitations](docs/unity.md) before interpreting the values.

- `cache-index.jsonl` lists each local group and its source hashes. `partial` means the observed prefix lacks a terminal marker. `unparsed` preserves the source with a diagnostic.
- `trajectories.jsonl` and `matches/*.json` contain the normalized match views. `calibration/*.json` is a deliberately smaller export for the optional SeerJAX offline reader.
- Private originals are stored once under `~/workspace/data/seer-trace/objects/`. Retained indexes live under `manifests/`. Raw bytes can include account identifiers, names and both teams' private builds. Keep the entire archive and runs local. Hashes do not anonymize data.

The [desktop trial](docs/playback.md#measured-trial) extended the [original nine groups](docs/unity.md#measured-coverage) to **20 replay groups, 684 rounds and 20 end markers** on one installation. Field meanings, server history coverage and simulator fidelity remain separate questions.

## Other workflows

- [Two-account private trial cards and manual reports](docs/trials.md)
- [Reference audit, evidence levels and reproducible video-transcript experiment](docs/audit.md)
- [Trajectory contract](SPEC.md), [experimental plan](PLAN.md) and [task status](TASKS.md)

```bash
python3 -B -m seertrace --help
TMPDIR="$HOME/workspace/scratch" python3 -B -m unittest discover -s tests -v
```

Tests use synthetic cases for failure paths. Local reference, sibling reader and live archive checks are optional. The core suite works without any of those inputs.
