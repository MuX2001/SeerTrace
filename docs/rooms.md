# 双账号同房与批量保活

`rooms` 在 Linux / WSL2 下使用 Python 3.11+，两个大陆服淘米账号分别登录，房主创建**巅峰圣战 → 自由模式 → 传统模式**的指定加入房间，客号用本次返回的房间号进入。保持未准备状态，不改阵容、不发起匹配或战斗。准备会触发开战倒计时。房号是入房凭据，不保证只有指定的人知道，默认不打印。

**账号风险**　这是非官方客户端。[淘米服务条款](https://www.61.com/about/service.html) 第 4.1.3 和 4.1.15 条涉及第三方登录、账号交易和共享。请只使用有权操作且允许用于该测试的账号。登录可能使同账号的其他客户端下线。账号认证使用 HTTPS，后续游戏连接使用普通 TCP，含会话信息，请在可信网络中运行。不要把密码发到聊天、命令行或测试日志。

## 配置

从项目根目录运行。已有 `.env` 时保留内容，新环境可以从模板开始。

```bash
test -e .env || install -m 600 .env.example .env
chmod 600 .env
git check-ignore .env
```

用本地编辑器填写 [.env.example](../.env.example) 对应的 `.env`，例如以下四号两房配置。每项的等号后填自己的米米号或密码。

```dotenv
SEER_PAIRS=ALPHA:BETA,GAMMA:DELTA
SEER_ALPHA_ID=
SEER_ALPHA_PASSWORD=
SEER_BETA_ID=
SEER_BETA_PASSWORD=
SEER_GAMMA_ID=
SEER_GAMMA_PASSWORD=
SEER_DELTA_ID=
SEER_DELTA_PASSWORD=
```

- 左边是房主，右边是客号。每对占一个房间。账号可只登记，未选中的账号不会登录。只有两号时只保留第一对及其四项凭据。
- 别名以大写英文字母开头，可含大写字母、数字和下划线，最多 32 字符。别名会显示在日志里，请勿用真实身份作为别名。同一批内，账号和别名均不能重复占座。不要在另一进程中同时使用同一个号。
- 文件为 UTF-8 明文。只把整行开头的 `#` 当作注释。密码中的 `#`、`=`、反斜线、美元符号按原样保留。首尾空格用一对单引号或双引号包住。每项占一行，不做变量替换，不执行 shell。不要 `source .env`。
- 支持 `--env-file 路径`。默认读取当前目录的 `.env`。Git 忽略 `.env` 和 `.env.*`，仅保留可提交的 `.env.example`。其他文件名请放到仓库外。权限检查要求 POSIX 下其他用户和同组用户均无读写权限。
- 在线登录从本地 [PySeer 参考库](audit.md#local-dependencies) 加载认证和序号函数，并核对[已审阅版本](audit.md#what-was-inspected)的文件摘要。不启动它的 WebUI。无需安装 Python 包或启动 Windows 游戏窗口。离线命令无需参考库。

## 运行

```bash
# 只在本地校验配置、列出别名、预览计划
python3 -B -m seertrace rooms --list
python3 -B -m seertrace rooms

# 选择一对，持续运行至 Ctrl+C
python3 -B -m seertrace rooms --pair ALPHA:BETA --execute

# 交换房主，保持 360 秒。计时从双方确认同房开始
python3 -B -m seertrace rooms --pair BETA:ALPHA --duration 360 --execute

# 启动配置中的所有配对，或临时重新配对，不修改文件
python3 -B -m seertrace rooms --all --execute
python3 -B -m seertrace rooms --pair ALPHA:GAMMA --pair BETA:DELTA --execute
```

未指定 `--execute` 时不联网。只有一对默认配置时可省略 `--pair`。多对默认配置需要显式 `--all` 或重复指定 `--pair`。各组依次登录建房，已入房的组并行保活。一组失败会输出该组的错误，其他组继续。默认无限期运行，`--duration` 单位为秒。使用 `--interval` 调整双端核对间隔，默认 30 秒，范围 10 到 120 秒。需要在本机查看房号时加 `--show-room`。

按行输出 JSON，默认只显示别名、状态和经过的秒数。程序不保存登录响应或会话文件。需要留存日志时使用私有的 `~/workspace/runs/seer-trace/` 实验目录。

| 事件 | 已核实的状态 |
| --- | --- |
| `online` | 该账号已登录并能查询房间，未占用已有房间。 |
| `paired` | 双方房号相同，房主和客号身份正确，互认对方，规则、加入方式和未准备状态符合预期。 |
| `heartbeat` | 两个独立连接再次返回一致的座位信息。各连接还持续响应服务端时间同步。 |
| `released` | 指定账号的房间状态已清空。正常顺序是客号退出，再由房主关房。 |
| `closed` / `stopped` | 正常到期或收到中断。强制结束进程或断网可能无法确认退房。 |
| `error` | 该组停止。检查是否在别处登录、需要验证、服务维护、其他人进房或设置已变化。 |

遇到登录拒绝、超时、断线、未知对手、提前准备或房号改变会停止该组。不会自动重试密码或重新加入陌生房间。通过官方客户端确认账号状态，解决原因后重新运行。按一次 Ctrl+C 或发送 SIGTERM 时会尝试按原房号有序退出，等清理完成再启动下一批。正常到期返回 0，组失败返回 1，配置错误返回 2，中断返回 130。

## 后续实验接口

```python
import asyncio
from pathlib import Path

from seertrace.accounts import inventory, select
from seertrace.rooms import open_room


async def experiment():
    accounts, _ = inventory(Path(".env"))
    pair, = select(accounts, ["ALPHA:BETA"])
    async with open_room(pair) as room:
        await room.verify()
        await room.hold(duration=120, interval=30)


asyncio.run(experiment())
```

`room.host` 和 `room.guest` 是两个独立会话。读取 `await session.seat()` 得到该端的房间视图，含私有对手标识。每个会话同时只支持一个请求。退出上下文会尝试清理两侧。保活事件不能作为战斗轨迹、操作确认或回放证据。实服 P0/P1 另有[双号自动对打命令](duel.md)。人工复核使用[双视角试验流程](trials.md)。

## 验证范围

在 WSL2 使用两个获准测试的大陆服账号。第一轮同房 150 秒，观察到两端时间同步。第二轮交换房主，运行上面的 360 秒命令，12 次双端复查均通过，最后一次读数为 360.1 秒。两轮均确认客号退出、房主关房后双方房间状态已清空。两轮日志仅保留在本机。

多组并行、登录失败隔离、陌生对手、异常断线和中断清理使用内存模拟服务测试。未测试其他区服或长期跨维护保活。使用下列命令运行离线测试，不会读取真实账号或登录。

```bash
TMPDIR="$HOME/workspace/scratch" python3 -B -m unittest discover -s tests -p test_accounts.py
TMPDIR="$HOME/workspace/scratch" python3 -B -m unittest discover -s tests -p test_rooms.py
```
