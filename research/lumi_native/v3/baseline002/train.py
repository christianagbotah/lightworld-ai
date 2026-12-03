import hashlib,json,math,random,resource,time
from pathlib import Path
from collections import Counter
import torch
from torch import nn
from torch.nn import functional as F
from safetensors.torch import save_file,load_file
S=20261202; D=64; H=4; C=128; PAD,BOS,EOS,UNK=range(256,260)
R=Path(__file__).resolve().parent
O=R/'evidence'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,x):p.write_text(json.dumps(x,indent=2,allow_nan=False)+'\n')
def corpus():
 r=random.Random(S); ids=list(range(160));r.shuffle(ids); data={}
 for name,groups in [('train',ids[:120]),('validation',ids[120:140]),('test',ids[140:])]:
  rows=[]
  for i in groups:
   f={'material':r.choice(['wood','steel','glass','paper']),'size':r.choice(['small','medium','large']),'shelf':r.choice(['upper','lower','middle'])};k=list(f);r.shuffle(k);record='; '.join(a+'='+f[a] for a in k)
   for field,value in f.items():rows.append({'id':f'{i:03d}-{field}','group':i,'prompt':f'Item {i:03d}: {record}.\nFind {field}:','answer':' '+value})
  data[name]=rows
 gs=[{x['group'] for x in rows} for rows in data.values()];assert all(not a&b for i,a in enumerate(gs) for b in gs[i+1:]);assert len({x['prompt'] for rows in data.values() for x in rows})==480
 return data
def merge(s,a,b,c):
 o=[];i=0
 while i<len(s):
  if i+1<len(s) and s[i]==a and s[i+1]==b:o.append(c);i+=2
  else:o.append(s[i]);i+=1
 return o
class Tok:
 def __init__(self,merges):
  self.m=merges;self.v=260+len(merges);self.b={i:bytes([i]) for i in range(256)}
  for a,b,c in merges:self.b[c]=self.b[a]+self.b[b]
 @classmethod
 def fit(cls,rows):
  seqs=[list(r[k].encode()) for r in rows for k in ('prompt','answer')];m=[]
  for c in range(260,320):
   counts=Counter(p for s in seqs for p in zip(s,s[1:]));a,b=min(counts,key=lambda p:(-counts[p],p))
   if counts[a,b]<2:break
   m.append((a,b,c));seqs=[merge(s,a,b,c) for s in seqs]
  return cls(m)
 def encode(self,s):
  a=list(s.encode())
  for x,y,z in self.m:a=merge(a,x,y,z)
  return a
 def decode(self,s):return b''.join(self.b[i] for i in s if i in self.b).decode(errors='replace')
def enc(rows,t):
 rec=[]
 for r in rows:
  p=[BOS]+t.encode(r['prompt']);a=t.encode(r['answer'])+[EOS];assert len(p+a)<=C and t.decode(p+a)==r['prompt']+r['answer'];rec.append((r['id'],p,a))
 n=max(len(p+a) for _,p,a in rec);return torch.tensor([p+a+[PAD]*(n-len(p+a)) for _,p,a in rec]),rec
