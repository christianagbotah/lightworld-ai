"""Frozen LUMI-NATIVE-003: narrow synthetic extraction and transfer research."""
import hashlib,json,random,resource,time,importlib.util
from pathlib import Path
import torch
from torch.nn import functional as F
from safetensors.torch import load_file,save_file
R=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('native002_arch',R/'baseline002/train.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
LM,Tok,BOS,EOS,PAD,UNK,C,state,enc=(getattr(base,n) for n in ('LM','Tok','BOS','EOS','PAD','UNK','C','state','enc'))
SEED=20261204; STEPS=1200
FIELDS={'material':['wood','steel','glass','paper'],'size':['small','medium','large'],'shelf':['upper','lower','middle']}
FORMS={'familiar':'Item {id}: {record}.\nFind {field}:','train2':'Object {id}: {record}.\nWhat is its {field}? Answer:','train3':'Inventory {id}: {record}.\nWhich {field} is listed? Reply:','validation_new':'Record {id}: {record}.\nGive its {field}:','novel1':'Item {id}: {record}.\nReport its {field}:','novel2':'Object {id}: {record}.\nAnswer with the {field}:'}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,x):p.write_text(json.dumps(x,indent=2,allow_nan=False)+'\n')
def corpus():
 rng=random.Random(SEED);data={};fields=list(FIELDS)
 for split,first,n,forms in [('train',1000,180,('familiar','train2','train3')),('validation',2000,30,('familiar','validation_new')),('test',3000,30,('familiar','novel1','novel2'))]:
  rows=[]
  for j in range(n):
   entity=first+j;f=fields[j%3];facts={k:rng.choice(v) for k,v in FIELDS.items()};order=fields.copy();rng.shuffle(order)
   for variant in (0,1):
    pair=facts.copy();values=FIELDS[f]
    if variant:pair[f]=values[(values.index(pair[f])+1)%len(values)]
    record='; '.join(k+'='+pair[k] for k in order)
    for form in forms:rows.append({'id':f'{entity}-{variant}-{form}','group':entity,'variant':variant,'form':form,'field':f,'prompt':FORMS[form].format(id=entity,record=record,field=f),'answer':' '+pair[f]})
  data[split]=rows
 assert [len(data[k]) for k in ('train','validation','test')]==[1080,120,180]
 gs=[{r['group'] for r in rows} for rows in data.values()];assert all(not a&b for i,a in enumerate(gs) for b in gs[i+1:])
 assert len({r['prompt'] for rows in data.values() for r in rows})==1380
 return data
@torch.no_grad()
def score(model,rows,tok):
 model.eval();out=[]
 for row in rows:
  seq=[BOS]+tok.encode(row['prompt']);target=tok.encode(row['answer'])+[EOS];g=[]
  assert len(seq)+len(target)<=C
  for _ in range(12):
   z=int(model(torch.tensor([seq]))[0,-1].argmax());g.append(z);seq.append(z)
   if z==EOS or len(seq)>=C:break
  out.append({'id':row['id'],'group':row['group'],'variant':row['variant'],'form':row['form'],'expected':row['answer'],'generated':tok.decode(g),'expected_ids':target,'generated_ids':g,'exact':g==target})
 forms={}
 for f in sorted({r['form'] for r in out}):
  rowsf=[r for r in out if r['form']==f];groups={r['group'] for r in rowsf}
  forms[f]={'correct':sum(r['exact'] for r in rowsf),'total':len(rowsf),'pairs_correct':sum(all(r['exact'] for r in rowsf if r['group']==group) for group in groups),'pairs_total':len(groups)}
 return {'forms':forms,'correct':sum(r['exact'] for r in out),'total':len(out),'outputs':out}
