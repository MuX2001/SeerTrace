<h1 align="center">SeerTrace</h1>

<p align="center">
  <strong>A command-line toolkit for Seer replays and two-account trials</strong>
</p>

<p align="center">
  <a href="README.md">简体中文</a> · <strong>English</strong> &nbsp;|&nbsp;
  <a href="#quick-start">Quick start</a> ·
  <a href="#parse-your-replays">Local replays</a> ·
  <a href="docs/usage.en.md">Usage guide</a> ·
  <a href="SPEC.md">Data format</a>
</p>

SeerTrace collects battle replays from your local cache or an authorized account’s history and exports **CSV and JSONL**. Filter switches, moves, and damage in a spreadsheet, or write a script to track each creature’s HP, PP, and status effects over time.

In two-account trials, compare both players’ inputs with the replay. In [one switch-in experiment](docs/duel-batch.md#梅赫维特换入), the player only requested a switch. The replay showed the incoming creature automatically using its first skill.

Use [SeerJAX](https://github.com/MuX2001/SeerJAX) to simulate 6v6 battles offline on the GPU.

[![SeerTrace architecture showing how account history and the local Unity cache feed an offline replay parser, and how replay events line up with both players’ trial logs](SeerTrace-Architecture.svg)](SeerTrace-Architecture.svg)

## Quick start

Use **Python 3.11+** and Git on Linux or WSL2. The offline parser runs directly from the checkout with just the Python standard library.

```bash
git clone https://github.com/MuX2001/SeerTrace.git "$HOME/workspace/projects/seer-trace"
cd "$HOME/workspace/projects/seer-trace"
python3 -B -m seertrace ingest notes examples/fixture-notes.json | python3 -m json.tool
```

This reads a [fictional battle report](examples/fixture-notes.json) without a game client or account. Look at `turns[0].events`. The player selected skill 11 (`intent`) and used it (`action`). The opponent took zero damage (`hit`).

[Archive and verify the example](docs/usage.en.md#offline-example) · [Install in a virtual environment](docs/usage.en.md#optional-virtual-environment)

## Parse your replays

In the Windows client, open **头像 → 对战记录 → 回放** (Profile → Battle history → Replay). Once playback finishes, run this command in WSL2 to find the local cache automatically.

```bash
python3 -B -m seertrace collect
```

If you already have a copy of the cache, pass the path to `record` or one of its dated subdirectories.

```bash
python3 -B -m seertrace collect /path/to/record
```

`collect` archives every replay in the selected directory and leaves the cache untouched. Open **`review.csv`** in the returned `output` directory. Each turn has one row per side. Filter by `match` and `round` to compare both players’ skills and remaining HP.

- Read `trajectories.jsonl` for batch analysis or open `matches/` for individual matches.
- If the turn count looks wrong, check `summary.json`, then look in `cache-index.jsonl` for missing end markers or parser errors.

[Import one match](docs/unity.md#repeatable-commands) · [Compare collections](docs/unity.md#check-for-changes) · [Troubleshooting](docs/usage.en.md#troubleshooting)

## More ways to use SeerTrace

- **[Build a replay library](docs/usage.en.md#account-history)** without opening the game client. Merge multiple accounts’ histories into one trace per match while keeping each account’s perspective.
- **[Export battle reports in Chinese](docs/report.md)** as SVG or PNG. Browse a library or select turns from a private trial. Reports require a local game catalog and the corresponding archives.
- **[Plan two-account trials](docs/usage.en.md#two-account-experiments)** with the [sample plan](examples/private-plan.json). Generate instructions for each player, swap room creators, and repeat the match to compare move order.
- **[Check a simulator](docs/unity.md#calibration)** by comparing the recorded battle states in `calibration/` with predictions from SeerJAX.

SeerTrace is an unofficial tool. Use only accounts and data you have permission to access. Read the [account setup and risks](docs/usage.en.md#online-setup) before going online. Keep credentials, raw replays, and private logs local.

## Development and feedback

```bash
python3 -B -m seertrace --help
python3 -B -m unittest discover -s tests
```

When [reporting an issue](https://github.com/MuX2001/SeerTrace/issues), include your Python version, the command you ran, and a minimal example with identifying details removed. For implementation details, start with the [architecture](SPEC.md#architecture) and [trace format](SPEC.md#trajectory-v1).

## License

The original code, documentation, and examples are available for noncommercial use under [PolyForm Noncommercial 1.0.0](LICENSE). Third-party code, game assets, and battle data belong to their respective rights holders.
