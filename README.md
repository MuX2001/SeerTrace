<h1 align="center">SeerTrace</h1>

<p align="center">
  <strong>《赛尔号》对战复盘与双账号实验工具</strong>
</p>

<p align="center">
  <strong>简体中文</strong> · <a href="README.en.md">English</a> &nbsp;|&nbsp;
  <a href="#快速开始">快速开始</a> ·
  <a href="#解析自己的回放">解析回放</a> ·
  <a href="docs/usage.md">使用指南</a> ·
  <a href="SPEC.md">数据格式</a>
</p>

SeerTrace 是一款命令行工具，能从本地缓存或授权账号的战绩中采集回放，导出逐回合的 **CSV 和 JSONL**。用表格筛选换宠、出招和伤害，或用脚本跟踪每只精灵的 HP、PP 和状态变化。

做双账号实验时，可以把双方的操作日志和回放逐回合对照。例如，[换入梅赫维特](docs/duel-batch.md#梅赫维特换入)时，玩家只选了换宠，回放里却能看到梅赫维特自动使出了第一格技能。

[SeerJAX](https://github.com/MuX2001/SeerJAX) 支持在 GPU 上离线模拟 6v6 对战。

[![SeerTrace 架构图，展示回放采集、离线解析和双账号私房对战日志的逐回合比对](SeerTrace-Architecture.svg)](SeerTrace-Architecture.svg)

## 快速开始

准备 **Python 3.11+** 和 Git。在 Linux 或 WSL2 下直接从源码运行，离线解析只用 Python 标准库。

```bash
git clone https://github.com/MuX2001/SeerTrace.git "$HOME/workspace/projects/seer-trace"
cd "$HOME/workspace/projects/seer-trace"
python3 -B -m seertrace ingest notes examples/fixture-notes.json | python3 -m json.tool
```

示例读取仓库自带的[虚构战报](examples/fixture-notes.json)，无需账号或游戏客户端。在输出的 `turns[0].events` 中，我方选择了技能 11（`intent`），实际使出了这招（`action`），对方受到的伤害为 0（`hit`）。

[保存原件并复核结果](docs/usage.md#离线示例) · [安装到虚拟环境](docs/usage.md#可选安装到虚拟环境)

## 解析自己的回放

在 Windows 客户端打开 **头像 → 对战记录 → 回放**。播放结束后，在 WSL2 中运行以下命令，SeerTrace 会自动定位本地缓存。

```bash
python3 -B -m seertrace collect
```

已有缓存副本时，可以直接指定 `record` 目录或其中的日期子目录。

```bash
python3 -B -m seertrace collect /path/to/record
```

`collect` 会归档所选目录中的全部回放，原缓存保持不变。打开命令返回的 `output` 目录，从 **`review.csv`** 开始复盘。每回合双方各占一行，按对局（`match`）和回合（`round`）筛选，就能对照双方的技能和剩余 HP。

- 批量分析时读取 `trajectories.jsonl`，单场记录在 `matches/`。
- 如果回合数对不上，先看 `summary.json`，再到 `cache-index.jsonl` 查看哪些回放缺少结束标记或解析失败。

[只导入一场](docs/unity.md#repeatable-commands) · [比较两次采集](docs/unity.md#check-for-changes) · [常见问题](docs/usage.md#常见问题)

## 更多用法

- **[建立回放库](docs/usage.md#读取账号战绩)**　无需启动客户端即可下载回放。合并多账号战绩时，自动去重并保留各自的视角。
- **[导出中文战报](docs/report.md)**　用本地图鉴和归档生成回放库概览或单场战报，在终端查看或导出 SVG 和 PNG。
- **[设计双账号实验](docs/usage.md#双账号实验)**　从[示例计划](examples/private-plan.json)生成双方操作卡，交换房主后重复对战，比较出手顺序。
- **[校验模拟器](docs/unity.md#calibration)**　用 `calibration/` 中的对局状态与 SeerJAX 的预测对照。

SeerTrace 是非官方工具。仅使用获准访问的账号和数据。联网前请阅读[账号配置与风险说明](docs/usage.md#在线功能配置)。请将凭据、原始回放和私人日志留在本机。

## 开发与反馈

```bash
python3 -B -m seertrace --help
python3 -B -m unittest discover -s tests
```

[提交问题](https://github.com/MuX2001/SeerTrace/issues)时，请附上 Python 版本、运行命令和脱敏后的最小复现示例。需要了解内部实现，可从[项目架构](SPEC.md#architecture)和[轨迹格式](SPEC.md#trajectory-v1)开始。

## 许可协议

原创代码、文档和示例采用 [PolyForm Noncommercial 1.0.0](LICENSE)，限非商业用途。第三方代码、游戏素材和对战数据的权利归各自权利人所有。
