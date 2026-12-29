# 2026-12-27: a provider outage read as a fact about test mode

A blameless write-up of something that went wrong while building slice 6 (Xendit test
mode). No money was at risk: test mode moves none. What broke was what the project
believed, and the tests that rested on it. Times are WIB.

## Summary

During Xendit's Indonesia payouts disruption, test-mode payouts hung. The hang to BCA was
traced to the disruption. The hang of Xendit's documented failure accounts was not: we
concluded they never fail in test mode, dropped the test-mode failure tests, and recorded
that conclusion as a decision (D32). Ten hours later, with the disruption over, the same
accounts failed in five minutes. The tests came back and D33 corrected D32.

## Timeline (2026-12-28)

| Time | What happened |
| --- | --- |
| 00:35 | The first real test-mode payout, to a BCA account, is still `ROUTING` after 90 seconds. Xendit estimates 15 minutes. |
| 01:04 | Still hung. The dashboard is checked: the test balance, and the key's permissions. |
| 01:49 | Both are fine. Xendit's status page shows an Indonesia payouts disruption listing BCA. One test payout each goes to BNI and BRI. |
| 01:58 | Both settle in about 3 minutes. The tests switch to paying BNI. |
| 01:59 | The failure tests send payouts to the documented failure accounts (123456, 999999, 121212, 98018521). They stay `REQUESTED`. |
| 02:55 | After more than 45 minutes with no failure, commit 9f9036f drops the test-mode failure tests: "failures stay with the fake bank". D32 records it. |
| 12:27 | Slice 6 merges (#10) with that conclusion in D32. |
| 12:34 | With the disruption over, one payout to 123456 is sent as a check. It fails with `TEMPORARY_TRANSFER_ERROR` in 5 minutes. The payouts sent during the disruption had also ended, about three hours after sending, at the same minute the stuck BCA payouts settled. |
| 13:14 | Commit 3e7b89f brings the failure tests back. D33 corrects D32. It merges with slice 7 (#11) at 13:49. |

## Impact

- For about ten hours the test-mode suite had no failure tests. The temporary-error
  retry and the final-failure path were tested only against the fake bank, which follows
  Xendit's docs, not Xendit.
- For about an hour and a half, `main` stated as a decision something false about the
  provider. Anyone designing on D32 would have believed failures can't be tested in test
  mode.
- No payout was wrong and no money moved: test mode only.

## Root cause

Test mode follows Xendit's live bank status. During an outage, test-mode payouts hang
just as live ones do. That was known at 01:49 for BCA. The failure accounts hung for the
same reason, but they were judged an hour later, separately, on a 45-minute wait that
looked generous next to 3-minute settles. Nothing in the process asked "is the outage
still on?" before a conclusion was written down.

## Fix

- The failure tests are back in the test-mode suites, with ten minutes for a forced
  failure to end (one took nearly five).
- D33 corrects D32 in place, so the wrong claim is marked where it was made.
- The guide's traps say: "A test-mode run that hangs is worth checking against
  status.xendit.co before the code."
- The runbook's first section starts with the provider's status page.

## What guards it now

- `tests/test_xendit_test_mode.py: test_magic_accounts_fail_with_their_documented_codes`
- `tests/test_xendit_test_mode_workflow.py: test_temporary_error_is_retried_until_the_last_attempt_fails`
  and `test_final_failure_is_not_retried`

These run by hand with `XENDIT_TEST_SECRET_KEY` and skip without it; CI doesn't run them
(D32: each run takes real settling time and depends on Xendit's status). So they guard
the next time someone runs the suite, not every push.

## What would have caught it sooner

- **Rerunning after the outage before writing it down.** A claim that something never
  happens, drawn during a known outage, waits for one run after the outage ends. That
  run took five minutes the next morning.
- **Treating every hang the same way.** The BCA hang got a status-page check; the
  failure-account hang, an hour later, didn't.

## Found on the way back

Checking the failure accounts the next morning, polling five payouts every 3 seconds drew
`429 Too Many Requests` within minutes. The payout workflow's provider calls retried 1 and
2 seconds apart, so a burst of 429s could end a payout's workflow in error. They now
retry 5, 15 and 45 seconds apart (67ddec1). What happens when even that runs out is in
the [runbook](../runbook.md#5-the-provider-is-down-or-degraded).
