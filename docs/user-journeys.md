# User journeys: what user testing found

## What was tested, and how

- **When:** the walks ran on 2026-12-15. Judging and fix reviews continued into 2026-12-16.
- **What:** this repository's docs: the README and the `DOCS.md` of both add-ons, plus the CashPilotClub server pages they link to. The original walk read `main` at `2cf8629`. The re-walk read `tau/fix-addons-docs` at `33a4e8e`, served through a local proxy at the same addresses.
- **Who walked:** a blinded agent walker with only the public docs. It had a persona, a goal per journey and a budget of 40 actions per journey.
- **Where:** headless Chromium. This was a reading-only walk: no Home Assistant OS machine and no add-on install. The other walks in this run used a throwaway Home Assistant and CashPilotClub server in local containers; those results are in the `cashpilot-ha` repo's `docs/user-journeys.md`.
- **Scoring:** an independent scorer graded each walk from the transcript and screenshots only. An independent verifier reproduced each finding from the public pages. A judge compared the re-walk with the original.

**How to read the outcomes.** Every journey ended "done with help". That cap came from the walker's method, not from the docs blocking it. The walker clicked links it had not seen in a screenshot, and it guessed two section anchors. The findings below say where the docs themselves got in the way.

## Surfaces and personas

- **W10, advanced Home Assistant OS owner:** owns a Home Assistant Green with a Zigbee USB radio. Wants CashPilotClub and its earners on the same box, with no separate Docker host. Reads every promise before changing anything. Reading only, desktop browser and shell.

## Journeys

H = done with help. Actions are the walker's actions in the journey. Time is from the start of the journey to the first useful result.

| Journey | Persona | Walk | Outcome | Actions | Time to first useful result | Date | Commit |
|---|---|---|---|---|---|---|---|
| J1 Get the add-on onto the box and sign in | W10 | original | H | ~22 | 14 s | 2026-12-15 | `2cf8629` |
| J1 Get the add-on onto the box and sign in | W10 | re-walk | H | 12 | 7 s | 2026-12-15 | `33a4e8e` |
| J2 What I give up for earners to run here | W10 | original | H | ~16 | 12 s | 2026-12-15 | `2cf8629` |
| J2 What I give up for earners to run here | W10 | re-walk | H | 18 | 4 s (7 s to a screenshot) | 2026-12-15 | `33a4e8e` |
| J3 Backup and leaving | W10 | original | H | ~20 | 8 s | 2026-12-15 | `2cf8629` |
| J3 Backup and leaving | W10 | re-walk | H | 18 | 9 s | 2026-12-15 | `33a4e8e` |

In J3 the original walker rated itself "partly": the docs had no Home Assistant OS removal steps. In the re-walk it rated itself "yes" and wrote down five ordered steps.

## Findings

Severity is the independent verifier's. The re-walk verdict is the judge's: PROVEN, NOT PROVEN or NOT EXERCISED.

### Fixed

All fixes are on `tau/fix-addons-docs`, head `d88e8fb`, approved in review. The branch is not merged. The re-walk ran on `33a4e8e`; `d88e8fb` was not walked.

| Id | Severity | What the reader saw | Root cause | Fix commits | Re-walk verdict |
|---|---|---|---|---|---|
| CF1 | major (borderline minor) | The README said "open CashPilotClub in the sidebar". `DOCS.md` said the sidebar entry needs "Show in sidebar" first. | The two pages described different first steps. | `ae7c9ca` | PROVEN. Both now start from "Open Web UI". |
| CF2 | minor | The docs said the token is in the Log tab, but not what the line looks like or where the owner account step is. | That detail was only on the server's Compose guide. | `d35f15c`, `9ea3489`, `9593eeb` | PROVEN |
| CF3 | major | The README said earners are fenced off "by default", with no limits. `DOCS.md` said the fence is down for 15 to 30 seconds after a reboot and that `auto` fences only new installs. | The README stated the claim without the limits. | `a0fd2c6`, `062ed9e`, `9ca2aca` | PROVEN. The reader named both limits. |
| CF4 | minor | "New installs" was not defined for `isolation: auto`. | No definition in the docs. | `062ed9e` | NOT EXERCISED. The text was on the page, but the reader did not use it. |
| CF5 | minor | The add-on docs left out the public-IP (NAT loopback) part of the fence and its tuning. | The add-on docs summarised only private ranges. | `062ed9e`, `9ca2aca` | PROVEN for the explanation. A setting for it: NOT PROVEN; the add-on has none. |
| CF7 | minor | The add-on docs never mentioned the dashboard's Check isolation test. | Missing pointer. | `b53ef18` | PROVEN |
| CF8 | minor | Nothing said what happens when Protection mode is turned back on. | Not documented. | `b5a5fcb` | PROVEN |
| CF9 | minor | "Encrypted state export" had no link and was hard to find. | Missing link. | `cd9b215` | PROVEN. The reader reached the Payouts export steps. |
| CF10 | minor (down from major) | The docs implied the export covers all earner volumes. | The 64 MB limit and the catalog-marked scope were only on the server site. | `cd9b215` | PROVEN |
| CF11 | major | No clean removal steps for Home Assistant OS. The server's removal page needs a host Docker shell. | No Home Assistant OS section anywhere. | `f2ca903`, `ff3ea57`, `33a4e8e`, `d88e8fb` | PROVEN on `33a4e8e`. `d88e8fb` (reaching the host shell on a machine with no screen) was not walked. |
| CF12 | minor | `ha supervisor repair` was given without saying where to type it. | Missing location. | `ff3ea57`, `33a4e8e` | PROVEN |
| CF13 | minor | Only the Dashboard add-on's docs explained restoring as root. | The note was in one add-on only. | `e5dd4ae` | PROVEN |

