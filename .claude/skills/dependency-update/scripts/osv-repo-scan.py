#!/usr/bin/env python3
"""Find OSV advisories that name a source repository but no Maven package.

osv-scan.py can't see these: many recent advisories (Netty, Jackson, MongoDB driver) are first published
for the GitHub repository only. This script matches them on the repository in each library's pom.

Usage: osv-repo-scan.py TREE_FILE GIT_ZIP MAVEN_REPO
  TREE_FILE   output of `mvn dependency:tree -DoutputFile=... -DappendOutput=true`
  GIT_ZIP     https://osv-vulnerabilities.storage.googleapis.com/GIT/all.zip (about 250 MB)
  MAVEN_REPO  local Maven repository, for example ~/.m2/repository

Read every hit before acting on it. An advisory covers a whole repository, so it can be about a module
we don't use, or about an old version line that OSV didn't delimit well.
"""
import collections
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile

OWN = ('com.docbyte', 'org.nuxeo')
HOSTS = r'(?:github\.com|gitlab\.com|gitlab\.ow2\.org|gitbox\.apache\.org/repos/asf)'
# poms that don't name their repository, or name an old one
KNOWN = {'org.bouncycastle': 'bcgit/bc-java', 'org.eclipse.jetty': 'jetty/jetty.project',
         'org.glassfish.jaxb': 'eclipse-ee4j/jaxb-ri', 'com.fasterxml.woodstox': 'fasterxml/woodstox'}


def read_tree(path):
    """Return {(group, artifact, version): scopes}."""
    found = collections.defaultdict(set)
    for line in open(path):
        m = re.match(r'^[|+\\\- ]+(\S+:\S+)', line)
        if m:
            p = m[1].split(':')
            if not p[0].startswith(OWN):
                found[(p[0], p[1], p[-2])].add(p[-1])
    return found


def read_pom(repo, g, a, v):
    path = os.path.join(repo, *g.split('.'), a, v, f'{a}-{v}.pom')
    try:
        text = open(path, 'rb').read()
        return ET.fromstring(re.sub(rb'\sxmlns(:\w+)?="[^"]*"|\sxsi:\w+="[^"]*"', b'', text))
    except (OSError, ET.ParseError):
        return None


def source_repo(repo, g, a, v, depth=0):
    """Return owner/name in lower case from the pom or one of its parents."""
    for prefix, name in KNOWN.items():
        if g.startswith(prefix):
            return name
    pom = read_pom(repo, g, a, v)
    if pom is None or depth > 6:
        return None
    urls = ' '.join(pom.findtext(t) or '' for t in ('scm/url', 'scm/connection', 'url'))
    m = re.search(HOSTS + r'[/:]+([\w.-]+/)?([\w.-]+?)(?:\.git)?(?=[/\s;#?]|$)', urls)
    if m:
        return ((m[1] or 'apache/') + m[2]).lower()
    parent = pom.find('parent')
    if parent is None:
        return None
    return source_repo(repo, *(parent.findtext(t) for t in ('groupId', 'artifactId', 'version')), depth + 1)


def key(version):
    k = [int(x) for x in re.findall(r'\d+', re.split(r'[-_+](?=[A-Za-z])', version)[0])][:5]
    while k and k[-1] == 0:
        k.pop()
    return k


def affected(events, version):
    v, inside = key(version), False
    flat = [(key(x), kind) for e in events for kind, x in e.items() if isinstance(x, str)]
    for x, kind in sorted(flat, key=lambda t: (t[0], t[1] != 'introduced')):
        if kind == 'introduced' and v >= x:
            inside = True
        elif (kind == 'fixed' and v >= x) or (kind == 'last_affected' and v > x):
            inside = False
    return inside


def version_ranges(rng):
    """OSV keeps the version numbers next to the commit hashes, in one of two shapes."""
    events = (rng.get('database_specific') or {}).get('extracted_events') or []
    nested = [e['range'] for e in events if isinstance(e, dict) and 'range' in e]
    return nested or ([events] if events else [])


def main():
    tree, git_zip, maven_repo = sys.argv[1:4]
    deps = read_tree(tree)
    repos, unknown = collections.defaultdict(list), []
    for gav in deps:
        name = source_repo(os.path.expanduser(maven_repo), *gav)
        repos[name].append(gav) if name else unknown.append(gav)
    hits = collections.defaultdict(set)
    with zipfile.ZipFile(git_zip) as z:
        for entry in z.namelist():
            d = json.loads(z.read(entry))
            packages = [a.get('package') or {} for a in d.get('affected', [])]
            if d.get('withdrawn') or any(p.get('ecosystem', '').startswith('Maven') for p in packages):
                continue  # osv-scan.py covers these
            for rng in (r for a in d.get('affected', []) for r in a.get('ranges', [])):
                name = '/'.join((rng.get('repo') or '').lower().removesuffix('/').removesuffix('.git').split('/')[-2:])
                ranges = version_ranges(rng) if name in repos else []
                for g, a, v in repos[name] if ranges else []:
                    if any(affected(e, v) for e in ranges):
                        fixed = sorted({e['fixed'] for r in ranges for e in r
                                        if isinstance(e.get('fixed'), str) and '.' in e['fixed']})
                        text = (d.get('summary') or d.get('details', '')).replace('\n', ' ')[:130]
                        hits[(name, v)].add((d['id'], ' '.join(fixed), text))
    for (name, v), found in sorted(hits.items()):
        arts = sorted(a for g, a, v2 in repos[name] if v2 == v)
        scopes = sorted({s for gav in repos[name] if gav[2] == v for s in deps[gav]})
        print(f'\n{name} {v} [{", ".join(scopes)}] {", ".join(arts)[:200]}')
        for i, fixed, text in sorted(found):
            print(f'    {i}  fixed in {fixed or "?"}  {text}')
    print(f'\n{len(hits)} libraries with hits, {len(unknown)} without a known repository', file=sys.stderr)


if __name__ == '__main__':
    main()
