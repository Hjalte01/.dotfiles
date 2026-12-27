"""Network-free photo search and anonymous face groups. No user labels are inferred."""
from contextlib import closing
from functools import lru_cache
import json
import logging
import os
from pathlib import Path
import threading
import time

import numpy as np
from PIL import Image, ImageOps

import library as lib

WEIGHTS = Path(os.environ.get('PHOTO_MODELS','/nonexistent'))
CATEGORIES = {
    'Screenshots': 'a screenshot of a mobile phone app, text messages or a computer screen',
    'Documents': 'paper documents, printed text, a receipt or handwritten study notes',
    'Food': 'a photograph of a meal, food, drinks and dishes',
    'Animals': 'a photo of a pet, a cat, a dog or a wild animal',
    'People': 'a portrait or a selfie of a person or a group of friends',
    'Events': 'a party or celebration with a crowd of people',
    'Sports': 'people playing sports or working out at the gym',
    'Sea & sky': 'a photo of the ocean, a beach, a lake or a sunset',
    'Outdoors': 'a photo of nature, flowers, trees, mountains or a green landscape',
    'City': 'a photo of architecture and buildings along a street in a city',
    'Travel': 'a photo of a car, a train, an airplane or road travel',
    'Indoors': 'a picture of an indoor room, a home or furniture',
    'Artwork': 'an illustration, painting, cartoon, video game or digital art',
    'Objects': 'a photo of an object, product or electronic device',
}


def enabled(db, pid):
    row=db.execute('SELECT enabled FROM search_options WHERE profile=?',(pid,)).fetchone()
    return bool(row[0]) if row else pid==lib.OWNER


def model(file):
    import onnxruntime as rt
    options=rt.SessionOptions()
    options.intra_op_num_threads=3
    options.inter_op_num_threads=1
    options.add_session_config_entry('session.intra_op.allow_spinning','0')
    return rt.InferenceSession(str(WEIGHTS/file),sess_options=options,providers=['CPUExecutionProvider'])


def normalized(v):
    v=np.ascontiguousarray(v.flatten(),dtype=np.float32)
    return v / max(float(np.linalg.norm(v)),1e-8)


class Text:
    def __init__(self):
        from tokenizers import Tokenizer
        self.tokenizer=Tokenizer.from_file(str(WEIGHTS/'tokenizer'))
        self.tokenizer.enable_truncation(max_length=77)
        self.model=model('text')

    def encode(self,query):
        ids=self.tokenizer.encode(query).ids
        return normalized(self.model.run(['text_embeds'],{'input_ids':np.array([ids],dtype=np.int64)})[0])


text_lock=threading.Lock()


@lru_cache(maxsize=1)
def language():
    return Text()


def ranked(db, pid, query, allowed):
    rows=[r for r in db.execute('SELECT photo,vector FROM features JOIN photos ON photos.id=photo WHERE profile=? AND deleted IS NULL',(pid,)) if r['photo'] in allowed]
    if not rows:
        return []
    with text_lock:
        vector=language().encode('a photo of '+query)
    scores=np.stack([np.frombuffer(r['vector'],dtype=np.float32) for r in rows]) @ vector
    # Return a small ranked suggestion set, separate from exact metadata hits.
    order=np.argsort(-scores)
    floor=max(0.17,float(scores[order[0]])-.06)
    return [rows[i]['photo'] for i in order[:48] if scores[i]>=floor]


def photo_vector(vision,im):
    crop=ImageOps.fit(im,(224,224),method=Image.Resampling.BICUBIC)
    arr=np.asarray(crop,dtype=np.float32)/255
    arr=(arr-[.48145466,.4578275,.40821073])/[.26862954,.26130258,.27577711]
    pixels=np.ascontiguousarray(arr.transpose(2,0,1)[None],dtype=np.float32)
    return normalized(vision.run(['image_embeds'],{'pixel_values':pixels})[0])


