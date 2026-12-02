# Automatic translation updates

The daily workflow (00:00 KST) and manual dispatch run on main only. PR contract
tests use synthetic input and do not allocate production GPU sessions. The
explicit owner-only `verify-provider-handoff` PR label exercises real GPU
workers with two synthetic sentences, simulates a transport interruption
after the first Kaggle checkpoint, and verifies the remaining result through
Colab. The smoke run never integrates or publishes translation data.

## Extraction, translation and validation

- Extract game, talent, news and wiki sources temporarily; compare both the
  current management records and actual published translation data.
- Preserve existing translations and reuse only unambiguous context-compatible
  records. Check source identity and source hash.
- Kaggle uses the existing dual-T4 resident model pipeline. Colab uses the
  existing sequential single-T4 pipeline and account-specific fallback jobs.
- Independently verified results can be retained and applied when only part of
  a batch succeeds. Kaggle checkpoints transfer verified results every 20 rows;
  Colab retains verified results received before a recoverable interruption.
  Results not received before a failure are not assumed to be verified.
  Safe exhaustion of the provider chain does not discard independently reusable
  translations; an authenticated empty model result permits finalization.
- The common final quality gate is shared by manual imports and automatic
  imports, including approved terminology, foreign text, placeholders and
  numeric checks. Explicit glossary entries are mandatory for both environments
  and manual imports. Translation-memory vocabulary is advisory; it cannot
  override an approved term or introduce an exception. Model approval is not human approval.
- The default model processing limit is 200, configurable with the positive
  integer repository variable `RO_TRANSLATION_LIMIT`. Invalid values fail
  planning. Unsupported or rejected records remain pending.
- A provider handoff processes only missing model IDs, retaining prior
  results in the authenticated run-scoped transfer. Fresh inventory also
  excludes compatible verified or rejected results still awaiting finalization.
  Changed source hashes, changed management baselines, and changed approved
  terminology or semantic-validation inputs invalidate reservations. Old sealed
  results that are incompatible remain private until retention cleanup; automatic
  recovery skips them rather than repeatedly dispatching the same stale work.
- Quality rejections count once per independent run and current source hash.
  After two such attempts the record is held for manual review. System errors,
  missing results and replays do not consume this limit. Review state contains
  only record IDs, source hashes and attempt run IDs in the management catalog;
  it is not included in the runtime pack.
- Inventory distinguishes untranslated, changed, mixed-language and unobserved
  records; existing application audits report runtime application failures.
  Unobserved source is not proof of deletion. Existing mixed-language records
  require targeted data review, rather than indiscriminate retranslation.
- If no model or memory work and no publication difference exists, finalization
  is skipped. Wiki cache keys depend on runtime-relevant data and code, not
  review-state metadata. Explicit manual wiki checks still run in full.

Colab ADC secrets: COLAB_ADC_JSON, COLAB_ADC_JSON_V2 and COLAB_ADC_JSON_V3.
Each account has its own isolated job; allocation fallback requires a safe
classified failure and confirmed cleanup. Quota/access restrictions or
unclassified failures do not authorize a new GPU session. Only the allocated
session is released. A failed stop request is not a cleanup failure if the
  authenticated assignment check confirms the runtime is already gone. Unknown
  errors and unconfirmed cleanup still stop failover. The shared private Drive cache uses RCLONE_CONFIG_V2.
Existing verified dependency assets remain pinned.

## Automatic finalization and deployment

The finalization queue serializes integration with manual translation state.
Finalization rechecks live source hashes, the latest main and the actual
published pack. It refuses to reuse semantic approvals when their verification
inputs changed during the run. Conflicting or stale candidates are skipped. It checks
publication integrity, catalog policy, translation-only paths, tests, build
and actual wiki application before pushing a non-forced commit to main.
If main or the published pack changes, reconciliation is retried within a
bounded limit. A failed validation does not publish changes.

The existing ci.yml workflow is explicitly dispatched using the workflow's
GITHUB_TOKEN after a verified commit. This also permits publication recovery
when main already contains the translations but the published pack lags.
No new approval PR is needed for automatic translation data. The
`publish-reviewed` operation remains for legacy candidates already awaiting
owner approval. Open legacy candidates can defer automatic integration.

A manual data deployment compares changed records with the actual released pack
and independently re-extracts the current game and wiki before publication.
Unchanged records and management-only edits do not trigger that scan. A stale,
unobserved or structurally invalid changed record blocks manual publication.
The local import command prepares management data; publication is the live gate.
Automatic dispatch is bound to the exact validated main SHA and cannot publish
an engine update. A failed automatic deployment reports administrator intervention.

Only translation data may be changed automatically. Engine, CI, approved
terminology and validation policy changes require separate development work.
Existing installation URLs, data schemas and settings are unchanged.
Git history and the existing deployment workflow remain the recovery path;
a rollback is a new validated publication, not a forced rewrite of history.

## Manual translation task state

Register a unique task before manual translation-data edits and finish that
exact task after validation and deployment:

```sh
gh workflow run auto-translate.yml -f operation=manual-start -f manual_task=TASK_ID
gh workflow run auto-translate.yml -f operation=manual-refresh -f manual_task=TASK_ID
gh workflow run auto-translate.yml -f operation=manual-finish -f manual_task=TASK_ID
```

Manual tasks take priority over automatic finalization, not over extraction
or model processing. Task records contain IDs, actor, run and timestamps,
never game text. They expire after 24 hours; provider errors block
finalization rather than implying the task is absent.

## Temporary data and notifications

Sealed plans and verified results use the existing encrypted private Drive
transfer area. Deferred results expire after seven days; other failed
transfer data expires after one day. Successful integration or safe no-op
removes completed transfer files. If an Actions run has been deleted, orphaned
transfers are removed only after confirmed absence with working repository
access, known transfer filenames, and a minimum seven-day age for every file.
Uncertain access or unexpected files prevent deletion. Original game files are not permanently
published.

Discord reports detected game build changes, actual translation publication
(including partial/recovered publication) and terminal failures requiring
intervention. Intermediate model progress and successful automatic retry
dispatches do not produce notifications. Notification delivery failure does
not block translation or deployment. Build notification deduplication uses
the existing CI cache mechanism. Newly exhausted per-record quality attempts
produce an intervention notification. Only intervention alerts (terminal failure,
failed automatic publication, and exhausted quality attempts) mention the designated
administrator by Discord user ID. Ordinary update and success notifications do
not mention users. The explicit owner-requested webhook test also checks the mention.

Routine history retention and merged-branch cleanup retain their schedules.
Historical test/retired-history operations remain explicit manual maintenance.
Completed one-time cleanup inventories have been removed; active jobs and
unmerged branch histories remain protected. Editing the maintenance workflow
no longer triggers destructive cleanup.
The experimental Qwen-supervisor branch is not part of the production pipeline.
