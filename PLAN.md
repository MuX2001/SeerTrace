# SeerTrace research plan

## Priority 0 · Three parallel feasibility studies

Start the **two-account resource audit**, **C1 private free-room pilot** and **Headless Replay Acquisition** together. The first milestone is a decision on each capability with evidence, scope and any blocker. See [open tasks and dependencies](TASKS.md) for the work that can start now.

- Start C1 with one manually verified team per account. Use the broader inventory audit to select later experiments.
- A1 and A2 can use historical development matches immediately. Each identifiable private replay adds an independent test as soon as its live reports are available.
- Headless history and replay access have separate acceptance tests. Neither gates the account audit, private trials or field review.

### Replay capabilities on 2026-12-29

Retain the [Unity desktop workflow](docs/playback.md) as the reference implementation and an independent comparison channel. Reuse the [offline reader and archive](docs/unity.md) for supported bytes from any authorized source. Limit GUI work to specific validation needs and regressions.

| Capability | Verification status | Evidence and limits |
| --- | --- | --- |
| GUI automation | **Verified under supervision** | One signed-in Windows client, foreground only. The [measured trial](docs/playback.md#measured-trial) counted 20 combined-list rows, opened records and resumed after interruption. An unfocused input test failed to open a replay. Files can still arrive after returning to the list. |
| Local cache parsing offline | **Verified on two six-per-side layouts** | 744 files in 20 groups, 684 rounds, 20 matching end counts. Rebuilding from the retained index reproduced the stream byte for byte. Row-to-group identity, server coverage and field semantics remain open. |
| Headless history query (H1) | **Verified for two CN accounts** | [Headless collection](docs/history.md) read 20 rows per account. A repeated listing on BETA matched. No paging was observed. Older record availability and independent screen comparison remain open. |
| Headless full replay acquisition (H2) | **Verified on 40 distinct groups** | All 744 ALPHA parts matched the independent desktop archive. BETA supplied 592 parts in 20 previously uncached groups. The [merged library](docs/history.md#多账号合并和去重) rebuilt 1,216 rounds. Independent on-screen field review remains open. |

### Two-account resource audit

**Measured coverage.** The [two-account audit](docs/resources.md) reconciled 5,738 individual details against position lists, bags and both profile counts. The observed union includes 2,718 species, 5,976 equipped skill IDs and 1,213 strictly matched species–soulmark pairs. Five controlled comparisons are drafted. All require a lineup change and client verification. No build was changed or trial run during the audit.

**R0 · Offline checks available for R2.** These are public-data counts. Snapshot references are SHA-256 prefixes under `~/workspace/data/seer-jax/`.

| Inputs | Result | Consequence |
| --- | --- | --- |
| Catalog `0f4a5a0b` and public rules `b13ba045` | All 27,234 distinct skill IDs from 4,967 catalog entries resolved. The snapshot flags 72 unsupported skills. Another 109 have effect argument counts that disagree with the declared widths. | Preserve affected skills and flag them for review. A valid argument count alone cannot confirm a rule. |
| Soulmark descriptions `1e5ac2d6` and Fight Lab | All 2,285 distinct catalog species–soulmark pairs resolved to descriptions. Matching species and `effectIcon` number found 148 in Fight Lab's `supported` list and 391 in `model`. | Keep the other 1,746 pairs unclassified until checked. |
| Configured effects `27a6aaf0` | This subset covers 19 species. | Include pets outside this subset in both audits. |

**R1 · Establish actual ownership and configuration.** Import a separate versioned snapshot for each owned account from a supported export or owner transcription. Check the [client's lineup code](https://www.taptap.cn/moment/697512825978882166) for usable fields. [PySeer](https://github.com/ubreakifix0925/PySeer/blob/be7e736b478a1c1d1afc60b0d45ce71e4defcf3e/docs/PySeer.md) distinguishes active, reserve and stored pets. [Suffocat](docs/audit.md#suffocat) (`internal/protocol/schema/pet.go`) illustrates how little a storage row may say about a build. Reconcile each source with the account display. Mark missing containers, pages and fields explicitly. A lineup or replay covers only the participating pets.

- Key by account alias and local instance ID. Keep duplicate species, forms, source digest, observation time, region and build. Record the evidence for each correction. Keep unknown, absent and observed zero distinct.
- Capture species and type, level, nature, individual and training values, effective PvP stats, HP, skill slots including fifth skill and PP, active soulmark (魂印), trait, resistance, marks, gems and other equipment. Include team order, suit, title, items and rule modifiers. Separate current, unlocked and catalog-only options.
- Keep private originals under `~/workspace/data/seer-trace/` and derived reports under `~/workspace/runs/seer-trace/`. Keep credentials and session material out of both. Use pinned public data locally without sending account contents to a catalog service.

**R2 · Map effects and identify gaps.** Reuse [SeerAPI](https://github.com/SeerAPI/seerapi) data via the SeerJAX catalog (`seer-jax/docs/roster.md`) and snapshot lock (`seer-jax/config/effects.lock.json`). Read the versioned files directly. Join equipped skill IDs to ordered effect IDs and arguments, and active soulmark variants to species and mark IDs. Check [Fight Lab skill limitations](https://github.com/delightedMaster/seer-fight-lab/blob/8b8b9b43446cecbf4f7f30568ac2ca657e1c08c3/docs/skill-limitations.json) and [soulmark rules](https://github.com/delightedMaster/seer-fight-lab/blob/8b8b9b43446cecbf4f7f30568ac2ca657e1c08c3/docs/soul-coverage.json) at the [audited revision](docs/audit.md). Keep rule support, assumptions, missing mappings and empirical observations separate.

**R3 · Select experiments.** Report per-account counts, overlap, union and unique contributions for effects, parameter variants and soulmarks. State denominators and unresolved entries. Search both attacker/target assignments for a usable trigger, a control and an observable difference. One account has many rarely used pets (冷门精灵). Prioritize the extra experiments they enable, especially isolated triggers and disputed rules.

For example, if a pet can inflict a single short status, hold both builds fixed and change only the turn of application. Compare the status at settlement and next selection to locate its first decrement. Give each candidate two legal builds, scripts, one changed variable, expected distinguishing readings and missing prerequisites. Label it ready, requiring reconfiguration or blocked.

### C1 · Private free-room pilot

**Room setup verified.** The separate [headless room check](docs/rooms.md) seated two authorized CN accounts in both orientations. Both views confirmed the same room and reciprocal participants for 150 seconds and 360 seconds respectively. The sessions ended before ready or battle. The [automated P0/P1 pilot](docs/duel.md) subsequently completed eight private matches, 109 rounds and 16 replacements. Both participants’ history entries and all paired live settlements matched the corresponding private replays. The supervised screen comparison below remains open.

The [offline rehearsal](docs/probes.md) checks the 25-group queue, proposes seven additional controls and tests short scripts with Fight Lab. Use the [P0/P1 schedule](docs/seerjax-pilot.md) for replication. Keep visible attack damage, recovery, additional damage and final HP separate.

Use [numbered rooms](https://www.taptap.cn/moment/687695354128236754) and the [community description of friend controls](https://wiki.biligame.com/seer/巅峰圣战) as leads. Verify the actual build, region, traditional free mode (自由模式), private access, two seats and rule overrides in the official clients. Both accounts must be user-owned and separately signed in. Stop on an unknown participant, an open queue or a rule mismatch. Record the reason.

1. Freeze both verified builds, initial resources, rules and intended actions **before** play. Use the existing [private plan and separate cards](docs/trials.md) with a plan digest and trial number. Each side receives only its own instructions and acts from its own view. Try distinguishable low-impact skills, then a voluntary switch in a multi-pet room. Repeat with the room creator reversed and the same builds and script.
2. Save two independent `private_live` reports. Record confirmed selections (`intent`), observed actions, nonexecution, forced replacements, deviations, PP, HP windows and final report separately. A card supports a prediction about input. Only a confirmed selection establishes intent, and execution needs its own observation. Record gaps and disagreements before comparing screens or decoding a replay.
3. Check each account's history, replay screen and cache independently. Report seating, independent decisions, repeatability, paired recording and replay availability separately. A missing private replay still permits live studies. Archive unfamiliar layouts as unparsed. The current reader supports the measured three- and six-slot layouts.

Proceed to repeat studies when both sides can reproduce the agreed settings, choose independently and reconcile their reports after reversing the room creator. Log missing views and deviations. If private seating fails, stop live trials and continue offline work.

**Programmatic control has a limited measured scope.** The [dedicated runner](docs/duel.md) supports the verified P0/P1 setups. Preserve the room-only command’s stop on ready. For new trials, test voluntary switching, timeout, cancellation and recovery separately. The [reference review](docs/audit.md) and the measured pilot do not establish official support.

### Headless Replay Acquisition

The [replay announcement](https://www.taptap.cn/moment/733374714159826778) documents the in-client entry point. In the [six-project audit](docs/audit.md), Sequ's own [history controller](docs/audit.md#sequ) returns `data.recordList` with metadata including `videoName`, mode and turn count. Its service route has no verified link to a replay payload. PySeer, Suffocat and Sequ contain replay command names. DeepSee-R exports local battle reports, AstraSeer reads visible reports and Fight Lab replays simulation or captured data. Record the supported provider, access scope, inputs, returned data and missing evidence for each candidate. Keep authentication with the owner.

- **H1 · Query history.** Require a supported, GUI-independent read of an owned account's history. Retain a real response privately, record filters, paging and retention limits, and compare mode, time, draft and turn count against an independently viewed list. Exercise empty, duplicate and error cases. A saved response can validate an adapter by itself. Only the actual query establishes access. Keep `seertrace.history/v1` separate from trajectories.
- **H2 · Acquire a complete replay.** Independently look for a supported replay export or fetch by authorized match reference. Start from a known reference if available. H1 is needed only if the provider requires its output. Use a match absent from the local cache, with no GUI selection or playback during acquisition. Archive the original payload, verify identity, opening, draft where applicable, contiguous rounds, displayed total and ending, and reproduce offline. Compare with an independent GUI selection afterwards, including part hashes when formats agree. Record partial, unavailable and unsupported results separately.
- Only use a reference returned for the authorized session. Require a validated binding to the downloaded opening, draft and round count. The [measured history run](docs/history.md) establishes retrieval on the tested build. New modes and server history limits still need evidence.

### A1 and A2 · Verify Unity Replay fields

**A1 · Link views.** For private trials, compare the frozen setup and script, both live reports, the replay UI (`unity_replay_view`) and native events (`unity_replay`). Record a match alias, trial number, orientation and slot mapping only after checking build, mode, time, lineups, opening and turn count. Keep room creator, local account and native roster order distinct. Reject ambiguous joins. Preserve [source views](SPEC.md#trajectory-v1) separately and count each match once.

For historical controls, transcribe the visible report, banners, HP at impact, settlement and next selection, and result before reading decoded values. Recheck disputed readings independently.

The SeerJAX split (`seer-jax/seerjax/trace_split.py`) in `~/workspace/data/seer-jax/replay-split-v1.json` assigns 16 groups to development and four to reserve. The native batch stays `unsplit`. Leave reserved matches out of field review. The letters below refer to the [anonymized cache directories](docs/unity.md#measured-coverage). Round numbers are provisional.

| Directory, rounds | Inspect | Reason |
| --- | --- | --- |
| A, 46 | 2, 6, 27 and close | Equal and unequal priority, damage, zero attack count, final change |
| B, 40 | 18, 22, 30 | Three positive skill IDs with zero attack count |
| C, 37 | 5, 10, 25 | Zero HP cap, zero attack count, item |
| C, three 49-round groups | 30 and close | Disambiguate by opening and draft. Check the two zero terminal actors against visible results. |
| D, 23 | 2, 4, 9, 13 | Other layout, change, item, zero attack count, equal priority |
| D, 25 | 25 and close | Two changes preceding the end marker |

**A2 · Adjudicate each field as soon as A1 links a case.** Compare slot, stats, skill and PP to verified builds, block order to visible executions, and change records to voluntary or forced switches. Check `hurt` and `real_hurt` against on-hit loss and displayed numbers, separating shields, overkill, healing and later damage. Compare statuses, durations and sparse stages at the same phase. Require a visible result before interpreting the terminal actor. Retain blocked, skipped, absent and censored choices separately.

Tabulate agreements, contradictions and unreadable cases by layout, mode, field and evidence source. Feed disputes back into R3 and C1 as single-variable tests. Accept a mapping only within its tested scope after replication on another match with no unexplained contradictions. Leave unresolved values raw. Simulator agreement cannot adjudicate a field.

## Priority 1 · Identify mechanics

Start each study once C1 is repeatable and the relevant pair of builds is verified. Use live observations directly where sufficient. Require A2 only for interpretations that rely on replay fields.

1. **Damage.** Hold level, attacker, defender, type, skill, status, equipment and mode fixed. Vary a single known stat across adjacent values near candidate rounding thresholds. Log noncritical hits, misses, critical hits and interventions separately. For each candidate formula enumerate possible integer results under documented random ranges and alternative rounding points. Reject a candidate only on a comparable reading outside every feasible result. Record non-identifiability.
2. **Order and effects.** Begin with clear speed differences, swap sides, then equalize speed and vary priority separately. Check expiry and replacement around a single effect before combining effects. Keep a partial order when two sources disagree on chronology. Do not infer engine order from animation timing alone.
3. **Randomness.** Prespecify the eligible opportunity, target precision, stopping rule and exclusions. Use one preselected exposure per independent trial for the initial paired order estimate. Roughly 385 eligible independent observations per stratum give an approximate 95% half-width of five percentage points near one half. This is a planning estimate. Use match-level resampling or an appropriate clustered model for repeated exposures. Report dropout and sensitivity to informative censoring.

## Priority 2 · Differential evaluation

Freeze reader, mappings, match aliases, splits, simulator revisions, rule parameters and input digests before evaluation. Reserve new whole matches across all views. For each supported configuration, compare observable fields before any synchronization, report the earliest divergent decision and retain competing explanations. Run continuous and resynchronized tests separately. Count unsupported configurations, coverage and feasible-set violations by patch and mode. Publish only approved aggregates. Reconsider parallel ingestion and storage layout once throughput, retention and data size are measured.
