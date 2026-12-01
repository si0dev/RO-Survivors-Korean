# Automatic translation updates

The daily workflow (00:00 KST) and manual dispatch run on main only. The PR contract job
does not use Google credentials, download models or start Colab.

- Scan both game entry pages, current news and visible wiki. Verify matching
  builds and retain only missing/changed records in temporary files.
- Reuse unambiguous exact English source hashes and preserve existing records.
- Only unresolved rows use Index-Translate, Hy-MT3 and Qwen3. Copy all
  three models and the shared engine once into one T4 runtime; unload each
  model before the next. Existing Drive cache paths are unchanged.
- Reject malformed, structurally invalid or semantically rejected results.
  Model candidates are not human-approved merely because they pass.
- Create a draft candidate PR with validated translations; the owner reviews
  its exact SHA and explicitly requests guarded publication. Existing main CI
  publishes after fast-forward. Never publish unreviewed model output directly.
- Immediately before creating that PR, re-check the latest main translation
  records and a fresh game/wiki extraction. Drop only candidates whose source
  changed or disappeared, whose translation was added/changed/deleted, or
  whose ID is already translated. If main moves during validation, repeat the
  comparison from its new head (up to three times).
- Delete extracted source and temporary candidates and close the allocated
  runtime. Do not terminate another person's existing Colab sessions.

Colab ADC secrets: COLAB_ADC_JSON (primary), optional COLAB_ADC_JSON_V2 and
COLAB_ADC_JSON_V3 (ordered availability fallbacks). Each account has its own
isolated GitHub Actions job and receives only its own ADC secret. The next
job runs only after a retryable allocation failure and confirmed cleanup;
no second runtime is started during model execution. Source extraction runs
once, and only sealed plan/results are passed between runners. Switch only on documented
capacity, allocation precondition or transient service errors, after confirming the prior account has
no active assignment. Explicit quota/access restrictions and unclassified
errors stop the run. After allocation, the selected credential is retained for
all models and cleanup; no automatic reallocation during inference.
The independent Drive cache uses RCLONE_CONFIG_V2 for every account.
The candidate PR uses GITHUB_TOKEN if repository Actions settings allow
creating pull requests. Optional TRANSLATION_UPDATE_TOKEN can be used for
a scoped token with contents and pull-request write access (and to trigger
normal PR CI). No secret is stored in source.

At most 200 unresolved model rows per run by default; the existing workflow reads the positive integer repository variable `RO_TRANSLATION_LIMIT` to adjust the limit. An invalid setting fails planning rather than silently ignoring the limit; long/multiline and numeric shorthand
requiring review are deferred and reported by record ID. An existing open
candidate PR or manual translation task delays only final integration. Source
extraction, model review and GPU cleanup continue independently. Complete
verified results wait in the existing private Drive transfer area and are
eligible for recovery without another GPU allocation. The last manual task's
completion and the daily workflow check the queue independently of fresh
extraction. An open automatic candidate PR delays recovery. Deferred
results expire after seven days; other failed transfer data expires after one
day. No deletion or automatic publication of rejected rows is performed.

## Manual translation task state

Translation-data work must register a unique task before editing and remove
that exact task only after translation validation and deployment finish:

```sh
gh workflow run auto-translate.yml -f operation=manual-start -f manual_task=TASK_ID
gh workflow run auto-translate.yml -f operation=manual-refresh -f manual_task=TASK_ID
gh workflow run auto-translate.yml -f operation=manual-finish -f manual_task=TASK_ID
```

Use this for translation additions, edits, deletions, terminology changes,
schema changes, validation and translation-data deployment. Do not use it for
engine-only releases, UI/CSS, CI maintenance or documentation. Each task has
its own private Drive record, so finishing one task cannot clear another.
Wait for the start run to succeed before editing. State changes and automatic
candidate creation share the finalization queue.
Start/refresh records expire after 24 hours to recover from abandoned or
abnormally terminated work; refresh a legitimate longer task before expiry.
The records contain only the task ID, actor, run and timestamps—never game
source text.

## Reviewed candidate publication

The owner reviews the candidate diff and runs the existing workflow with
`operation=publish-reviewed`, `candidate_pr` and the full reviewed
`candidate_sha`. The job shares the finalization queue with manual task
registration, refuses active manual tasks, and re-extracts live game and wiki.
It reconstructs the candidate from sealed data and requires an exact match.
If main or live source changes, the stale draft is closed and sealed results
are queued for reconciliation without a GPU; the replacement needs review.
A non-forced fast-forward is the only supported write to main from this job.
The job explicitly dispatches the existing main validation/publication workflow
because a GITHUB_TOKEN push does not normally trigger another push workflow.
The existing daily/manual-finish recovery checks remain unchanged; stale
reviewed candidates explicitly request sealed recovery, not fresh extraction.
Draft status is a procedural guard, not a repository-wide restriction: owners
with permission to change PR state or push directly can bypass it. Repository
branch protection/rulesets are necessary to enforce restrictions on those paths.

A registration that never uploaded its state file is removed after Drive
confirms the file is absent. Provider errors block finalization rather than
being interpreted as absence; malformed state can be removed only after its
provider modification time expires. After reviewed publication is queued,
the exact committed candidate's encrypted transfer is removed.

The last manual task finishing also closes automatic candidate PRs whose
parent no longer matches main, after confirming the candidate SHA and source
run. A sealed recovery then creates a fresh candidate for review. Successful
reviewed publication and recovered no-op batches request the existing state
job to drain further sealed results; they do not start a fresh daily scan.
