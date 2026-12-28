# SeerTrace tasks

Status on 2026-12-29. A check covers only the stated inputs and scope. The [capability report](PLAN.md#replay-capabilities-on-2026-12-29) records GUI automation and offline parsing as verified on the tested setup. [Headless acquisition](docs/history.md) retrieved 20 complete uncached replays. Keep the desktop workflow available for independent checks.

## P0 · Start in parallel

| Work | Start with | Depends on |
| --- | --- | --- |
| [Resource audit](#two-account-resource-audit) | Review the private coverage tables and candidate pairs | Both snapshots reconciled. Client display and trial eligibility checks remain open. |
| [Controlled trials](#c1--private-free-room-pilot) | Verify live fields and prepare further controls | Two owned accounts and minimal verified builds for live play. No full inventory, A1, A2 or headless access required. |
| [Headless Replay Acquisition](#headless-replay-acquisition) | H1 listing and H2 replay checks | Both worked on two accounts. Independent on-screen field checks remain open. |
| [Field review](#a1-and-a2--field-review) | A1 historical controls alongside C1 | A2 starts per linked case. Add private cases when available. |

### Two-account resource audit

- [x] **R0** Check [pinned public data and rule joins](PLAN.md#two-account-resource-audit) offline. Confirm the scope of the 19-species subset, identify unsupported skills and argument mismatches, and distinguish modeled soulmarks from supported ones.
- [x] **R1 acquisition** Reconcile two [private inventory snapshots](docs/resources.md), 5,738 details and 23 bag slots. Verify exact reconstruction and interrupted acquisition. Test duplicates, cross-account instance collisions, missing builds and partial input.
- [ ] **R1 display** Compare samples from both accounts against the official UI. Resolve outstanding short mark references, unassigned effects and client build. Unlocked alternatives remain unknown.
- [x] **R2** Compare equipped skills, ordered effects, arguments and soulmarks against the pinned public data and Fight Lab. Report shared and exclusive coverage, width conflicts, missing mappings and rule limitations separately.
- [x] **R3 screening** Screen both directions and draft five single-factor comparisons in the [trial plan format](examples/private-plan.json). Account exclusivity does not establish server-wide rarity.
- [ ] **R3 readiness** Independently verify actual setups, rules, resources and controls before freezing any trial. None of the five drafts can run with the current lineups.

### C1 · Private free-room pilot

- [x] **Delivery to SeerJAX** — [92 scheduled matches and 26 controls](docs/duel-followup.md) verified and handed off. K1/K5 were skipped under the original same-build requirement. J2 needs segment-level evidence.

- [x] **SeerJAX HP** — [Ten H windows](docs/seerjax-hp.md) received and checked in SeerJAX. Keep the full mixed batch restoration and replay audit separate.
- [x] **SeerJAX HP replication** — [Four Z0 games](docs/duel-batch.md#零伤与不攻击) produced 346 / 418 on T2. Z0 game 4 T3 separates the three zero-damage hypotheses. The five requested historical samples have paired logs and replays only. UI text remains unknown.
- [x] **SeerJAX handoff review** — Check all 25 groups against the private snapshots. All need lineup changes and 11 have additional conditions. [Offline rehearsal](docs/probes.md) adds seven draft controls and reproduces 352 short simulated sequences in 11 groups.
- [x] **SeerJAX live trials** — [Complete eight private P0/P1 matches](docs/duel.md), four per condition. Recover from interrupted attempts without counting them. Confirm both original bags byte for byte.
- [x] **Next trials** — [O0/O1, V0/V1/V2 and K3/K4](docs/duel-batch.md) completed with four trials each. K0/K2 provide manual controls. Both views and the replays agree. K1/K5 still require the alternative soul with the same individual and build.

- [x] Verify [headless room setup](docs/rooms.md) on two authorized CN accounts. Check the assigned number, roles, reciprocal peers, rule settings, time sync and repeated seat readings. Keep the guest unready. Exercise independent concurrent pairs with synthetic accounts.
- [x] **C1 automated pilot** — Verify separate submissions, responses, execution, replacement and normal reset with both room creators. Eight finished matches and 109 rounds. Keep the three interrupted fragments outside the sample.
- [x] **C1a observed scope** — Test the headless P0/P1 runner in two batches of five and three. Reproduce all 218 skill requests and 16 replacements from both journals offline.
- [x] **C1b observed scope** — Link all eight mode 6 history records to both live sessions. Compare 125 replay parts, both private rosters, 109 settlements, 133 phase messages and all replacement and end events.
- [ ] **Supervised comparison** — Verify the [manual pilot](docs/trials.md) displays, voluntary switching, interruption and cancellation. Resolve the individual sources of HP changes and UI meanings of damage fields. Official support and other modes remain unverified.

### Headless Replay Acquisition

- [x] **H0** Review the [six references](docs/audit.md) and [classify the access paths](PLAN.md#headless-replay-acquisition). Sequ has history metadata code. The reviewed material supplies no verified headless full replay.
- [x] **H1 acquisition** Read and archive the combined listing on each of two authorized CN accounts. Verify ownership, 20 rows each, exact byte consumption and a repeated query on one account. No pagination or retention guarantee observed.
- [ ] **H1 comparison** Check the same account’s list, filters, times, mode, drafts and turn counts against the independent UI.
- [x] **H2 acquisition** Retrieve 20 groups absent from the local cache via current H1 references, with no GUI activity. Bind both participants, mode and ordered draft slots. Verify 532 rounds, 20 endings, 592 files, offline reconstruction and a second pass with full reuse.
- [x] **H2 file comparison** Verify all 744 individual parts in ALPHA’s 20 headlessly acquired matches against the independent desktop archive. All hashes and part assignments agree.
- [x] **Combined library** [Consolidate verified histories](docs/history.md#多账号合并和去重) from three queries. Count 40 unique replays, 1,216 rounds and 20 repeated account rows. Test overlapping account views, conflicting results and modified parts with synthetic data.
- [ ] **H2 display comparison** Independently check displayed totals and draft fields against the linked replays.

For each investigation, report either a reproducible test or the missing access, payload or validation step. Keep any blocked capability marked unverified.

### A1 and A2 · Field review

- [x] Check all 20 trajectory digests against the sibling split. Select [development cases](PLAN.md#a1-and-a2--verify-unity-replay-fields) from 16 groups (554 rounds) and exclude four reserved groups from field research.
- [ ] **A1** Align replay UI and native groups by build, mode, time, draft where present, opening, slots and turns. For C1, attach the plan and both live views by verified alias. Preserve uncertain matches separately.
- [ ] **A2** For linked C1 replays, compare frozen builds, planned actions, confirmed selections and observed execution separately. In the historical development set, review all seven blocks with positive skill ID and zero attack count. Sample the 347 differing damage blocks and 76 zero-cap blocks across both layouts. Check closing changes and zero terminal actors. Count conflicts and unreadable cases. Return disputed fields to C1 and replicate findings on different matches.

## Conditional and later work

- [ ] **B1** Test seeking, restart and retention if needed to resolve a missing or partial control. Keep the successful prefix extension and resume tests as baseline.
- [ ] **B2** Extend UI-to-group matching and mode-filter comparisons beyond A1 when required for coverage. Report visible, accessible, selected, retained and parsed counts separately. H1 and H2 own the remote access investigation.
- [ ] **C2** Validate real third-party exports against their original displays when available. Keep live logs, replay views and simulations separate.
- [ ] Add a new reader profile only for an archived unsupported example with byte-boundary checks and an independent screen comparison.
- [ ] **P1** Once C1 is repeatable and a setup is verified, register and run [single-factor studies](PLAN.md#priority-1--identify-mechanics). Require A2 for the replay fields used. Track opportunities, missingness, uncertainty and version changes.
- [ ] **P2** Freeze aliases, whole-match splits and input digests before inspecting new evaluation outcomes. Compare a supported real configuration with the pinned downstream simulator using adjudicated observations. Report coverage, unknown draws, earliest differences and resynchronization separately.

## Implemented and exercised

- [x] Inspect all six supplied repositories and the sibling specification and calibration reader. Record source revisions, evidence limitations and license observations in the [audit](docs/audit.md).
- [x] Define the [v1 trajectory](SPEC.md), source manifests, event references, confidence labels and split checks.
- [x] Locate the Unity record cache during authorized playback. Discover groups, handle stable reads, archive exact bytes, compare snapshots and reconstruct offline from retained indexes.
- [x] Parse both observed six-per-side layouts, opening, draft, phase readings, item, change, paired settlement and optional closing record. Preserve unsupported groups with diagnostics. Produce CSV, per-match JSON and JSON Lines.
- [x] Rebuild 221 files in nine groups into 197 round records. Check draft slots, active identities, phase agreement, marker counts, redaction and two independent collections. See [coverage and reproduction commands](docs/unity.md#measured-coverage).
- [x] Import the supplied eight-turn field transcription and 3,519 sparse preview positions. Check conditional HP possibilities with integer enumeration. Keep candidates separate.
- [x] Validate state-only and tentative native projections against the sibling reader for all nine groups. Confirm a one-field negative control on the transcription.
- [x] Implement per-side trial scheduling, notes ingestion and paired order estimates. Exercise missing and disagreeing views with synthetic tests. The [live runner](docs/duel.md) separately retains digital selections and responses.
- [x] Implement offline Sequ metadata and DeepSee-R final-report adapters from source descriptions. Only contract fixtures have been tested.
- [x] Test [supervised playback](docs/playback.md) with an existing signed-in Windows session. Recognize history, scroll with overlap, open individual replays, skip the draft, wait for files and exit the viewer. Count 20 rows in the combined list.
- [x] Reopen the three prefixes and compare the archived content hashes. The 12-, 9- and 23-round prefixes extended to 46, 34 and 43 rounds respectively. All earlier fragments matched. A repeated opening of a cached record added no new filenames.
- [x] Verify two separate 49-round records with a zero in the terminal participant field. Preserve the zero without assigning a winner.
- [x] Resume interrupted playback. Archive 744 files, parse 684 rounds from 20 groups, confirm every end count and reproduce the trajectory stream byte for byte. Test both downstream projections for each group. See the [measured trial](docs/playback.md#measured-trial).