class Index:
    def __init__(self):
        import cv2
        cv2.setNumThreads(2)
        self.detector=cv2.FaceDetectorYN.create(str(WEIGHTS/'detector.onnx'),'',(320,320),.83,.3,1000)
        self.recognizer=cv2.FaceRecognizerSF.create(str(WEIGHTS/'recognizer.onnx'),'')
        self.vision=model('vision')
        self.classes=np.stack([language().encode(label) for label in CATEGORIES.values()])

    def analyze(self,row):
        imfile=lib.ROOT/'media'/row['id']/('thumb.jpg' if row['video'] else 'view.jpg')
        with Image.open(imfile) as image:
            image.draft('RGB',(640,640))
            image.thumbnail((960,960))
            im=image.convert('RGB')
        vector=photo_vector(self.vision,im)
        category=list(CATEGORIES)[int(np.argmax(self.classes@vector))]
        bgr=np.ascontiguousarray(np.array(im)[:,:,::-1])
        self.detector.setInputSize(im.size)
        _,detected=self.detector.detect(bgr)
        faces=[]
        if detected is not None:
            for region in detected[:32]:
                x,y,w,h=region[:4]
                if w<22 or h<22:
                    continue
                aligned=self.recognizer.alignCrop(bgr,region)
                fv=normalized(self.recognizer.feature(aligned))
                box=[float(a/b) for a,b in zip((x,y,w,h),(*im.size,*im.size))]
                faces.append((box,fv))
        return vector,category,faces


def index_all():
    lib.initialize()
    started=time.monotonic()
    with closing(lib.connect()) as db:
        rows=[r for r in db.execute("""SELECT p.id,p.profile,p.video FROM photos p
                 LEFT JOIN features i ON i.photo=p.id WHERE p.deleted IS NULL AND i.photo IS NULL
                 ORDER BY p.profile,p.taken,p.id""") if enabled(db,r['profile'])]
        if not rows:
            return
        engine=Index()
        done=failed=0
        for row in rows:
            pid=row['profile']
            try:
                vector,category,detected=engine.analyze(row)
                with db:
                    db.execute('BEGIN IMMEDIATE')
                    if not enabled(db,pid) or not db.execute(
                            'SELECT 1 FROM photos WHERE id=? AND deleted IS NULL',(row['id'],)).fetchone():
                        continue
                    if not db.execute('INSERT OR IGNORE INTO features VALUES(?,?,?)',
                                      (row['id'],vector.tobytes(),category)).rowcount:
                        continue
                    candidates=db.execute("""SELECT f.person,f.vector FROM faces f JOIN photos p
                        ON p.id=f.photo WHERE p.profile=? AND p.deleted IS NULL""",(pid,)).fetchall() if detected else []
                    pool=np.stack([np.frombuffer(r['vector'],dtype=np.float32) for r in candidates]) if candidates else None
                    used=set()
                    for box,feature in detected:
                        person=None
                        if pool is not None:
                            scores=pool@feature
                            best=int(np.argmax(scores))
                            candidate=candidates[best]['person']
                            if scores[best]>=.49 and candidate not in used:
                                person=candidate
                        if person is None:
                            person=lib.ident()
                            db.execute('INSERT INTO people(id,profile) VALUES(?,?)',(person,pid))
                        used.add(person)
                        db.execute('INSERT INTO faces VALUES(?,?,?,?,?)',
                                   (lib.ident(),row['id'],person,json.dumps(box),feature.tobytes()))
                done+=1
                if done%100==0:
                    print('Indexed',done,'of',len(rows),flush=True)
            except Exception as exc:
                failed+=1
                logging.warning("Indexing error: %s",type(exc).__name__)
        print('Indexed',done,'failed',failed,'seconds',round(time.monotonic()-started,1),flush=True)
        if failed:
            raise SystemExit(1)


if __name__=='__main__':
    index_all()
