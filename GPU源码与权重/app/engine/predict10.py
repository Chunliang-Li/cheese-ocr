"""Private inference kit. Full book-page inference runs on Kaggle only.

The local --check mode verifies assets and loads the recognition weights on a
synthetic line only. No text, images or credentials are sent to a service.
"""
from pathlib import Path
import argparse, hashlib, json, os, sys, tempfile, zipfile, subprocess

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
os.environ.setdefault('FLAGS_use_mkldnn','0')
os.environ.setdefault('OMP_NUM_THREADS','2')


def require(ok,msg):
    if not ok:raise ValueError(msg)


def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def config():
    cfg=json.loads((ROOT/'model.json').read_bytes())
    require(cfg['mode'] in ('vote','fusion','tight') and cfg['policy']=='examples','Unsupported model configuration')
    for name,value in cfg['files'].items():
        path=(ROOT/name).resolve();require(path.is_relative_to(ROOT) and digest(path)==value,'Missing or changed file: '+name)
    return cfg


def load(cfg,device):
    import paddle as pd
    import ocr_common as c
    pd.set_device(device)
    if device=='gpu:0':require(pd.is_compiled_with_cuda() and 'T4' in pd.device.cuda.get_device_name(0),'Use a T4 session')
    cs=c.CharSet.from_file(ROOT/'dict.txt',True)
    require(cs.sha256==cfg['dictionary'] and cs.num_classes==18660,'Unexpected dictionary')
    model=c.build_ctc_model(c.arch_from_config(ROOT/'rec.yml'),cs.num_classes,pool_mode='proportional')
    c.load_ctc_weights(model,ROOT/'recognizer.pdparams',allow_nrtr_extras=False);model.eval()
    return model,cs


def decode(model,cs,imgs,mode):
    if mode=='vote':
        from recognize09 import infer
        return infer(model,cs,imgs,mode)
    from refine10 import multimode
    return multimode(model,cs,imgs)[mode]


def check():
    import numpy as np,cv2
    from typeset09 import typeset
    cfg=config();model,cs=load(cfg,'cpu')
    a=np.full((54,370,3),255,np.uint8)
    cv2.putText(a,'Field notes 123',(5,39),cv2.FONT_HERSHEY_SIMPLEX,1.1,(0,0,0),2)
    pred=decode(model,cs,[a],cfg['mode'])
    require(len(pred)==1 and typeset(pred[0]).strip(),'Empty synthetic output')
    print('Verified files and one synthetic line:',cfg['mode'],cfg['files']['recognizer.pdparams'],repr(pred[0]))


def cloud():
    require(sys.platform=='linux' and Path('/kaggle/working').is_dir() and Path('/kaggle/input').is_dir(),
            'Book inference is restricted to Kaggle; use --check for a local synthetic test')


def detect(inputs,cache):
    cloud()
    from page_front import PageFront
    import cv2,numpy as np
    cv2.setNumThreads(1);front=PageFront(ROOT/'models');rows=[]
    for idx,path in enumerate(inputs):
        im=cv2.imdecode(np.frombuffer(path.read_bytes(),np.uint8),cv2.IMREAD_COLOR)
        if im is None:raise ValueError('Could not decode input number '+str(idx+1))
        page=front.process(im);meta=page['meta'];names=[]
        for j,line in enumerate(page['lines']):
            name=f'{idx}-{j}.png';names.append(name)
            if not cv2.imwrite(str(cache/name),line['image']):raise OSError('Failed to cache a line')
        require(len(names)==meta['line_count'],'Detection count disagreement')
        rows.append(dict(meta=meta,crops=names))
    (cache/'meta.json').write_text(json.dumps(rows,allow_nan=False),encoding='utf8')


def write_page(dest,idx,src,meta,texts,cfg):
    from typeset09 import typeset
    require(len(texts)==meta['line_count']==len(meta['lines']),'Recognition count disagreement')
    formatted=[typeset(t,i==0,policy=cfg['policy']) for i,t in enumerate(texts)]
    record=dict(page=idx+1,source=src.name,weight=cfg['files']['recognizer.pdparams'],mode=cfg['mode'],
                rotation=meta['rotation'],line_count=len(texts),raw=texts,lines=formatted,
                boxes=[line['box'] for line in meta['lines']],geometry=meta)
    path=dest/f'page-{idx+1:05d}'
    for ext,data in [('.json',json.dumps(record,ensure_ascii=False,allow_nan=False,indent=2)),
                     ('.raw.txt','\n'.join(texts)),('.txt','\n'.join(formatted))]:
        with Path(str(path)+ext).open('x',encoding='utf8',newline='\n') as f:f.write(data+'\n')
    return dict(index=idx+1,file=path.name+'.json',lines=len(texts),empty=sum(not t.strip() for t in texts),
                correction=meta['rotation'],deskew=meta['deskew_deg'],warnings=meta['warnings'])


def run(paths,dest):
    cloud();cfg=config();dest=dest.resolve()
    require(dest.is_relative_to(Path('/kaggle/working')) and not dest.exists(),'Choose a new output folder under /kaggle/working')
    files=[]
    for path in paths:
        p=path.resolve();require(p.is_relative_to(Path('/kaggle/input')),'Use mounted private inputs')
        items=sorted(x for x in p.iterdir() if x.is_file()) if p.is_dir() else [p]
        files.extend(z for z in items if z.suffix.lower() in ('.jpg','.jpeg','.png','.webp','.bmp','.tif','.tiff'))
    require(files and len(set(files))==len(files),'No images or duplicate paths')
    require(all(p.is_file() and p.resolve().is_relative_to(Path('/kaggle/input')) for p in files),'Invalid image path')
    from PIL import Image
    for src in files:
        with Image.open(src) as im:require(getattr(im,'n_frames',1)==1,'Split multi-page images before recognition')
    dest.mkdir(parents=True);summary=[]
    import cv2
    model,cs=load(cfg,'gpu:0')
    # Native static predictors run in a separate CPU process, as in validation.
    for start in range(0,len(files),12):
        batch=files[start:start+12]
        with tempfile.TemporaryDirectory(dir='/tmp',prefix='ling-pages-') as folder:
            cache=Path(folder);env=dict(os.environ,CUDA_VISIBLE_DEVICES='-1')
            subprocess.run([sys.executable,'-B',str(ROOT/'predict10.py'),'--detect',str(cache),*map(str,batch)],check=True,env=env)
            rows=json.loads((cache/'meta.json').read_bytes());require(len(rows)==len(batch),'Inconsistent page list')
            for j,(src,info) in enumerate(zip(batch,rows,strict=True)):
                imgs=[cv2.imread(str(cache/name),cv2.IMREAD_COLOR) for name in info['crops']]
                if any(a is None for a in imgs):raise OSError('Missing line crop')
                pred=decode(model,cs,imgs,cfg['mode']) if imgs else []
                summary.append(write_page(dest,start+j,src,info['meta'],pred,cfg))
                print('page',start+j+1,'of',len(files),'lines',len(pred),'rotation',info['meta']['rotation'],flush=True)
    with (dest/'index.json').open('x',encoding='utf8') as f:json.dump(summary,f,indent=2)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true');parser.add_argument('--detect',type=Path,help=argparse.SUPPRESS)
    parser.add_argument('--out',type=Path,default=Path('/kaggle/working/ling-pages'));parser.add_argument('images',nargs='*',type=Path);args=parser.parse_args()
    if args.check:check()
    elif args.detect:detect(args.images,args.detect)
    else:run(args.images,args.out)
