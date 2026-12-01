# Automatic translation updates

The daily workflow (00:00 KST) and manual dispatch run on main only. PR contract
tests use synthetic input and do not allocate production GPU sessions.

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
- The common final quality gate is shared by manual imports and automatic
  imports, including approved terminology, foreign text, placeholders and
  numeric checks. Model approval is not human approval.
- The default model processing limit is 200, configurable with the positive
  integer repository variable `RO_TRANSLATION_LIMIT`. Invalid values fail
  planning. Unsupported or rejected records remain pending.
- After successful integration, the next extraction excludes the already
  translated source identities and hashes. Sealed deferred results can be
  reconciled without allocating a GPU again.

Colab ADC secrets: COLAB_ADC_JSON, COLAB_ADC_JSON_V2 and COLAB_ADC_JSON_V3.
Each account has its own isolated job; allocation fallback requires a safe
classified failure and confirmed cleanup. Quota/access restrictions or
unclassified failures do not authorize a new GPU session. Only the allocated
session is released. The shared private Drive cache uses RCLONE_CONFIG_V2.
Existing verified dependency assets remain pinned.

## Automatic finalization and deployment

The finalization queue serializes integration with manual translation state.
Finalization rechecks live source hashes, the latest main and the actual
published pack. Conflicting or stale candidates are skipped. It checks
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
removes completed transfer files. Original game files are not permanently
published.

Discord reports detected game build changes, actual translation publication
(including partial/recovered publication) and terminal failures requiring
intervention. Intermediate model progress and successful automatic retry
dispatches do not produce notifications. Notification delivery failure does
not block translation or deployment. Build notification deduplication uses
the existing CI cache mechanism.
