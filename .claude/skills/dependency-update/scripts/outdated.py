#!/usr/bin/env python3
"""List third-party versions in the root pom that are behind Maven Central.

Usage: outdated.py [pom.xml]
Output, tab separated: level, current, latest in the same major, latest, property or "inline", coordinates
"""
import concurrent.futures as cf
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET

NS = '{http://maven.apache.org/POM/4.0.0}'
OWN = ('com.docbyte', 'org.nuxeo')
PRE = re.compile(r'(?i)(alpha|beta|cr\d|rc|[-.]m\d|milestone|snapshot|preview|[-.]pre|[-.]ea|[-.]b\d|dev|atlassian|redhat|jboss|incubating|[-.]next)')


def key(v):
    return [int(x) for x in re.findall(r'\d+', re.split(r'[-+](?=[A-Za-z])', v)[0])]


def text(e, tag, default=''):
    x = e.find(NS + tag)
    return x.text.strip() if x is not None and x.text else default


def latest(ga):
    g, a = ga
    url = f'https://repo1.maven.org/maven2/{g.replace(".", "/")}/{a}/maven-metadata.xml'
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'dep-check'})
        root = ET.fromstring(urllib.request.urlopen(req, timeout=60).read())
    except Exception as e:  # not on Central, or a network problem: report it, don't hide it
        return ga, None, str(e)
    return ga, [v.text for v in root.iter('version')], ''


def main():
    root = ET.parse(sys.argv[1] if len(sys.argv) > 1 else 'pom.xml').getroot()
    props = {p.tag.replace(NS, ''): (p.text or '').strip() for p in root.find(NS + 'properties')}
    found = {}
    for tag in ('dependency', 'plugin', 'extension'):
        for e in root.iter(NS + tag):
            g, a, v = text(e, 'groupId', 'org.apache.maven.plugins'), text(e, 'artifactId'), text(e, 'version')
            if not v or g.startswith(OWN):
                continue
            m = re.fullmatch(r'\$\{(.+)\}', v)
            found.setdefault((g, a, props.get(m[1], v) if m else v), m[1] if m else 'inline')
    with cf.ThreadPoolExecutor(16) as ex:
        meta = {ga: (vs, err) for ga, vs, err in ex.map(latest, {(g, a) for g, a, _ in found})}
    rows, failed = {}, []
    for (g, a, cur), where in found.items():
        vs, err = meta[(g, a)]
        if not vs:
            failed.append(f'{g}:{a}:{cur} ({err})')
            continue
        # keep the same flavour, for example 33.4.8-jre or 1.3.3.Final
        flavour = re.search(r'[-.](jre|android|Final|GA|jakarta|java\d+)$', cur)
        ok = [v for v in vs if not PRE.search(v) and key(v) and key(v)[0] < 20000000]
        if flavour:
            ok = [v for v in ok if v.endswith(flavour[0])] or ok
        if not ok or not key(cur):
            continue
        new = max(ok, key=key)
        same = max((v for v in ok if key(v)[0] == key(cur)[0]), key=key, default=cur)
        if key(new) <= key(cur):
            continue
        k, c = key(new), key(cur)
        level = 'major' if k[0] != c[0] else 'minor' if k[1:2] != c[1:2] else 'patch'
        rows.setdefault((level, cur, same, new, where), []).append(f'{g}:{a}')
    for r, gas in sorted(rows.items(), key=lambda x: ('patch minor major'.split().index(x[0][0]), x[1][0])):
        print('\t'.join(r), gas[0] + (f' (+{len(gas) - 1})' if len(gas) > 1 else ''), sep='\t')
    print(f'\n{len(found)} versions checked, {sum(map(len, rows.values()))} behind', file=sys.stderr)
    for f in failed:
        print('not found on Maven Central:', f, file=sys.stderr)


if __name__ == '__main__':
    main()
