import json,random,hashlib
from pathlib import Path
import torch
from safetensors.torch import load_file
from train import LM,Tok,BOS,EOS,C
R=Path(__file__).resolve().parent
O=R/'evidence'

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 torch.set_num_threads(2);torch.set_num_interop_threads(1);torch.manual_seed(20261203);torch.use_deterministic_algorithms(True)
 r=json.loads((O/'result.json').read_text()); w=R/'lumi-native-002.safetensors';assert sha(w)==r['checkpoint_sha256'];t=Tok(json.loads((O/'tokenizer.json').read_text())['merges']);m=LM(t.v);m.load_state_dict(load_file(str(w)),strict=True);m.eval()
 rng=random.Random(20261203);fields={'material':['wood','steel','glass','paper'],'size':['small','medium','large'],'shelf':['upper','lower','middle']};keys=list(fields);cases=[]
 for j in range(30):
  facts={k:rng.choice(v) for k,v in fields.items()};field=keys[j%3];order=keys.copy();rng.shuffle(order)
  for variant in range(2):
   f=facts.copy();values=fields[field]
   if variant:f[field]=values[(values.index(f[field])+1)%len(values)]
   record='; '.join(k+'='+f[k] for k in order)
   for form in ('original','reworded'):
    prompt=f'Item {200+j:03d}: {record}.\nFind {field}:' if form=='original' else f'Object {200+j:03d}: {record}.\nWhat is its {field}? Answer:'
    cases.append({'pair':j,'variant':variant,'form':form,'field':field,'prompt':prompt,'expected':' '+f[field]})
 assert len(cases)==120 and len({c['prompt'] for c in cases})==120
 (O/'audit-cases.json').write_text(json.dumps(cases,indent=2)+'\n')
 with torch.no_grad():
  for c in cases:
   seq=[BOS]+t.encode(c['prompt']);g=[]
   for _ in range(12):
    z=int(m(torch.tensor([seq]))[0,-1].argmax());seq.append(z);g.append(z)
    if z==EOS or len(seq)>=C:break
   c['generated_ids']=g;c['expected_ids']=t.encode(c['expected'])+[EOS];c['generated']=t.decode(g);c['exact']=g==c['expected_ids']
 summary={}
 for form in ('original','reworded'):
  rows=[c for c in cases if c['form']==form];correct=sum(c['exact'] for c in rows);pairs=sum(all(c['exact'] for c in rows if c['pair']==p) for p in range(30));summary[form]={'correct':correct,'total':len(rows),'pairs_correct':pairs,'pairs_total':30,'pass':correct>=(54 if form=='original' else 42) and pairs>=(27 if form=='original' else 21)}
 result={'experiment':'LUMI-NATIVE-002-AUDIT-001','checkpoint_sha256':sha(w),'protocol_sha256':sha(R/'AUDIT_PROTOCOL.md'),'runner_sha256':sha(Path(__file__)),'cases_sha256':sha(O/'audit-cases.json'),'summary':summary,'outputs':cases,'weights_changed':False,'commercial_qualified':False};(O/'audit-result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(summary,indent=2))
if __name__=='__main__':main()