class Block(nn.Module):
 def __init__(self):
  super().__init__();self.n=nn.LayerNorm(D);self.qkv=nn.Linear(D,3*D);self.o=nn.Linear(D,D);self.n2=nn.LayerNorm(D);self.ff=nn.Sequential(nn.Linear(D,4*D),nn.GELU(),nn.Linear(4*D,D))
 def forward(self,x):
  b,n,d=x.shape;q,k,v=self.qkv(self.n(x)).view(b,n,3,H,d//H).permute(2,0,3,1,4).unbind(0);x=x+self.o(F.scaled_dot_product_attention(q,k,v,is_causal=True).transpose(1,2).reshape(b,n,d));return x+self.ff(self.n2(x))
class LM(nn.Module):
 def __init__(self,v):
  super().__init__();self.emb=nn.Embedding(v,D);self.pos=nn.Embedding(C,D);self.layers=nn.Sequential(Block(),Block());self.n=nn.LayerNorm(D);self.head=nn.Linear(D,v,bias=False)
  for m in self.modules():
   if isinstance(m,(nn.Embedding,nn.Linear)):
    nn.init.normal_(m.weight,std=.02)
    if getattr(m,'bias',None) is not None:nn.init.zeros_(m.bias)
  self.head.weight=self.emb.weight
 def forward(self,x):return self.head(self.n(self.layers(self.emb(x)+self.pos(torch.arange(x.shape[1])))))
def state(m):
 h=hashlib.sha256()
 for k,v in sorted(m.state_dict().items()):h.update(k.encode()+b'\0');h.update(v.detach().contiguous().numpy().tobytes())
 return h.hexdigest()
@torch.no_grad()
def evaluate(m,x,rec,t):
 m.eval();loss=0;count=0;outputs=[]
 for b in x.split(32):
  y=b[:,1:];loss+=F.cross_entropy(m(b[:,:-1]).flatten(0,1),y.flatten(),ignore_index=PAD,reduction='sum').item();count+=int((y!=PAD).sum())
 for id,p,a in rec:
  seq=p.copy();gen=[]
  for _ in range(12):
   z=int(m(torch.tensor([seq]))[0,-1].argmax());gen.append(z);seq.append(z)
   if z==EOS or len(seq)>=C:break
  outputs.append({'id':id,'expected_ids':a,'generated_ids':gen,'expected':t.decode(a),'generated':t.decode(gen),'exact':gen==a})
 return {'loss':loss/count,'perplexity':math.exp(loss/count),'tokens':count,'correct':sum(o['exact'] for o in outputs),'total':len(outputs),'outputs':outputs}
def main():
 O.mkdir();torch.set_num_threads(2);torch.set_num_interop_threads(1);torch.manual_seed(S);torch.use_deterministic_algorithms(True);data=corpus();write(O/'corpus.json',data);t=Tok.fit(data['train']);write(O/'tokenizer.json',{'merges':t.m,'vocab':t.v,'reserved':[PAD,BOS,EOS,UNK]});e={k:enc(rows,t) for k,rows in data.items()};m=LM(t.v);initial=state(m);before={k:evaluate(m,*e[k],t) for k in ('validation','test')};print('initial',before['test']['loss'],before['test']['correct'],flush=True);opt=torch.optim.AdamW(m.parameters(),lr=.002,weight_decay=.01);g=torch.Generator().manual_seed(S+1);x=e['train'][0];losses=[];start=time.monotonic()
 for i in range(500):
  m.train();b=x[torch.randint(len(x),(16,),generator=g)];y=b[:,1:];loss=F.cross_entropy(m(b[:,:-1]).flatten(0,1),y.flatten(),ignore_index=PAD);assert torch.isfinite(loss);opt.zero_grad(set_to_none=True);loss.backward();nn.utils.clip_grad_norm_(m.parameters(),1.);opt.step();losses.append(float(loss.detach()))
  if (i+1)%100==0:print(i+1,sum(losses[-100:])/100,flush=True)
 elapsed=time.monotonic()-start;after={k:evaluate(m,*e[k],t) for k in ('validation','test')};final=state(m);w=R/'lumi-native-002.safetensors';save_file({k:v.detach().clone().contiguous() for k,v in m.state_dict().items()},str(w));n=LM(t.v);n.load_state_dict(load_file(str(w)),strict=True);n.eval();m.eval()
 with torch.no_grad():same=state(n)==final and torch.equal(m(x[:2,:-1]),n(x[:2,:-1]))
 gates={'validation_loss':after['validation']['loss']<.8*before['validation']['loss'],'test_loss':after['test']['loss']<.8*before['test']['loss'],'test_exact_improved':after['test']['correct']>before['test']['correct'],'test_exact_at_least_half':after['test']['correct']>=30,'weights_changed':initial!=final,'reload_exact':same}
 write(O/'result.json',{'experiment':'LUMI-NATIVE-002','parameters':sum(p.numel() for p in m.parameters()),'vocab':t.v,'seed':S,'torch':str(torch.__version__),'device':'cpu','pretrained_weights_used':False,'commercial_qualified':False,'before':before,'after':after,'training_seconds':elapsed,'losses':losses,'first50_mean':sum(losses[:50])/50,'last50_mean':sum(losses[-50:])/50,'gates':gates,'all_gates_passed':all(gates.values()),'initial_tensor_sha256':initial,'final_tensor_sha256':final,'checkpoint_sha256':sha(w),'checkpoint_bytes':w.stat().st_size,'corpus_sha256':sha(O/'corpus.json'),'tokenizer_sha256':sha(O/'tokenizer.json'),'runner_sha256':sha(R/'train.py'),'protocol_sha256':sha(R/'PREREGISTRATION.md'),'peak_rss_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss});print('final',after['test']['loss'],after['test']['correct'],gates,flush=True)
if __name__=='__main__':main()
