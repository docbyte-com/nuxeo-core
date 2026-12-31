---
name: dependency-update
description: Review and update the third-party library versions of this docbyte Nuxeo fork (Tomcat, Netty, Jackson, Kafka, MongoDB driver, Bouncy Castle and so on). Lists outdated versions, scans for known vulnerabilities, updates what has a reason, tests the risky ones for real, and reports breaking changes. Use when asked to update or review dependencies, to fix Aikido, OSV or CVE findings, or after an upstream merge.
---

# Dependency updates (docbyte nuxeo-core fork)

All versions live in the root `pom.xml`. The libraries this server ships win at runtime over those of
vault-core and the customer packages, so a vulnerable server library can only be fixed here.

Upstream bumps its own versions all the time. **Run `upstream-merge` first**: it brings most updates for
free, and every version we pin ourselves can conflict in a later merge.

## What to update

| Situation | Do |
|---|---|
| Patch release | Update, unless the release notes or the tests show a problem |
| Minor release | Only with a reason: a security finding, or to match another Docbyte repo |
| Major release | Its own ticket. Exception: a critical or high finding without a fix in our major; then test it for real |
| Finding in a transitive library | Manage its version in `dependencyManagement`, with a comment that says why |
| Finding in a test-only library, or in a package Vault doesn't install | Report it, don't force it |
| No fix available | Report it, and check whether our code can be reached |

Vault installs these packages: `nuxeo-amazon-s3`, `nuxeo-mail-amazon-ses`, and from nuxeo-search-providers
the OpenSearch 2 clients for search and audit.

## Don't change these without reading why

| Library | Reason |
|---|---|
| `owasp-java-html-sanitizer` `…NX1` | Nuxeo's own build. `HtmlSanitizerServiceImpl` needs its extra `org.owasp.html.antisamy` classes, which no official release has. CVE-2025-66021 is reported on it; its attack payloads were tried on our policy and came out empty (December 2026). |
| `avro` 1.12.1 | 1.12.2 refuses every class that isn't on a trust list, also our own `Record`. The stream service then doesn't start, and tests only log it. Moving on needs a trust list for our classes and those of vault-core and customers. |
| `commons-codec` 1.22.1 | 1.23.0 is stricter in strict mode, which OpenSAML uses: a Base64 SAML message with other line breaks than every 76 characters is refused, so logins can fail. `SAMLAuthenticatorTest` catches it. Moving on needs a decoder that accepts such messages. |
| `kotlin` | Must stay equal to the version in vault-core. |
| `xmlsec` | Pinned for DSS, the signature library of vault-core. |
| `netty-tcnative` | Take the version in the `netty-parent` pom of our Netty version, not the latest. |
| `kafka-clients` and `confluent.version` | Move together: Confluent 8.x belongs to Kafka 4.x. The brokers must be 2.1 or newer; ours run on 3.9. |
| `httpclient5` | From 5.6 on, it unpacks gzip itself. The OpenSearch 2 client in nuxeo-search-providers switches that off (`fix/DBVAULT-3008-opensearch-client-start`). |

## Steps

### 1. Record the state before

The scripts need Python 3.9 or later and internet access. They send only public library names and versions.

```bash
S=.claude/skills/dependency-update/scripts; W=/tmp/dep-update; mkdir -p $W
mvn install -DskipTests -T6 -Pdistrib
TREE=org.apache.maven.plugins:maven-dependency-plugin:3.9.0:tree
mvn -q -Pdistrib $TREE -DoutputFile=$W/tree-before.txt -DappendOutput=true
ZIPS="$(ls server/nuxeo-server-tomcat/target/*.zip packages/*/target/*-package-*.zip)"
unzip -l server/nuxeo-server-tomcat/target/*.zip | awk '{print $4}' | grep '\.jar$' | sort > $W/jars-before.txt
python3 $S/osv-scan.py $W/tree-before.txt $ZIPS > $W/osv-before.tsv
```

`dependency:tree` appends, so delete the file before you run it again.

### 2. Find what is outdated and vulnerable

