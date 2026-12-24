# RevenueChaser v2 — Android app

Native Kotlin/Compose, reading the same `/api/v1` envelopes as the web (plan
`2026-12-05_1206_revenuechaser_v2-performance-usability-plan.md` section 5, step P7, issue #1766).

- `tools/gen_contract.py` writes `contract/Contract.kt` (from `v2/schemas/*.json`) and `contract/RcTokens.kt` (from
  `v2/web/src/theme/tokens.css`). Re-run it after a schema or token change; `v2/tests/test_android_contract.py` fails
  a stale copy.
- `repo/`: `FileStore` (last body + ETag as files), `Door` (OkHttp, one conditional GET, tailnet-off vs server-down),
  `Repository` (paint the stored copy, then revalidate).
- Screens: Watch lists (through the door's read proxy) and Screeners, a menu upward from the bottom bar. Fundamentals
  and Swing Potential are drawn natively by the generic screener (`ui/Screener.kt` maps the envelope's `layout` +
  `data` to row cards in the web's number forms); what a board brings itself is its `ScreenKit` (`ui/ScreenKit.kt`:
  `Fund.kt` and `FundRail.kt`, `Swing.kt` and `SwingParts.kt`). The other boards say "open on the web".
- The ticker page (`ui/Company.kt` reads the answer, `ui/CompanyScreen.kt` draws it, #1238 step 10) stands over the boards.
  The search box and every list sheet open it; its cards open their boards on the company, and Back returns.
- Screenshots: `ScreenShotsTest` (Roborazzi under Robolectric, 411 dp, light) on the invented fixtures in
  `app/src/test/resources/fixtures/`. The baselines are committed in `app/src/test/screenshots/` and CI's Android
  job runs `verifyRoborazziDebug` against them (#2246 xs3-32-I1, avo 20 Dec 2026), so a changed pixel fails the job
  with a `*_compare.png` in the `android-screenshots` artifact. A change of look on purpose (or a new screenshot
  test) carries the PR label `screenshots-changed`, put on before the push: CI then runs `recordRoborazziDebug` and
  stays red until the PNGs from the artifact are committed to `app/src/test/screenshots/`.
- Not yet: the live quote poller (waits on the door's `/quotes`, #1764), the in-app update banner and the APK
  pipeline entry (after avo approves the emulator screenshots, `rules/android-apps.md` §3-4).

Build: `./gradlew assembleDebug` with `sdk.dir` in `local.properties`. Tests run in CI only.
