import json,re,sys,glob,os
R=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))+'/'
def split(id):
    d=R+f'analysis-team/work/{id}/'
    f=d+'batch-12.json'
    if not os.path.exists(f): return
    a=json.load(open(f))
    if len(a)>15:
        n=lambda x:int(x['id'].rsplit('-q',1)[1])
        json.dump([x for x in a if n(x)<=22],open(f,'w'),ensure_ascii=False,indent=1)
        json.dump([x for x in a if n(x)>22],open(d+'batch-23.json','w'),ensure_ascii=False,indent=1)
def fix(id):
    for f in glob.glob(R+f'analysis-team/work/{id}/batch-*.json'):
        d=json.load(open(f))
        for x in d:
            for k in('stem',):
                x[k]=re.sub(r'(?<!\\)\\[ ;,!]',' ',x[k])
            x['choices']=[re.sub(r'(?<!\\)\\[ ;,!]',' ',c) for c in x.get('choices',[])]
        json.dump(d,open(f,'w'),ensure_ascii=False,indent=1)
def apply(ids,when):
    p=R+'data/math/problems.src.json'; d=json.load(open(p)); idx={x['id']:i for i,x in enumerate(d)}; n=0
    for id in ids:
        for f in sorted(glob.glob(R+f'analysis-team/work/{id}/batch-*.json')):
            for x in json.load(open(f)):
                n+=1
                if x['id'] in idx: d[idx[x['id']]]=x
                else: d.append(x)
    json.dump(d,open(p,'w'),ensure_ascii=False,indent=1)
    q=json.load(open(R+'analysis-team/queue.json'))
    for i in q['items']:
        if i['id'] in ids:
            i['status']='done'; i['finished_at']=when
            for k in('owner','claimed_at','next_no'): i.pop(k,None)
    json.dump(q,open(R+'analysis-team/queue.json','w'),ensure_ascii=False,indent=1)
    print('applied',n)
if __name__=='__main__':
    c=sys.argv[1]
    if c=='split':
        [split(i) for i in sys.argv[2:]]
    if c=='fix': [fix(i) for i in sys.argv[2:]]
    if c=='apply': apply(sys.argv[3:],sys.argv[2])
