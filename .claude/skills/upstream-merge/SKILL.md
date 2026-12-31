---
name: upstream-merge
description: Perform the periodic merge of upstream nuxeo/nuxeo (remote `fork`, branch `2025`) into a new `merge/YYYY.MM` branch of this docbyte fork. Resolves conflicts per docbyte conventions (cloud.docbyte.nuxeo groupIds, internal version numbering), normalizes new upstream modules, bumps the internal version, verifies the build, and opens a PR to `development`. Use when asked to sync/merge/pull in upstream Nuxeo changes.
---

# Upstream merge playbook (docbyte nuxeo-core fork)

This repo is docbyte's fork of the Nuxeo LTS monorepo. The fork rewrites Maven
groupIds (`org.nuxeo*` → `cloud.docbyte.nuxeo*`) and uses an internal version
scheme (e.g. `2026.3.0-SNAPSHOT`, "Devops v4" numbering) instead of upstream's
`2025.x-SNAPSHOT`. Periodically the latest upstream changes are merged in via a
dedicated merge branch. This skill automates that process.

## Repository topology (do not assume defaults)

- `origin` = **our fork**: `git@github.com:docbyte-com/nuxeo-core.git`. Main branch: `development`.
- `fork` = **upstream**: `git@github.com:nuxeo/nuxeo.git`. Branch we track: **`2025`** (the LTS branch; revisit if Nuxeo opens a newer LTS branch).
- Merge branches are named `merge/YYYY.MM` after the current year/month (e.g. `merge/2026.06`).
- Past cycles for reference: `merge/2026.06` (merge commit `82224203fde` and the ~10 commits after it), `merge/2026.1.0`, `merge/2025.08`.

## Fork invariants (what makes conflicts predictable)

1. **GroupId mapping**: every artifact **built by this repo** uses the upstream
   groupId with `org.` replaced by `cloud.docbyte.` — e.g.
   `org.nuxeo.ecm.platform` → `cloud.docbyte.nuxeo.ecm.platform`,
   `org.nuxeo.runtime` → `cloud.docbyte.nuxeo.runtime`, `org.nuxeo.lib.stream` →
   `cloud.docbyte.nuxeo.lib.stream`, root `org.nuxeo` → `cloud.docbyte.nuxeo`.
2. **GroupId exceptions — keep `org.nuxeo`**: artifacts NOT built by this repo,
   pulled from Nuxeo's public repos:
   - `org.nuxeo.build` (maven plugins)
   - `org.nuxeo.connect`
   - `org.nuxeo.chemistry.opencmis`
   - pinned external artifacts with a hardcoded old `<version>` (e.g.
     `org.nuxeo.ecm.platform:nuxeo-platform-video-convert-test-data:5.3.2-20100324`).
   Rule of thumb: if the dependency's version is managed by our root pom (no
   `<version>` tag, or our SNAPSHOT), it must be docbyte-prefixed; if it pins an
   old external version, leave it.
3. **Version scheme**: internal `YYYY.M.P-SNAPSHOT`. Each merge cycle bumps the
   minor: development was `2026.2.0-SNAPSHOT`, the 2026.06 merge set
   `2026.3.0-SNAPSHOT`. The root pom property `nuxeo.platform.version` must
   match the pom versions.
4. **Webapp context path**: docbyte serves the app at `/core` instead of
   `/nuxeo`. Upstream tests asserting URLs like `http://localhost:8080/nuxeo/...`
   may need `/core/...` (see commit `5ebe088ce44`).
5. **Assemblies**: `packages/*/src/main/assemble/assembly.xml` files that filter
   by groupId pattern must list **both** patterns side by side:
   `org.nuxeo*` **and** `cloud.docbyte.nuxeo*` (includes and excludes; see
   commit `0e1041c34a5`).
6. **CI is AWS CodeBuild**, scripts in `ci/codebuild/` (`installRequirements.sh`
   installs native tools: LibreOffice, ffmpeg, ImageMagick, exiftool…). Upstream
   test updates sometimes require newer native tool versions there.

## Workflow