def main():
 out=R/'evidence';out.mkdir(exist_ok=False)
 torch.set_num_threads(2);torch.set_num_interop_threads(1);torch.manual_seed(SEED);torch.use_deterministic_algorithms(True)
 data=corpus();write(out/'corpus.json',data)
 baseline=R/'baseline002/lumi-native-002.safetensors';assert sha(baseline)=='5ba8c06cbad4c4a8794ecc85d8a4c5890b7321548ff18fddb1a2af176e5d871b'
 oldtok=Tok(json.loads((R/'baseline002/evidence/tokenizer.json').read_text())['merges']);old=LM(oldtok.v);old.load_state_dict(load_file(str(baseline)),strict=True);baseline_test=score(old,data['test'],oldtok)
 torch.manual_seed(SEED);t=Tok.fit(data['train']);write(out/'tokenizer.json',{'merges':t.m,'vocab':t.v,'reserved':[PAD,BOS,EOS,UNK]})
 model=LM(t.v);initial=state(model);before=score(model,data['test'],t)
 x,rec=enc(data['train'],t);mask=torch.zeros_like(x[:,1:],dtype=torch.float32)
 for i,(_,p,a) in enumerate(rec):mask[i,len(p)-1:len(p)+len(a)-1]=1
 g=torch.Generator().manual_seed(SEED+1);opt=torch.optim.AdamW(model.parameters(),lr=.002,weight_decay=.01);losses=[];start=time.monotonic()
 for i in range(STEPS):
  model.train();indices=torch.randint(len(x),(16,),generator=g);b=x[indices];y=b[:,1:];weights=(y!=PAD).float()*(1+4*mask[indices]);ce=F.cross_entropy(model(b[:,:-1]).flatten(0,1),y.flatten(),reduction='none').view_as(y);loss=(ce*weights).sum()/weights.sum();assert torch.isfinite(loss);opt.zero_grad(set_to_none=True);loss.backward();torch.nn.utils.clip_grad_norm_(model.parameters(),1.);opt.step();losses.append(float(loss.detach()))
  if (i+1)%200==0:print(i+1,sum(losses[-200:])/200,flush=True)
 seconds=time.monotonic()-start;val=score(model,data['validation'],t);test=score(model,data['test'],t);final=state(model)
 w=R/'lumi-native-003.safetensors';save_file({k:v.detach().clone().contiguous() for k,v in model.state_dict().items()},str(w));restored=LM(t.v);restored.load_state_dict(load_file(str(w)),strict=True);model.eval();restored.eval()
 with torch.no_grad():same=state(restored)==final and torch.equal(model(x[:2,:-1]),restored(x[:2,:-1]))
 a=test['forms'];b=baseline_test['forms'];gates={'familiar_exact':a['familiar']['correct']>=51,'familiar_pair':a['familiar']['pairs_correct']>=24,'each_novel_exact':all(a[k]['correct']>=45 for k in ('novel1','novel2')),'each_novel_pair':all(a[k]['pairs_correct']>=21 for k in ('novel1','novel2')),'novel_improvement':sum(a[k]['correct']-b[k]['correct'] for k in ('novel1','novel2'))>=12,'weights_changed':initial!=final,'reload_exact':same}
 result={'experiment':'LUMI-NATIVE-003','scope':'synthetic inventory extraction; not general intelligence','pretrained_weights_used':False,'commercial_qualified':False,'seed':SEED,'steps':STEPS,'parameters':sum(p.numel() for p in model.parameters()),'vocab':t.v,'torch':str(torch.__version__),'baseline002':baseline_test,'initial003':before,'validation003':val,'test003':test,'gates':gates,'all_gates_passed':all(gates.values()),'losses':losses,'training_seconds':seconds,'peak_rss_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'initial_tensor_sha256':initial,'final_tensor_sha256':final,'checkpoint_sha256':sha(w),'checkpoint_bytes':w.stat().st_size,'corpus_sha256':sha(out/'corpus.json'),'tokenizer_sha256':sha(out/'tokenizer.json'),'runner_sha256':sha(R/'train.py'),'protocol_sha256':sha(R/'PREREGISTRATION.md'),'baseline_code_sha256':sha(R/'baseline002/train.py'),'baseline_checkpoint_sha256':sha(baseline)}
 write(out/'result.json',result);print(json.dumps({'baseline':b,'new':a,'gates':gates,'seconds':seconds},indent=2),flush=True)
if __name__=='__main__':main()