### Open, and NEEDS-FIX with an owner

| Id | Severity | What the reader sees | Status |
|---|---|---|---|
| CF5, setting | minor | The add-on has no setting for a static egress IP. `isolation` is its only option. | Owner: a product change, not a docs change. |
| CF6 | minor | The server's tested-platform table has no Home Assistant OS row. | NOT EXERCISED in the re-walk. The table lives in the server docs and is unchanged. Owner. |
| N1 | minor | The server's welcome page tells you to run `docker logs cashpilot-ui`, which cannot run on Home Assistant OS. The add-on docs now admit the mismatch. | Owner (server). The welcome page itself was not visited. |
| N2 | minor | No full sample of the log line that holds the setup token. | Open. |
| N3 | minor | The docs do not say which CashPilotClub or worker version the add-on ships. Check isolation needs worker 1.46.0 or later. | Open. |
| N4 | major (walker's proposal, not verified) | A household with a second internet line or extra public IPs cannot close those gaps from the add-on. The server's fix (`CASHPILOT_FENCE_EXITS`) is not mentioned. | Open. Owner. |
| N5 | minor | The kernel-risk caveat for Mysterium's `NET_ADMIN` is on the server site but not in the add-on docs. | Open. |
| N6 | minor | No in-page links to the Backups and Uninstall sections of `DOCS.md`. The reader guessed the anchors. | Open. |
| N7 | minor | The add-on's uninstall steps leave out deleting offline devices at each provider. The server's removal page has no Home Assistant path. | Open. |
| N8 | minor | The uninstall steps assume console access on the machine. The re-walk did not cover how to get it on a Green. | `d88e8fb` adds this. Not walked. |
| N9 | minor | The export text says "every running service". It is unclear what happens to a stopped earner's identity. | Open. Inferred from wording; no failure seen. |
| N10 | minor | Only the Dashboard add-on lists what the Supervisor token can do; the main add-on's docs do not. | Open. |
| N11 | minor | "The first build takes a few minutes" gives no sign of success or failure. | Open. |
| S-6 | minor | The add-ons ship in English only. | Owner. |

### Cosmetic or reported only

- Two different times for the fence gap after a reboot: "15 to 30 seconds" in the add-on docs, "1.4 s" on the server's isolation page. They come from different setups.
- The server's isolation page is long and has no Home Assistant section. The walker used `grep` on a saved copy to get through it.
- Turning Protection mode back on leaves earners running that the dashboard cannot manage. This is now documented in the Protection mode section.
- The verifier found one GitHub loading artefact and no other false positives for this repo.

## What held up

- The reader found the install steps, the token source and which add-on fits within 7 to 14 seconds in both walks.
- The setting to lower (Protection mode), what it grants and how the add-on contains it were clear in both walks.
- The USB and Zigbee boundary was stated, and the reader could say what earners can and cannot reach.
- After the fixes, the backup scope and a five-step removal for Home Assistant OS were found and understood.

## Not verified, and why

- **Add-on install through the Supervisor:** no Home Assistant OS machine was in the test. Nothing was installed, built or started.
- **The setup token in the Log tab and the owner account:** needs a real first run and a person.
- **The fence in practice:** Protection mode, the fence after a reboot, and the Check isolation test were never run.
- **Backup, restore and removal:** never run. Console access on a real Green was not tried.
- **Real devices:** no Zigbee radio, no Green.
- **`d88e8fb`:** approved in review but not walked.
- **CF4 and CF6:** NOT EXERCISED in the re-walk.
- **HACS:** not relevant here. The integration's HACS gap is in the `cashpilot-ha` repo's `docs/user-journeys.md`.

## What an agent cannot judge here

- Whether a careful owner trusts the isolation promise enough to turn Protection mode off on the box that runs their house.
- Whether the docs are clear to someone reading on a phone or tablet next to the machine.
- Whether a person finds the Uninstall section without guessing anchors. The walker's method makes this look easier than it is.
- The times: they include agent think time, not human reading speed.

## Prompt for a person's walk

Use a spare Home Assistant OS machine (a Green if you have one), not the one that runs your house. Use test accounts and test keys only. Write down what you expected, what you saw, and how long each step took.

1. Follow the README to add this repository and install the CashPilotClub add-on. How long did the first build take, and how did you know it had finished?
2. Find the setup token in the Log tab and create the owner account. Did the line match what the docs describe?
3. Turn Protection mode off as the docs say. Deploy one earner. Run Check isolation from the Fleet page.
4. Reboot the machine. Note how long earners run before the fence is back.
5. Take a Home Assistant backup and the encrypted export. Restore the backup and check the dashboard still works.
6. Turn Protection mode back on and restart the add-on, as the docs require. What happens to the earner?
7. Remove everything with the five uninstall steps in `DOCS.md`. If you also want to verify removing a kept volume, follow the separate host-shell procedure in `DOCS.md`. Is anything left on the machine or at the provider?

Send the notes and any screenshots to the owner privately. Do not include keys, tokens or addresses.
