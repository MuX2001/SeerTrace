# Supervised replay downloads

This optional WSL helper operates an already signed-in Windows Seer client. The client loads its own replay data. The helper reads the game window, moves the system mouse and inspects new files in the current Windows user's replay folder. No login flow, account selection, network protocol, game modification, public queue or battle automation is included.

**Account risk.** [Taomee's service terms](https://www.61.com/about/service.html) restrict third-party login and simulated input, including in sections 4.1.3–4.1.4. The helper uses simulated mouse input. It has no endorsement from Taomee. The [offline collector](unity.md) can be used independently.

## Run

1. In the official Windows client, sign in with the intended account and open **头像 → 对战记录**. Select **所有** for the combined list. The helper never changes the filter. Ensure one visible `NewSeer/Seer.exe` window with a **1600×900 client area**. The title bar and border are excluded from this measurement.
2. From the project root in WSL, inspect the controls. The default mode sends no input. `visible_rows` counts fully detected pairs of buttons in the current view.

   ```bash
   python3 -B -m seertrace.playback
   ```

3. Choose one command below. Put the history window in front within 30 seconds and let the mouse and keyboard rest. Keep the display unlocked and the game unobstructed. Both active modes use the mouse. **Switch windows to stop**. The helper also checks for keyboard or mouse activity between actions. Supervise the run because the screen can change between the last check and a click.

   ```bash
   # Traverse the list and count rows only
   python3 -B -m seertrace.playback --scan

   # Open every reachable row, then archive and parse the local cache
   python3 -B -m seertrace.playback --execute

   # Restrict the playback requests and compare with a previous collection
   python3 -B -m seertrace.playback --execute --first 11 --last 20 --since "$previous_run"

   # Resume from an interrupted playback directory at the same scroll position
   python3 -B -m seertrace.playback --execute --resume "$interrupted_run"
   ```

Row numbers start at 1 at the top and are inclusive. A range limits the clicks. The helper still checks the list from top to bottom and collects the entire local cache. A row number can change if a match arrives, a filter changes or a record expires. Recheck the list before resuming. The normal run leaves the list at the bottom.

`--resume` starts from the current screen when the last two requested timestamps from the interrupted pass are still visible and match exactly. It retries the last unfinished row. Use `--first` to advance beyond it if the download finished during the interruption. If the two timestamps cannot be located unambiguously, rerun with only `--first` to count from the top. `--since` takes a collection directory. `--resume` takes a playback directory with `rows.jsonl`.

## What the helper checks

- It recognizes the menu, filter, adjacent **详情** and **回放** icons and list spacing. It uses the date/time text as an image signature to check that adjacent scrolls overlap. A repeated signature, missed row or missing overlap stops the scan. The signature cannot establish the identity of a battle.
- It checks the same foreground window and a fresh view before each input. It scrolls by dragging the date column. It selects only complete replay buttons in the measured layout. An operator intervention can interrupt a run, and no login prompt or arbitrary dialog is accepted.
- After selecting **回放**, the helper can click **跳过BP** once when the control is recognized on consecutive frames. It waits for the client to return to the list or show the playback toolbar. The toolbar check includes round controls, speed, report and exit icons. The helper uses the exit arrow only on this screen. It waits for the same list position before continuing.
- A draft and opening can arrive before round data. The helper polls the dated folders for new parts. For a growing group it waits for a quiet interval, parses the files and checks for an end marker. It gives incomplete or unsupported groups additional time. If there is no growth it waits six seconds on the list or replay viewer. These waits are estimates. A slow download can outlast them.
- If the list reappears without a watchable battle, **let it stay open**. We observed additional round files arrive after this transition. The display and the file count can disagree. A stall, lost focus or unknown prompt stops the run. A supported replay may still be unavailable on another client version.

## Evidence and recovery

The first printed directory under `~/workspace/runs/seer-trace/` contains `rows.jsonl`. Each row entry records a timestamp, a digest of the measured date/time strip and whether playback was requested. The request entry precedes the click. A missing result means the attempt was interrupted. No screenshot is saved. A scan has no playback results.

| Result | What it establishes |
| --- | --- |
| `with_marker` | One group gained files and passed the reader's end-marker and round-count checks. |
| `partial` | New files formed a readable prefix without a closing marker. |
| `unparsed` | New files arrived and this reader could not validate their layout. |
| `no_new_files` | No new filenames appeared in the observation window. Possible causes include a cache hit, unavailable replay or delayed download. |

The `group` value for new files is a temporal association with a UI action. A separate collection checks the full cache by content hash, including same-name rewrites. Its `summary.json` is authoritative for **local file coverage** under that reader. Keep both reports. A matching number of rows and local groups alone cannot establish a one-to-one mapping or server retention.

If interrupted, wait for file writes to settle and run `python3 -B -m seertrace collect` to archive the current state. Use `--first` for the next playback pass after checking the list. No existing archive is replaced. A subsequent reader may resolve an earlier `unparsed` result. Rebuild from the retained index as described in the [Unity guide](unity.md#repeatable-commands).

## Measured trial

A combined-list scan counted 20 rows. The signed-in client supplied 744 files in 20 groups after the initial tests and interrupted and resumed passes. The [original 221 files](unity.md#measured-coverage) retained identical hashes. The additional 523 files included eleven new groups and extensions to three older ones. The 12-, 9- and 23-round prefixes became 46, 34 and 43 rounds. Some older entries returned to history and continued writing round files. An on-screen video was unnecessary for those downloads. The observation does not establish which UI event triggers a transfer.

| [Cache directory](unity.md#measured-coverage) | Groups | Round counts |
| --- | ---: | --- |
| A | 2 | 34, 46 |
| B | 7 | 14, 26, 29, 30, 40, 43, 46 |
| C | 7 | 10, 37, 43, 47, 49, 49, 49 |
| D | 4 | 12, 23, 25, 32 |

Across 20 distinct opening file hashes, all 684 settlement numbers and closing counts passed validation. Two closing records had an unassigned participant. The full archive reproduced the trajectory stream byte for byte. Both projection variants for each match passed the optional sibling reader. All 155 distinct decimal account and ready-roster instance numbers checked were absent from the trajectories, CSV and default projections. Keep these files private. Detailed lineups can still identify matches.

The initial pilot, partial passes, user intervention and repeated openings mean the result is a local inventory across several attempts. No evidence identifies older records outside the displayed list.

In a separate check with Seer unfocused, Windows accepted a targeted wheel message and a mouse move, press and release directed at a verified replay control. The history view stayed unchanged and no replay opened during the observation period. This establishes a negative result for that test alone. No background mode, session extraction or direct server access is implemented.
