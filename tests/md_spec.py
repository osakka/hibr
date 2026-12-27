#!/usr/bin/env python3
"""The md module against the CommonMark spec and GitHub's extensions.

tests/md/commonmark.json is the CommonMark 0.31.2 spec's examples, run with
the extensions off (md html -c), as cmark-gfm runs them. tests/md/gfm.json
is the extension examples from the GFM 0.29 spec -- tables, strikethrough,
extended autolinks, task lists, the tag filter -- run with them on. Both
specs are CC-BY-SA 4.0, by John MacFarlane and GitHub respectively.

Output is compared byte for byte, not normalised. And every example is written
once more with -s, with what a hostile person would type beside it, and read by
Python's own HTML parser: nothing but markdown's own elements and attributes may
be in it, and no address but http, https and mailto. Usage:
    tests/md_spec.py [-v] [--section NAME] [--example N] [--shell PATH]
"""
import argparse, json, os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


TAGS = set('p br hr h1 h2 h3 h4 h5 h6 em strong del code pre blockquote ul ol li '
           'table thead tbody tr th td a img input'.split())
ATTRS = {'a': {'href', 'title'}, 'img': {'src', 'alt', 'title'}, 'ol': {'start'},
         'code': {'class'}, 'th': {'align'}, 'td': {'align'},
         'input': {'type', 'checked', 'disabled'}}
HOSTILE = [
    '[x](javascript:a)', '[x](JaVaScRiPt:a)', '[x](jav&#x61;script:a)', '[x](java\\script:a)',
    '[x](<\x01javascript:a>)', '[x](<java\tscript:a>)', '![x](data:text/html,a)', '[x](/a)', '[x](//a)',
    '[x][r]\n\n[r]: vbscript:a', '<javascript:a>', '[x](http:"onmouseover=a)', '[x](http://a "\\"onload=\'a")',
    '<b onclick=a>x</b>', '<svg/onload=a>', '<!-- a --><script>a</script>', '<?a?>', '<![CDATA[<b>]]>',
    '<div>\n<img src=x onerror=a>\n\n</div>', '```"><script>\na\n```', '> <iframe>\n> a', '- <style>\n  a',
    '| <b> |\n|---|\n| [x](javascript:a) |', '![<b>"x"](file:///a)', '[![x](data:a)](javascript:a)',
]


class Foreign(HTMLParser):
    """What is in a piece of HTML that markdown never writes."""
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.bad = []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag not in TAGS:
            self.bad.append(tag)
        for k, v in attrs:
            if k not in ATTRS.get(tag, ()):
                self.bad.append('%s %s' % (tag, k))
            if k in ('href', 'src') and not (v or '').lower().startswith(('http:', 'https:', 'mailto:')):
                self.bad.append('%s=%s' % (k, v))

    def handle_comment(self, data):
        self.bad.append('comment ' + data)

    def handle_decl(self, data):
        self.bad.append('decl ' + data)

    handle_pi = unknown_decl = handle_decl


def run(shell, md, gfm, safe=False):
    mods = os.environ.get('HIBR_TESTMODS') or ROOT + '/build/mods'
    so = os.environ.get('MD_SO', mods + '/md.so')
    cmd = 'mod load %s; md html%s' % (so, ('' if gfm else ' -c') + (' -s' if safe else ''))
    p = subprocess.run([shell, '-c', cmd], input=md.encode(), capture_output=True,
                       timeout=10)
    return p.stdout.decode(errors='replace'), p.returncode, p.stderr.decode(errors='replace')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-v', action='store_true')
    ap.add_argument('--section')
    ap.add_argument('--example', type=int)
    ap.add_argument('--shell', default=os.environ.get('HIBR') or
                    os.path.join(ROOT, 'build', 'hibr'))
    a = ap.parse_args()
    suites = [('CommonMark 0.31.2', 'commonmark.json', False),
              ('GFM extensions', 'gfm.json', True)]
    total = bad = 0
    for title, f, gfm in suites:
        ex = json.load(open(os.path.join(HERE, 'md', f)))
        if a.section:
            ex = [e for e in ex if e['section'] == a.section]
        if a.example:
            ex = [e for e in ex if e['example'] == a.example]
        if not ex:
            continue
        with ThreadPoolExecutor(8) as pool:
            got = list(pool.map(lambda e: run(a.shell, e['markdown'], gfm), ex))
        fails = {}
        for e, (out, rc, err) in zip(ex, got):
            ok = rc == 0 and out == e['html'] and not err
            if not ok:
                fails.setdefault(e['section'], []).append(e['example'])
                if a.v:
                    print('--- %s example %d (%s)' % (title, e['example'], e['section']))
                    print('markdown:', repr(e['markdown']))
                    print('expected:', repr(e['html']))
                    print('got:     ', repr(out), err.strip())
        n = len(ex)
        nb = sum(len(v) for v in fails.values())
        total += n
        bad += nb
        print('%s: %d of %d pass' % (title, n - nb, n))
        for s, v in sorted(fails.items(), key=lambda x: -len(x[1])):
            print('  %-40s %3d  %s' % (s, len(v), ' '.join(map(str, v[:12]))))
    if not a.section and not a.example:
        mds = HOSTILE + [e['markdown'] for _, f, _ in suites
                         for e in json.load(open(os.path.join(HERE, 'md', f)))]
        with ThreadPoolExecutor(8) as pool:
            got = list(pool.map(lambda m: run(a.shell, m, True, True), mds))
        nb = 0
        for m, (out, rc, err) in zip(mds, got):
            f = Foreign(out).bad
            if rc or err or f:
                nb += 1
                print('--- not safe: %r\n    %r\n    %s %s' % (m, out, f, err.strip()))
        print('Safe (-s): %d of %d hold nothing foreign' % (len(mds) - nb, len(mds)))
        total += len(mds)
        bad += nb
    print('%d passed, %d failed' % (total - bad, bad))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
# reads: tests/md