```bash
python3 $S/outdated.py > $W/outdated.tsv      # level, current, latest in this major, latest, property, library
curl -sLo $W/git.zip https://osv-vulnerabilities.storage.googleapis.com/GIT/all.zip
python3 -I $S/osv-repo-scan.py $W/tree-before.txt $W/git.zip ~/.m2/repository > $W/repo-before.txt
```

Use both scans. `osv-scan.py` is precise, but misses advisories that only name a GitHub repository.
`osv-repo-scan.py` finds those, with false matches: read each hit. Also read the Aikido comment on the last PR.

### 3. Choose the versions

- Look at what the other Docbyte repos use (`docbyte-common`, `vault-core`), and prefer the same version.
- Read the release notes of every step in between, not only the last one. Look for removed methods, changed
  defaults and new checks.
- For a library with a BOM (Jackson, Netty, AWS SDK), change the BOM version, never single artifacts.

### 4. Change and build

Edit the root `pom.xml`. Add a comment with the ticket and the reason to each version we manage only for
security, so that a later merge can remove it once upstream has caught up.

```bash
mvn install -DskipTests -T6 -Pdistrib
```

If a package fails with `Path component should be '/'`, the parallel build tripped over itself: continue with
`-rf :<module>` and without `-T`.

Then make the tree, jar list and scans again under `…-after` and compare:

- No version went down, and no library is there in two versions.
- No unexpected new jars in the server.

### 5. Test

A green build isn't enough, because a component that fails to start is often only logged. After the tests, run
`grep -rE 'notification of application started failed|Forbidden|NoSuchMethodError|NoClassDefFoundError'`
over the test output.

| Changed library | Test |
|---|---|
| Kafka, Confluent, Avro, snappy, lz4, zstd | **Not in CI.** Start a broker of the version we run in AWS, then `mvn install -pl modules/runtime/nuxeo-stream,modules/runtime/nuxeo-runtime-stream -Dkafka=true`. `TestStreamService.testMixedLogConfig` always fails with Kafka on. Also write and read a topic with each compression type, and check `aws-msk-iam-auth` from vault-core. |
| MongoDB driver, Jackson, Guava, JAXB, asm, Tomcat | The full suite as CodeBuild runs it: `-Dcustom.environment=mongodb -Dnuxeo.test.core=mongodb` with MongoDB and OpenSearch 1 from `ci/codebuild/docker-compose.yaml` |
| AWS SDK, S3 encryption client | `nuxeo-core-binarymanager-s3`. With normal credentials these tests reach real AWS: use a local S3 server and dummy credentials |
| PDFBox | `nuxeo-platform-pdf-utils`. `PDFUtilsTest.testUtilsSaveInTempFile` compares the file size, which changes between versions. Compare pages, text and rendering of the saved files before changing the number. |
| HTML sanitizer or its policy | `nuxeo-platform-htmlsanitizer`, plus the attack payload of the advisory |
| Tomcat, Netty, httpclient5, Kafka | Build vault-core `development` against the local result, install its packages in the built server in the order of `deploy/vault-core-docker/Dockerfile`, and start it with Kafka, MongoDB, OpenSearch 2 and a local S3 server. Give it a document search index too (`tenant-config` template of vault-core): without one, only the audit uses OpenSearch. Ingest a SIP, change and delete a document, search, and compare the errors in the log with those of the old version. |

The full suite takes long. The PR build runs it too, but read the results: compare the number of tests with the
previous build.

### 6. Commit and report

Split the commits by risk: patches together, each major or risky library on its own, so that it can be reverted.
Titles start with the ticket. Report in tables:

1. Library, old, new, breaking for us (with the reason)
2. Not upgraded, with the reason
3. Findings before and after, and what stays
4. What was tested, and what wasn't
5. What other repos must do

## Other repos to check

| Repo | Check |
|---|---|
| vault-core | `nuxeo/pom.xml` repeats some versions of this server (AWS SDK, Kotlin, zstd-jni): keep them equal, and drop pins that this repo now manages |
| nuxeo-search-providers, nuxeo-retention | Inherit our versions through `nuxeo-parent`; rebuild them |
| Customer repos | Only if a library got a breaking change that their code can see |
