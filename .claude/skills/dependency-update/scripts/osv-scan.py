#!/usr/bin/env python3
"""Check the resolved dependencies against OSV and show where each vulnerable jar ships.

Usage: osv-scan.py TREE_FILE [ZIP ...]
  TREE_FILE  output of `mvn dependency:tree -DoutputFile=... -DappendOutput=true`
  ZIP        built server and package zips; used to tell what really ships
Output, tab separated: severity, artifact, where it ships, fixed versions, advisories
"""
import concurrent.futures as cf
import json
import re
import sys
import urllib.request
import zipfile

OWN = ('com.docbyte', 'org.nuxeo')
RANK = ['CRITICAL', 'HIGH', 'MODERATE', 'LOW', '?']


def call(url, data=None):
    req = urllib.request.Request(url, json.dumps(data).encode() if data else None,
                                 {'Content-Type': 'application/json', 'User-Agent': 'dep-check'})
    return json.load(urllib.request.urlopen(req, timeout=90))


def read_tree(path):
    """Return {(group, artifact, version): scopes}."""
    found = {}
    for line in open(path):
        m = re.match(r'^[|+\\\- ]+(\S+:\S+)', line)
        if not m:
            continue
        p = m[1].split(':')
        g, a, v, s = p[0], p[1], p[-2], p[-1]
        if not g.startswith(OWN):
            found.setdefault((g, a, v), set()).add(s)
    return found


def read_zips(paths):
    """Return {jar name without .jar: names of the zips that hold it}."""
    ships = {}
    for path in paths:
        name = re.sub(r'(-package)?-\d.*', '', path.rsplit('/', 1)[-1])
        for n in zipfile.ZipFile(path).namelist():
            if n.endswith('.jar'):
                ships.setdefault(n.rsplit('/', 1)[-1][:-4], set()).add(name)
    return ships


def main():
    deps, ships = read_tree(sys.argv[1]), read_zips(sys.argv[2:])
    gavs = sorted(deps)
    vul = {}
    for i in range(0, len(gavs), 500):
        part = gavs[i:i + 500]
        q = {'queries': [{'package': {'ecosystem': 'Maven', 'name': f'{g}:{a}'}, 'version': v} for g, a, v in part]}
        for gav, r in zip(part, call('https://api.osv.dev/v1/querybatch', q)['results']):
            if r.get('vulns'):
                vul[gav] = [x['id'] for x in r['vulns']]
    ids = sorted({i for v in vul.values() for i in v})
    with cf.ThreadPoolExecutor(12) as ex:
        info = dict(zip(ids, ex.map(lambda i: call('https://api.osv.dev/v1/vulns/' + i), ids)))
    rows = []
    for (g, a, v), advisories in vul.items():
        sev, fixed, names = '?', set(), []
        for i in advisories:
            d = info[i]
            s = d.get('database_specific', {}).get('severity', '?')
            sev = min(sev, s if s in RANK else '?', key=RANK.index)
            names.append(next((x for x in d.get('aliases', []) if x.startswith('CVE')), i))
            for af in d.get('affected', []):
                if af['package']['name'] == f'{g}:{a}':
                    fixed |= {e['fixed'] for r in af.get('ranges', []) for e in r['events'] if 'fixed' in e}
        # the server keeps Tomcat's own jars without a version: catalina.jar, tomcat-coyote.jar
        where = next((ships[n] for n in (f'{a}-{v}', a, a.removeprefix('tomcat-')) if n in ships), set())
        scope = ','.join(sorted(where)) if where else 'not shipped, ' + '/'.join(sorted(deps[(g, a, v)]))
        rows.append((RANK.index(sev), not where, sev, f'{g}:{a}:{v}', scope, ' '.join(sorted(fixed)), ' '.join(names)))
    for r in sorted(rows):
        print('\t'.join(r[2:]))
    shipped = sum(1 for r in rows if not r[1])
    print(f'\n{len(gavs)} artifacts, {len(rows)} vulnerable ({shipped} shipped), {len(ids)} advisories', file=sys.stderr)


if __name__ == '__main__':
    main()
