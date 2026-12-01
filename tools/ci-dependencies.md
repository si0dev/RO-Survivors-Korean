# CI dependency release

`ci-dependencies` is a public prerelease, not a Korean patch release. Its versioned assets contain only redistributable upstream software (package metadata, licenses and original rclone archive retained). Never add ADC, Drive credentials, user data, extracted strings or model files.

The publisher runs daily before extraction; consumers verify the GitHub asset SHA-256 digest, smoke-test restored packages and fall back to the pinned upstream bootstrap when necessary. The Python bundle records its complete resolved versions in `requirements.lock`. Existing bundles are immutable. Python 3.12, Node 22, Ubuntu 24.04 x64, Playwright 1.56.1, and rclone 1.70.3 define the current compatibility profile. Chromium OS packages may still be installed when the runner lacks them. The Colab CLI is the only package checked for a newer stable version; a candidate must pass read-only authenticated provider access and repository tests before publication. No new Colab GPU is allocated by the dependency publisher. Previously approved transitive packages are used as constraints for new CLI candidates; an incompatible candidate is rejected instead of silently updating unrelated packages. The baseline remains 0.8.0. Google Drive model and engine caching is unchanged.

If a new runtime ABI or fixed dependency version is required, update the compatibility profile and publish a new asset rather than overwriting an existing one. A failed candidate leaves previously published versions intact. First-time upstream resolution (or recovery without an asset) can resolve Python transitive packages again; published bundles retain their exact resolved versions.

## CI environment management

Use the `ci-dependencies.yml` workflow's `task` selector for `dependencies`, `colab-sessions`, or `kaggle-replica`. Kaggle replica is a manual main-branch task only; it does not run on unrelated environment edits or schedules. The previous standalone replica succeeded on 2026-11-30 (run 46348683695); its implementation is retained as the `replicate` job.