Track progress with tasks; the whole cycle is long. Confirm parameters with the
user before starting: target branch name (`merge/YYYY.MM` from today's date) and
the new internal version (current `development` root-pom version with minor+1,
patch reset to 0).

### 1. Preflight

```bash
git fetch origin && git fetch fork
git status                      # must be clean
git checkout development && git pull origin development
grep -m1 -A2 '<artifactId>nuxeo-ecm</artifactId>' pom.xml   # current internal version
git log --oneline -1 $(git merge-base development fork/2025) # last merged upstream point
git log --oneline $(git merge-base development fork/2025)..fork/2025 | wc -l  # incoming commit count
```

### 2. Create the merge branch and merge

```bash
git checkout -b merge/YYYY.MM development
git merge fork/2025    # expect a large number of conflicts, mostly pom.xml
```

Commit message convention for the merge commit is git's default
(`Merge remote-tracking branch 'fork/2025' into merge/YYYY.MM`).

### 3. Resolve conflicts

List conflicts with `git diff --name-only --diff-filter=U`. Handle by category:

**pom.xml `<version>` lines** (the bulk — upstream release commits touch every
pom): take **ours** (the internal SNAPSHOT). The version is re-bumped in step 5
anyway. Root-pom `dependencyManagement` version conflicts on **third-party**
libraries: take **theirs** (upstream's dependency bumps are wanted).

**pom.xml `<groupId>` lines**: take upstream's *structure* with the docbyte
prefix. If upstream moved an artifact to a different groupId, apply the mapping
to the new one (e.g. upstream moved `nuxeo-automation-test` to
`org.nuxeo.ecm.automation` → ours becomes `cloud.docbyte.nuxeo.ecm.automation`,
commit `ddb495c8c93`). Never resolve to a bare `org.nuxeo*` id unless it's on
the exception list.

**Java / XML / config conflicts**: these are real. For each, inspect both
sides' history (`git log --oneline HEAD -- <file>` vs `git log --oneline
fork/2025 -- <file>`) to understand the docbyte customization's intent, then
merge upstream's change while preserving it. Known docbyte customization
hotspots that have conflicted before:
- S3/blob storage: `modules/core/nuxeo-core-binarymanager-cloud/**` — custom
  stream/version-config handling in `S3BlobStore` (commits `0d65545058a`,
  `61183562f6d`, `8ea3a72c435`).
- Login modules: `modules/platform/login/nuxeo-platform-login-openid/**` and
  `nuxeo-platform-login-shibboleth/**` (custom OIDC/Shibboleth behavior).
- `/core` context path in tests and configs.
- `ci/` — our CodeBuild setup diverges from upstream's Jenkins/Helm; keep ours,
  but pick up upstream test-infrastructure property changes we rely on
  (e.g. `ci/mvn/nuxeo-test-*.properties`).

Then `git add` everything and conclude the merge commit.

### 4. Normalization sweep (new upstream files)

Files added by upstream come in with `org.nuxeo` groupIds and upstream
versions. Sweep and fix:

```bash
# GroupIds that escaped the mapping (review each hit against the exception list)
grep -rn --include=pom.xml -P '<groupId>org\.nuxeo(?!\.build|\.connect|\.chemistry)' \
  pom.xml boms modules packages ftests docker server ci

# Upstream version strings that must not survive
grep -rn --include=pom.xml -P '<version>2025\.\d+(\.\d+)?-SNAPSHOT' .

# Assembly groupId patterns missing the docbyte sibling
grep -rln 'org\.nuxeo\*' packages/*/src/main/assemble/assembly.xml \
  | xargs grep -L 'cloud\.docbyte\.nuxeo\*'
```

A fast way to catch remaining groupId mistakes is a resolution run:
`mvn install -DskipTests -T6` fails with "artifact not found" on any bad id.

### 5. Version bump commit

Replace every occurrence of the old internal version with the new one across
all poms, including the `nuxeo.platform.version` property:

```bash
grep -rl --include=pom.xml 'OLD_VERSION-SNAPSHOT' . | xargs sed -i 's/OLD_VERSION-SNAPSHOT/NEW_VERSION-SNAPSHOT/g'
# catch typos / stragglers: list every distinct SNAPSHOT version left
grep -rhoP --include=pom.xml '<version>[0-9]{4}\.[0-9]+(\.[0-9]+)?-SNAPSHOT' . | sort -u
```

The last command must print only `NEW_VERSION-SNAPSHOT` (a typo'd
`2016.2.0-SNAPSHOT` once survived a cycle — check explicitly). Commit as
`Update version numbering`.

### 6. Build and test

Build/test commands and module layout are documented in `AGENTS.md`. Baseline:

```bash
mvn install -DskipTests -T6        # compile + resolution check first
mvn install                        # then tests (boms + modules)
```

Test failures seen in past cycles, in likely order:
- GroupId resolution errors → step 4 misses.
- Tests asserting `/nuxeo/` URLs → change to `/core/` (docbyte context path).
- Native-tool-dependent tests (video/image/exif conversions) → bump tool
  versions in `ci/codebuild/installRequirements.sh` to match what upstream's
  Dockerfile/CI now installs (compare with `docker/nuxeo/Dockerfile`).
- Genuinely flaky tests on CI (e.g. `TestBlobKeysBulkMigrator`, fixed in
  `be0c678e011`) — fix the flakiness, don't disable.

Fix commits use short imperative messages describing the fix (no ticket
prefix), e.g. `Fix merge issue`, `Update Shibboleth test to use updated core
home URL`.

### 7. Finalize

Push the branch to `origin` and open a PR against `development` (that's how
previous cycles were integrated, e.g. PR #7 for `merge/2026.1.0`):

```bash
git push -u origin merge/YYYY.MM
gh pr create --base development --title "Merge upstream fork/2025 (YYYY.MM)" \
  --body "Periodic upstream merge of nuxeo/nuxeo branch 2025 up to <upstream sha>."
```

Do not merge the PR yourself unless the user asks; CI (CodeBuild) runs the test
suite on the PR.

## Final checklist

- [ ] `git log development..HEAD --merges` shows exactly one upstream merge commit
- [ ] No `org.nuxeo` groupIds outside the exception list; no `2025.x-SNAPSHOT` versions
- [ ] All poms and `nuxeo.platform.version` on the single new internal version
- [ ] `mvn install -DskipTests -T6` passes; test suite green or failures triaged with the user
- [ ] Branch pushed to `origin`, PR open against `development`