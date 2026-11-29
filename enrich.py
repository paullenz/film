#!/usr/bin/env python3
"""Resumable Wikidata (CC0) credits enrichment. Python 3 standard library only."""
import argparse,json,re,time,urllib.request,urllib.parse,urllib.error
from pathlib import Path
ROOT=Path(__file__).resolve().parent
HTML=ROOT/'index.html'; CREDITS=ROOT/'credits.json'; STATE=ROOT/'credits-progress.json'
UA='FilmIndexUK/1.0 (https://github.com/paullenz/film; Wikidata CC0 credits enrichment)'
def read(p,default):
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else default
def write(p,obj):
    tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(obj,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8');tmp.replace(p)
def request(url,params,post=False):
    encoded=urllib.parse.urlencode(params).encode()
    req=urllib.request.Request(url if post else url+'?'+encoded.decode(),data=encoded if post else None,headers={'User-Agent':UA,'Accept':'application/json'})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req,timeout=80) as resp:
                obj=json.load(resp)
                if 'error' in obj: raise RuntimeError(str(obj['error']))
                return obj
        except (OSError,ValueError,RuntimeError) as e:
            if isinstance(e,urllib.error.HTTPError) and e.code not in (429,500,502,503,504):raise
            if attempt==3:raise
            retry=e.headers.get('Retry-After','0') if isinstance(e,urllib.error.HTTPError) else '0'
            time.sleep(max(10*2**attempt,int(retry) if retry.isdigit() else 0))
def candidates(batch):
    vals=' '.join(f'({i} {json.dumps(f[0],ensure_ascii=False)}@{lang} {f[1]})' for i,f in enumerate(batch) for lang in ('en','mul'))
    q='''SELECT DISTINCT ?i ?film WHERE {
      VALUES (?i ?label ?year) { '''+vals+''' }
      { ?film rdfs:label ?label } UNION { ?film skos:altLabel ?label } UNION { ?film wdt:P1476 ?label }
      ?film wdt:P577 ?date; wdt:P31/wdt:P279* wd:Q11424 .
      FILTER(YEAR(?date)=?year)
    }'''
    result={}
    for row in request('https://query.wikidata.org/sparql',{'query':q,'format':'json'},True)['results']['bindings']:
        result.setdefault(int(row['i']['value']),set()).add(row['film']['value'].rsplit('/',1)[-1])
    return result
def entities(ids,props):
    result={};ids=list(dict.fromkeys(ids))
    for i in range(0,len(ids),40):
        obj=request('https://www.wikidata.org/w/api.php',{'action':'wbgetentities','ids':'|'.join(ids[i:i+40]),'props':props,'languages':'en|mul','languagefallback':'1','format':'json','maxlag':'5'})
        result.update(obj.get('entities',{}));time.sleep(.5)
    return result
def claims(e,prop):
    return [s for s in e.get('claims',{}).get(prop,[]) if s.get('rank')!='deprecated' and s.get('mainsnak',{}).get('datavalue',{}).get('value',{}).get('id')]
def person(s):return s['mainsnak']['datavalue']['value']['id']
def ordinal(s):
    try:return int(s['qualifiers']['P1545'][0]['datavalue']['value'])
    except (KeyError,IndexError,ValueError,TypeError):return None
def enrich(batch):
    matches=candidates(batch); unique={i:next(iter(ids)) for i,ids in matches.items() if len(ids)==1}
    films=entities(unique.values(),'claims');selected={};people=[]
    for i,qid in unique.items():
        e=films.get(qid,{});ds=list(dict.fromkeys(person(s) for s in claims(e,'P57')))
        cs=claims(e,'P161') or claims(e,'P725')
        cs=sorted(enumerate(cs),key=lambda x:(ordinal(x[1]) is None,ordinal(x[1]) or 0,x[0]))
        top=[];seen=set()
        for _,s in cs:
            if person(s) in seen:continue
            seen.add(person(s));top.append(s)
            if len(top)==4:break
        actors=[person(s) for s in top];ordered=bool(top) and all(ordinal(s) is not None for s in top)
        selected[i]=(qid,ds,actors,ordered);people.extend(ds+actors)
    labels=entities(people,'labels')
    def name(qid):
        l=labels.get(qid,{}).get('labels',{});return (l.get('en') or l.get('mul') or {}).get('value','')
    result={}
    for i,(qid,ds,actors,ordered) in selected.items():
        d=[n for p in ds if (n:=name(p))];a=[n for p in actors if (n:=name(p))]
        if d or a:result[batch[i][6]]={'directors':d,'cast':a,'ordered':ordered,'source':'https://www.wikidata.org/wiki/'+qid}
    return result
def main():
    p=argparse.ArgumentParser();p.add_argument('--limit',type=int,default=0);p.add_argument('--batch-size',type=int,default=35);p.add_argument('--retry-unmatched',action='store_true');p.add_argument('--minutes',type=int,default=0);args=p.parse_args()
    films=json.loads(re.search(r'<script type="application/json" id="catalogue">(.*?)</script>',HTML.read_text(encoding='utf-8'),re.S)[1])
    credits=read(CREDITS,{});done=set(read(STATE,[]))
    pending=[f for f in films if f[6] not in credits and (args.retry_unmatched or f[6] not in done) and isinstance(f[1],int)]
    pending.sort(key=lambda f:(f[2] is None,-(f[2] or 0),f[0]))
    if args.limit:pending=pending[:args.limit]
    started=time.monotonic()
    for i in range(0,len(pending),args.batch_size):
        if args.minutes and time.monotonic()-started>=args.minutes*60:break
        batch=pending[i:i+args.batch_size]
        new=enrich(batch)
        credits.update(new);done.update(f[6] for f in batch)
        write(CREDITS,credits);write(STATE,sorted(done))
        print(f'Checked {len(done)} unique catalogue keys; credits for {len(credits)} films',flush=True)
        time.sleep(3)
if __name__=='__main__':main()
