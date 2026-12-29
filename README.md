# SeerTrace

**简体中文** · [English](README.en.md)

**赛尔号对战记录采集、回放解析与实验复核工具。** SeerTrace 将本地 Unity 回放、人工战报和授权账号的对战记录整理成带来源的 JSON Lines 和 CSV。你可以逐回合查看出招、换宠、HP 和 PP 变化，也可以从原始文件重建轨迹，核对模拟器与实战的差异。

[安装](#安装) · [离线示例](#离线示例) · [解析本地回放](#解析本地回放) · [读取账号战绩](#读取账号战绩) · [双账号实验](#双账号实验) · [常见问题](#常见问题) · [许可协议](#许可协议)

| 你想做什么 | 从哪里开始 | 需要准备 |
| --- | --- | --- |
| 先看一条轨迹长什么样 | [导入示例并复核](#离线示例) | Python 3.11+，仓库自带样例 |
| 分析已下载的对局 | [发现和归档回放](#解析本地回放) | 本地 `record` 目录或其中一个日期目录 |
| 从客户端批量播放回放 | [桌面辅助](#桌面辅助) | WSL2、已登录的 Windows 客户端 |
| 无需打开窗口，拉取战绩和回放 | [查询历史](#读取账号战绩) | 指定版本的 PySeer、一个授权账号 |
| 合并多个批次，去掉重复对局 | [多账号回放库](#多账号回放库) | 已采集的历史批次，离线合并无需登录 |
| 设计双号对照，核对双方操作 | [双账号实验](#双账号实验) | 排程可离线完成，在线操作另需授权和配对 |

## 安装

### 从源码运行

使用 Linux 或 WSL2，准备好 Git 和 Python 3.11+，在 Bash 中运行。离线解析只使用 Python 标准库，下载源码后即可使用。已有仓库时直接进入项目根目录。

```bash
python3 --version   # 需要 3.11 或更高版本
git clone https://github.com/MuX2001/SeerTrace.git "$HOME/workspace/projects/seer-trace"
cd "$HOME/workspace/projects/seer-trace"
python3 -B -m seertrace --help
```

看到 `collect`、`ingest`、`verify` 等子命令就可以继续。下文示例均在仓库根目录运行。`-B` 用于避免在源码目录写入 Python 字节码。

### 可选安装到虚拟环境

如果希望在其他目录调用离线工具，可把当前版本安装到独立环境。已有合适的环境时直接激活它，跳过创建步骤。安装前确认虚拟环境已激活。

```bash
python3 -m venv "$HOME/workspace/envs/venv/seer-trace"
source "$HOME/workspace/envs/venv/seer-trace/bin/activate"
python3 -m pip install .
python3 -B -m seertrace --help
```

安装时可能需要联网下载构建工具。示例文件、测试和外部参考库仍按源码目录定位。需要 PySeer、Fight Lab 等本地依赖时，请在源码根目录运行。完整依赖清单见[参考库说明](docs/audit.md#local-dependencies)。

## 离线示例

无需游戏客户端、账号或网络。下面把[虚构战报](examples/fixture-notes.json)转换为一条轨迹，同时保存输入原件，再从原件复算。每次运行都会创建独立的示例目录。

```bash
umask 077
runs="$HOME/workspace/runs/seer-trace"
vault="$HOME/workspace/data/seer-trace/objects"
mkdir -p "$runs"
demo=$(mktemp -d "$runs/notes-demo-XXXXXXXX")

python3 -B -m seertrace ingest notes examples/fixture-notes.json \
    --archive "$vault" > "$demo/trace.jsonl"
python3 -m json.tool "$demo/trace.jsonl"
python3 -B -m seertrace verify "$demo/trace.jsonl" --archive "$vault"
```

第一条轨迹的 `schema` 为 `seertrace.trajectory/v1`，`origin` 为 `fixture`。展开 `turns[0].events`，可以看到选招意图 `intent`、实际动作 `action` 和结果读数 `hit` 分开记录。复核成功时，摘要中 `match_keys` 和 `turn_rows` 都为 `1`。

每条 JSON Lines 记录独占一行。上面的样例只有一条，适合用 `json.tool` 展开。查看多场数据时可用 `head -n 1 trajectories.jsonl | python3 -m json.tool` 只展开第一条。

## 解析本地回放

### 找到缓存并归档

1. 在 Windows 官方客户端登录有权使用的账号，打开 **头像 → 对战记录 → 回放**。尽量播放至结束，等文件写入完成。参见[账号说明](https://www.taptap.cn/moment/677238891467507739)和[回放入口说明](https://www.taptap.cn/moment/733374714159826778)。
2. 在 WSL2 运行下方命令。工具使用 PowerShell 和 `wslpath` 定位当前 Windows 用户的 `AppData/LocalLow/taomee/赛尔号/record`。如果已经有获准使用的缓存副本，可以直接用下一组命令。
3. 记下命令返回的 `output` 路径，在该目录打开 `summary.json` 和 `review.csv`。

```bash
python3 -B -m seertrace collect
```

在 Linux 或 WSL2 手动指定目录时，把路径改成实际的 `record` 目录或其下的 `YYYY_MM_DD` 子目录。保留原始文件名和目录结构。

```bash
record_dir="$HOME/workspace/data/seer-trace/record"
python3 -B -m seertrace discover "$record_dir"    # 只查看分组和解析状态
python3 -B -m seertrace collect "$record_dir"     # 归档并生成报告
```

`collect` 只读本地缓存，会归档指定目录内的**全部回放组**，包括不完整的组。只想处理某一场时，按[单组导入说明](docs/unity.md#repeatable-commands)使用 `discover` 返回的 `key`。也可设置 `SEERTRACE_RECORD` 指定默认缓存目录。

### 查看结果和复核

默认报告目录是 `~/workspace/runs/seer-trace/` 下的独立子目录。原始文件按内容摘要保存在 `~/workspace/data/seer-trace/objects/`，索引另存于 `manifests/`。使用 `--workspace` 指定其他工作区时，复核也要指向同一份归档。

| 文件 | 先看什么 |
| --- | --- |
| `summary.json` | `groups_found` 是发现的组数，`turn_rows` 是已解析回合数，`unparsed` 列出无法解析的组 |
| `cache-index.jsonl` | 每组的文件摘要和状态。`with_marker` 有结束标记，`partial` 缺少结束标记，`unparsed` 附带解析诊断 |
| `review.csv` | 每回合两行，按文件中的结算块顺序排列，可筛选回合、精灵、技能和伤害 |
| `trajectories.jsonl`、`matches/` | 全部已解析轨迹以及逐场 JSON，保留事件来源和观测依据 |
| `calibration/` | 供 SeerJAX 等下游工具读取的精简视图，完整证据仍在轨迹中 |

使用上一次的 `output` 路径设置 `run`，从原件复算已有轨迹。

```bash
read -r -p '上次 collect 输出目录（完整路径） ' run
vault="$HOME/workspace/data/seer-trace/objects"
python3 -B -m seertrace verify "$run/trajectories.jsonl" --archive "$vault"
```

播放更多回放后，用 `python3 -B -m seertrace collect "$record_dir" --since "$run"` 比较两次采集。如果之前使用 WSL2 自动定位，省去 `"$record_dir"`。返回的 `changes` 会列出新增、变动和补齐结束标记的情况。

技能编号为零时保留为未知，`hurt` 与 `real_hurt` 也可能不同。详见[字段解释与实测范围](docs/unity.md)。

### 桌面辅助

需要批量打开回放时，在已登录的 Windows 客户端进入 **头像 → 对战记录 → 所有**，保持 **1600 × 900 客户区** 位于前台。在 WSL2 中先检查画面，再按需选择扫描或播放。

```bash
python3 -B -m seertrace.playback                # 识别画面，不发送输入
python3 -B -m seertrace.playback --scan         # 滚动列表并计数
python3 -B -m seertrace.playback --execute      # 逐条打开并归档
```

扫描和播放会移动系统鼠标，需全程看管，切换窗口会中断。自动输入可能带来账号风险，使用前请阅读[淘米服务条款](https://www.61.com/about/service.html)和[桌面操作与恢复说明](docs/playback.md)。

## 在线功能配置

**只处理有权使用的账号和数据。** 本项目是非官方研究工具。登录可能使同账号的其他会话下线。游戏连接使用普通 TCP，回放下载使用明文 HTTP，路径中含参战编号。请仅在可信网络中使用，先阅读[账号风险说明](docs/rooms.md)。本地解析无需以下配置。

### 准备 PySeer

在线登录和库存解析依赖[指定版本的 PySeer](https://github.com/ubreakifix0925/PySeer/tree/be7e736b478a1c1d1afc60b0d45ce71e4defcf3e)。首次准备时，在仓库外保存参考库，并在 SeerTrace 根目录建立本地链接。已有该版本时跳过下载，把 `dep` 指向现有目录。

```bash
dep="$HOME/workspace/deps/PySeer"
git clone https://github.com/ubreakifix0925/PySeer.git "$dep"
git -C "$dep" rev-parse HEAD
```

核对输出是否为 `be7e736b478a1c1d1afc60b0d45ce71e4defcf3e`。如果上游版本已变化，使用上方固定版本的源码。确认无误后执行以下命令，已有正确链接时跳过。

```bash
mkdir -p refs
ln -sT "$dep" refs/PySeer-main
```

SeerTrace 会校验所需文件的摘要。无需启动 PySeer 的 WebUI，也无需把账号交给其他程序。

### 配置本机账号

在 Linux 文件系统内创建私有配置，已有 `.env` 时保留原内容。用本地编辑器填写，格式见 [`.env.example`](.env.example)。

```bash
test -e .env || install -m 600 .env.example .env
chmod 600 .env
git check-ignore .env
```

- 只读取一个账号的历史时，保留 `SEER_ALPHA_ID` 和 `SEER_ALPHA_PASSWORD` 并填入自己的值。删除未使用的账号行及 `SEER_PAIRS`。
- 双号实验需同时填写 `ALPHA`、`BETA` 两组，并保留 `SEER_PAIRS=ALPHA:BETA`。左侧为房主，右侧为客号。
- 别名会出现在报告和日志中，避免使用真实姓名或账号编号。不要执行 `source .env`，也不要把凭据放进命令参数、截图或 Git。

保存后先做离线检查。第一条只显示别名和配对，第二条显示查询计划，均不会登录。

```bash
python3 -B -m seertrace rooms --list
python3 -B -m seertrace history --account ALPHA
```

## 读取账号战绩

### 单账号查询

`history` 只登录指定别名，读取当前“所有”列表后断开游戏连接。下方两条命令**都会登录**，按需选一条。服务端能看到多少历史记录取决于当前列表，无法保证覆盖更早的对局。

```bash
python3 -B -m seertrace history --account ALPHA --execute --list-only  # 只取列表
python3 -B -m seertrace history --account ALPHA --execute              # 列表和可用回放
```

打开输出目录的 `history.csv` 查看战绩和阵容，通过 `results.jsonl` 确认每场回放的核验状态，逐回合数据在 `review.csv`。对已完成的批次，可在断网时复核。

```bash
read -r -p '历史采集输出目录（完整路径） ' previous_run
python3 -B -m seertrace history --verify "$previous_run"
```

如果下载中断，将 `previous_run` 指向同一账号含 `parts.jsonl` 的回放采集目录。运行 `python3 -B -m seertrace history --account ALPHA --execute --resume "$previous_run"` 会重新登录、查询列表，复用已保存的分片。只取列表的批次不能用于续传。

### 多账号回放库

`library` 将同一场对战的多个来源合并，保留每个账号的视角。离线合并时，每个别名都需要至少一个已完成的回放采集批次。

```bash
python3 -B -m seertrace library ALPHA BETA             # 离线合并
python3 -B -m seertrace library ALPHA BETA --execute   # 逐号联网更新，再合并
```

在 `history.csv` 中按对局查看，在 `accounts.csv` 中按账号筛选。用 `python3 -B -m seertrace library --verify "$library"` 离线复核，`library` 取合并命令返回的 `output` 路径。详见[多账号合并和去重](docs/history.md#多账号合并和去重)。

## 双账号实验

### 离线排程

[示例计划](examples/private-plan.json)定义了四局对照。按双方视角分别发卡，每条命令会输出四行 JSON。操作卡记录事先安排的动作，实际选择和结算需另行记录。

```bash
python3 -B -m seertrace schedule examples/private-plan.json --side player
python3 -B -m seertrace schedule examples/private-plan.json --side enemy
```

开始自己的试验前，先在仓库外另存计划，填入实测阵容和客户端版本。双方独立记录后，按[双视角试验指南](docs/trials.md)导入战报并用 `order-study` 比较出手顺序。

### 同房与保活

需要[一对已配置的账号](#配置本机账号)。先预览配对，再选择一种执行方式。每对账号会单独建立一个传统自由编号房，双方确认同房后输出 `paired`，默认每 30 秒核对一次。双方保持未准备状态，不会开始战斗。

```bash
python3 -B -m seertrace rooms                                     # 离线预览
python3 -B -m seertrace rooms --pair ALPHA:BETA --duration 360 --execute
python3 -B -m seertrace rooms --all --execute                      # 所有配对，Ctrl+C 退出
```

省略 `--duration` 时会持续保活。退出后检查 `released` 和 `closed` 事件。多组并行、断线处理和限制见[房间说明](docs/rooms.md)。

### 库存与判定实验

| 工作流 | 使用条件与操作范围 |
| --- | --- |
| [双号资源审计](docs/resources.md) | 配置一对账号后，用 `python3 -B -m seertrace.resources` 预览。加 `--execute` 会逐号查询库存，保存私有清单。离线分析另需固定版本的公开数据表 |
| [离线排练](docs/probes.md) | `seertrace.probes` 需要库存审计和实验交接包。`--simulate` 另需 Node.js 24 和指定版本的 Fight Lab |
| [首批私房对打](docs/duel.md)与[后续批次](docs/duel-batch.md) | 仅适用于原实验的授权配对和指定个体。执行会换队、开战或调整装备，道具组会消耗库存。批次工具还需[本地授权配置](docs/duel-batch.md#本地授权配置) |

公开仓库不含第三方源码、个人配置、回放原件、库存快照和私有交接包。自动对打的实验记录见[实测结果与缺项](docs/duel-followup.md)。普通离线解析和排程可独立使用。

## 常见问题

| 现象 | 处理方法 |
| --- | --- |
| `No module named seertrace` | 确认当前目录含 `pyproject.toml` 和 `seertrace/`，或激活安装了本包的环境。用 `python3 --version` 核对解释器 |
| `no matching cached replays` | 确认已播放过有权查看的回放，目录包含日期子目录和原始 `.replay` 文件。空缓存无法列出服务器历史 |
| `replay changed during read` 或 `partial` | 等待写入结束再采集。持续缺少结束标记时保留片段，避免据此推断胜负 |
| `collect` 返回 1 | 部分组无法解析。查看 `cache-index.jsonl` 中的 `error`，可解析的组仍会生成报告 |
| `account file is not private` | 将配置放在支持 POSIX 权限的文件系统中，执行 `chmod 600 .env` |
| `unexpected PySeer revision` | 核对 `refs/PySeer-main` 指向的源码版本，以及文件是否被修改或转换了换行符 |

**共享前检查隐私。** 原始文件可能含双方账号编号、昵称和精灵个体信息。即使移除了编号，时间、阵容和文件摘要仍可能关联到具体对局。将原件、报告和日志留在本机，反馈问题时使用虚构样例或已脱敏的最小复现。

## 测试与研究资料

```bash
python3 -B -m unittest discover -s tests -v
```

核心测试使用虚构数据和内存模拟服务。需要参考库、SeerJAX 或私有归档的测试会在缺少相应输入时跳过。查看单个命令的参数可用 `python3 -B -m seertrace collect --help`。

- [轨迹格式与证据分级](SPEC.md) · [参考项目与依赖版本](docs/audit.md)
- [研究计划](PLAN.md) · [进度与待验证项](TASKS.md)
- [桌面采集实测](docs/playback.md#measured-trial)覆盖 20 场、684 回合。[双账号合并实测](docs/history.md#首次合并)得到 40 场、1,216 回合。样本规模仅反映当次可见记录。

## 许可协议

SeerTrace 的原创代码、文档和示例采用 [PolyForm Noncommercial License 1.0.0](LICENSE)，源码公开，限非商业用途。可按协议用于个人学习、非商业研究和实验，也可按条款修改和分发。协议对教育机构、公共研究机构等另有明确规定。

分发副本时，请一并提供许可全文或[协议原文链接](https://polyformproject.org/licenses/noncommercial/1.0.0)，并保留许可方提供的所有 `Required Notice:` 声明。超出许可范围的商业用途需另行获得授权。

这项许可含商业用途限制，因此不符合 [OSI 的开源定义](https://opensource.org/osd)。第三方代码、游戏素材和对战数据的权利归各自权利人所有。本节为中文摘要，完整条款以 [LICENSE](LICENSE) 为准。
