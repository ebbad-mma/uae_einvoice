"""Parse PINT AE semantic model + syntax binding HTML into TSV."""
import re, html, sys
from html.parser import HTMLParser

class Rows(HTMLParser):
    def __init__(s):
        super().__init__(); s.rows=[]; s.cur=None; s.cell=None
    def handle_starttag(s, t, a):
        a=dict(a)
        if t=='tr' and s_in(s):
            s.cur={'id':a.get('id') or a.get('data-node-id'),'cls':a.get('class',''),'parent':a.get('data-parent-id'),'cells':[]}
        elif t=='td' and s.cur is not None:
            s.cell=[]
        elif t=='a' and s.cell is not None and a.get('href'):
            s.cell.append('')
    def handle_endtag(s, t):
        if t=='td' and s.cur is not None and s.cell is not None:
            s.cur['cells'].append(re.sub(r'\s+',' ',''.join(s.cell)).strip()); s.cell=None
        elif t=='tr' and s.cur is not None:
            s.rows.append(s.cur); s.cur=None
    def handle_data(s, d):
        if s.cell is not None: s.cell.append(d)
def s_in(s): return True

def parse(path):
    p=Rows(); txt=open(path).read(); txt=txt[txt.find('<tbody'):]
    p.feed(txt); return p.rows

mode, path = sys.argv[1], sys.argv[2]
rows=parse(path)
if mode=='sem':
    for r in rows:
        m=re.search(r'indented(\d+)',r['cls']); d=int(m.group(1)) if m else 0
        c=r['cells']
        if len(c)>=6: print('\t'.join([c[1],str(d),r['parent'] or '',c[2],c[3],c[4],c[5]]))
else:
    stack=[]
    for r in rows:
        m=re.search(r'indented(\d+)',r['cls']); d=int(m.group(1))+1 if m else 0
        c=r['cells']
        if len(c)<6: continue
        el=c[5]
        stack=stack[:d]; stack.append(el)
        print('\t'.join([c[1],c[2],c[3],'/'.join(stack)]))
