# Controlled paper-order test (KO)

A one-off, human-approved round trip on the Alpaca **paper** account: buy at most 5 KO, sell them, confirm the account is flat.
It runs from `.github/workflows/paper-test.yml`, never from the production chain, and never reads or writes the `DRY_RUN`
repository variable (production stays `DRY_RUN=1`). The code is `worker/anchorline/paper_test.py`.

## Required GitHub Environment (you create it; the code will not)

Settings -> Environments -> New environment, name exactly **`paper-order-test`**:

| Setting | Required value | Why |
|---|---|---|
| Required reviewers | at least one person | the human approval gate |
| Deployment branches and tags | **Selected branches and tags**, one rule: branch `main` | a workflow edited on another branch cannot use the Environment |
| Prevent self-review | your choice (see below) | |
| Wait timer / environment secrets | none needed | repository secrets are used |

**Self-review limitation.** If "Prevent self-review" is ON, the person who dispatches the run cannot approve it, so a sole
maintainer cannot run the test; a second reviewer is needed. If it is OFF, the dispatcher can approve their own run. The test
works either way; the code only requires that at least one required reviewer exists. State which you chose in the approval.

**Repository secrets are not protected by the Environment.** The Alpaca and Sheets secrets are repository-level because the
production chain uses them, so a person with write access could still run a modified workflow from a branch. The Environment
gate limits *this* workflow; it is not a substitute for restricting who has write access.

**GitHub creates a missing Environment with no protection** the first time a workflow references it. Create and configure it
*before* merging the PR. As a second line of defence the harness fails closed at startup:
- reads `GET /repos/{repo}/environments/paper-order-test` and its deployment-branch policies, and aborts unless there is a required-reviewers rule, a custom branch policy, and that policy is exactly `main`;
- aborts if the environment cannot be read at all (it never assumes);
- aborts unless `GITHUB_REF` is `refs/heads/main`.
**Token permission check (what is and is not verified).** The workflow grants `contents: read` and `actions: read`. GitHub's docs for
*Get an environment*, *List deployment branch policies*, and the workflow-runs endpoints each say only that read access to the repository
is required; none names a separate permission, and `environments` is not a `GITHUB_TOKEN` permission key at all. So `actions: read` is
the right permission for the workflow-runs endpoint, and the Environment endpoints are documented as needing only repository read access
(which `contents: read` provides). I confirmed with my own token that the workflow-runs endpoint, all five status values and pagination
fields work against this repository (read-only calls; `waiting`, `requested`, `pending`, `queued` return 0 now, `in_progress` returns the
chain link). I could **not** confirm that a workflow `GITHUB_TOKEN` can read the Environment endpoints: the Environment does not exist yet
(my own call returned 404, as expected) and a token's behaviour cannot be tested without dispatching a workflow, which is not authorised.
If it cannot, the run aborts at the protection check before any order (fail closed), and the fix would be a read-only token secret you create.

## Safety design (what the code does)

1. **Gates**: typed confirmation; workflow-only flag; `DRY_RUN` exactly `0` in this process; `refs/heads/main`; Environment protection; KO only; <=5 shares; <= $600 worst-case; exact paper URL; ACTIVE, unblocked `PA` account; market open; quiet window between chain passes; no PAUSE; KO not excluded by the watchlist setting; real `evaluate_buy` guardrail; a real filing link; no KO position or open orders; no unresolved earlier test.
2. **Exclusion**: the shared worker lock (Reports tab). GitHub is also checked, fully paginated across `in_progress`, `queued`, `waiting`, `requested`, `pending`. The two sources must agree: an active run needs lock rows carrying that run's id; no active run needs no recent production lock rows. Disagreement, an unreadable answer, or more than one active run aborts.
3. **Intent first**: a `paper_test_state` row (`intent`) is written before any order; if it cannot be written nothing is submitted.
4. **Recoverable orders**: deterministic client order ids `paper_test-<id>-buy`, `-sell-<n>`. If a submission's outcome is unknown the order is looked up by client id; a reused id is rejected by Alpaca, so a duplicate cannot be created.
5. **Price protection**: limit orders, buy at most 1% above the last trade, sell at most 2% below; unfilled orders are cancelled and the order is **re-read** to its final state (a cancel never means "no more fills"). The test does not chase the price.
6. **Closed only when flat AND verified**: Trades rows and the `complete` state are written only after Alpaca shows KO = 0, no open orders, and the order fills agree with Alpaca's FILL activities. If the account is flat but verification is `mismatch` or `unverified`, no closed rows are written; the state becomes `unresolved_reconciliation`, which `unresolved_tests()` treats as unresolved (it blocks any new test) and the run exits 2. `flatten` re-verifies (no new order is placed when already flat) and completes it once fills agree. Missing Trades rows are retried without duplicating existing ones. Prices are never estimated.
7. **Does not use a production daily entry**: test trades are tagged `test=paper_test` and excluded from the entry count.
8. **Lock lifetime**: the test lock has a 420 s TTL and no heartbeat; a new order step starts only if at least 150 s remain, so the lock cannot lapse mid-order.
9. **No model, no mail**: the workflow passes no Gemini or mail credentials, and the harness replaces those dependencies with functions that raise.
10. **Controlled approval, not a model decision**: the confidence gate is satisfied at the floor by human approval; records leave `confidence` blank and carry `approval_path`.

## Trust boundary of the lock (residual risk P13: forged release)

The lock is mutual exclusion between *cooperating* workers, not a security boundary. Anyone who can append a row to the Reports
tab can write a `lock_release` naming another holder and cancel that holder's lock (a release with a malformed timestamp is
treated as unknown and blocks instead, but a well-formed forged one is indistinguishable from a real one). Who can write there:
- anyone holding the Apps Script token (`APPS_SCRIPT_TOKEN`: the repository secret and the script property);
- anyone with edit access to the spreadsheet itself (owner and any editors you have shared it with: **check the Share dialog**; I cannot see it);
- anyone who can change the repository's workflows or secrets.
Mitigations that exist: a forged release can only free the lock, it cannot grant it to a stranger; the test also requires the GitHub
run state and lock rows to agree; the Environment approval is the human gate. Not mitigated: a malicious editor can defeat the lock.
Keep the spreadsheet's editors to the people you trust with the paper account.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | success: flat, recorded, fills verified |
| 1 | aborted cleanly: nothing was left behind |
| 2 | **unresolved**: an order or position may exist, or a record is missing. Check Alpaca (orders, positions), then run the `flatten` action |

## flatten

Works from broker state, not Sheets rows: it finds this test's orders by client-id prefix, computes what the test still owns
(buys minus sells), and sells at most `min(shares held, shares owned, 5)`. It aborts if any KO order is open (it never stacks a
second order), if the shares are not the test's, or if more than one test is unresolved.

## Run procedure (after review and explicit approval only)

1. Environment created and configured as above; PR merged between chain links; one full chain link has passed.
2. Confirm `DRY_RUN=1`, market open, Alpaca 0 positions / 0 orders.
3. Dispatch `paper-test`, action `run`, confirm `PAPER-ONLY KO 5`, between :12-:27 or :42-:57 UTC; approve in the Actions UI.
4. Verify Alpaca (2 orders, fills, 0 positions), Sheets (`paper_test_state` rows ending `complete`, two Trades rows with `test=paper_test`), dashboard, `DRY_RUN` still 1.

## Not provable without a real paper order

Real fill timing and partial-fill behaviour, whether Alpaca's FILL activities appear within the 12 s retry window, and whether
`GITHUB_TOKEN` may read Environment settings.
