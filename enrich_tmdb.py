#!/usr/bin/env python3
"""Match Film Index titles to TMDB; collect audience scores using a private token."""
import argparse, json, os, re, time, unicodedata, urllib.request, urllib.parse, urllib.error
from pathlib import Path
ROOT=Path(__file__).resolve().parent
OUT=ROOT/'tmdb-ratings.json'
STATE=ROOT/'tmdb-progress.json'
def read(p,default):
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else default
def write(p,data):
    temp=p.with_suffix('.tmp')
    temp.write_text(json.dumps(data,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')
    temp.replace(p)
def norm(s):
    return ''.join(c for c in unicodedata.normalize('NFKC',s).casefold() if c.isalnum())
def select(f,results):
    valid={r['id']:r for r in results if isinstance(r.get('id'),int) and
        str(r.get('release_date',''))[:4]==str(f[1]) and
        norm(f[0]) in {norm(r.get('title') or ''),norm(r.get('original_title') or '')}}
    if len(valid)!=1:return None
    r=next(iter(valid.values()))
    votes=r.get('vote_count')
    score=r.get('vote_average')
    if not isinstance(votes,int) or votes<0 or not isinstance(score,(float,int)) or not 0<=score<=10:return None
    return {'id':r['id'],'rating':round(score,3),'votes':votes}
def search(title,year,token):
    base='https://api.themoviedb.org/3/search/movie'
    def page(n):
        params=urllib.parse.urlencode({'query':title,'primary_release_year':year,'include_adult':'false','language':'en-GB','page':n})
        req=urllib.request.Request(base+'?'+params,headers={'Authorization':'Bearer '+token,'Accept':'application/json','User-Agent':'FilmIndexUK/1.0'})
        for attempt in range(6):
            try:
                with urllib.request.urlopen(req,timeout=30) as resp:return json.load(resp)
            except (urllib.error.HTTPError,urllib.error.URLError,TimeoutError) as exc:
                if isinstance(exc,urllib.error.HTTPError) and exc.code not in (429,500,502,503,504):raise
                if attempt==5:raise
                wait=exc.headers.get('Retry-After','') if isinstance(exc,urllib.error.HTTPError) else ''
                time.sleep(max(2**attempt,int(wait) if wait.isdigit() else 0))
    data=page(1)
    # Avoid falsely unique matches when too many pages would be required.
    if data.get('total_pages',0)>5:return []
    results=data['results']
    for n in range(2,data.get('total_pages',0)+1):
        time.sleep(.3);results.extend(page(n)['results'])
    return results
def selftest():
    f=['Example',2000]
    row={'id':123,'title':'Example','original_title':'Example','release_date':'2000-01-01','vote_average':7.2,'vote_count':50}
    assert select(f,[row])=={'id':123,'rating':7.2,'votes':50}
    assert select(f,[row,dict(row,id=124)]) is None
    assert select(f,[dict(row,release_date='2001-01-01')]) is None
    assert select(f,[dict(row,vote_average=0,vote_count=0)])['votes']==0
def main():
    p=argparse.ArgumentParser()
    p.add_argument('--minutes',type=int,default=45)
    p.add_argument('--limit',type=int,default=0)
    p.add_argument('--self-test',action='store_true')
    args=p.parse_args()
    selftest()
    if args.self_test:return
    token=os.environ.get('TMDB_READ_TOKEN','').strip()
    if not token:raise SystemExit('Missing TMDB_READ_TOKEN GitHub Actions secret.')
    html=(ROOT/'index.html').read_text(encoding='utf-8')
    films=json.loads(re.search(r'<script type="application/json" id="catalogue">(.*?)</script>',html,re.S)[1])
    ratings=read(OUT,{})
    done=set(read(STATE,[]))|ratings.keys()
    pending=[f for f in films if f[6] not in done and isinstance(f[1],int)]
    pending.sort(key=lambda f:(f[2] is None,-(f[2] or 0),f[0]))
    if args.limit:pending=pending[:args.limit]
    start=time.monotonic()
    try:
        for i,f in enumerate(pending):
            if time.monotonic()-start>=args.minutes*60:break
            if f[6] in done:continue
            match=select(f,search(f[0],f[1],token))
            if match:ratings[f[6]]=match
            done.add(f[6])
            if i%50==0:
                write(OUT,ratings);write(STATE,sorted(done))
                print(f'Checked {len(done)} keys; matched {len(ratings)}',flush=True)
            time.sleep(.3)
    finally:
        write(OUT,ratings);write(STATE,sorted(done))
    print(f'Checked {len(done)} keys; matched {len(ratings)}',flush=True)
if __name__=='__main__':main()
