"""Folio. Requests arrive from the dedicated Tailscale Serve origin through nginx."""
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import threading
import time
import zipfile
import sqlite3
from collections import defaultdict, deque

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from flask import Flask, abort, request, g, send_file, jsonify
from werkzeug.exceptions import HTTPException
from PIL import Image

import books
import discovery
import organize
import library as lib

app = Flask(__name__, static_folder=None)
app.config['MAX_CONTENT_LENGTH'] = 1024**3
PUBLIC = Path(__file__).parent / 'public'
ORIGIN = os.environ.get('PHOTO_ORIGIN', 'https://mobile-dev.tail55f864.ts.net:10443')
passwords = PasswordHasher()
state_lock = threading.RLock()
media_job = threading.BoundedSemaphore(2)
sessions, tickets = {}, {}
attempts = defaultdict(deque)


def check(valid, error='Invalid request', code=400):
    if not valid:
        abort(code, description=error)


def data():
    info = request.get_json()
    check(isinstance(info, dict))
    return info


def string(value, limit, required=False):
    check(isinstance(value, str) and len(value)<=limit and '\x00' not in value)
    check(not required or value.strip())
    return value.strip()


def active(token):
    s = sessions.get(token)
    if not s or s['login']!=g.login:
        return False
    if s['device']:
        return s['expires']>time.time() and s['last']+86400>time.time()
    return s['last']+1800>time.time() and s['created']+28800>time.time()


@app.before_request
def secure():
    # The proxy replaces both headers. Only /api/device receives the optional HttpOnly cookie.
    if request.path in ['/healthz', '/icon.svg']:
        return
    g.login = request.headers.get('X-Album-Login','').strip().lower()
    g.owner = request.headers.get('X-Album-Owner') == '1'
    g.db = lib.connect()
    check(g.login and (g.owner or g.db.execute('SELECT 1 FROM members WHERE login=?',(g.login,)).fetchone()),
          'This library is limited to approved family accounts.',403)
    if request.method != 'GET' and request.method != 'HEAD':
        check(request.headers.get('Origin')==ORIGIN and request.headers.get('X-Folio')=='1',
              'Open Folio on its secure address.',403)
    g.token = request.headers.get('X-Album-Session','')
    g.unlocked = ''
    if g.token and request.path not in ('/api/lock','/api/device'):
        with state_lock:
            check(active(g.token), 'Profile locked. Sign in again.',401)
            g.unlocked = sessions[g.token]['profile']
            if request.path not in ('/api/check', '/api/profiles'):
                sessions[g.token]['last'] = time.time()


@app.teardown_request
def close(_):
    if g.get('db'):
        g.db.close()


@app.after_request
def headers(res):
    res.headers.update({
        'Cache-Control':'private, no-store', 'Referrer-Policy':'no-referrer',
        'X-Content-Type-Options':'nosniff', 'X-Frame-Options':'DENY',
        'Cross-Origin-Resource-Policy':'same-origin' if request.path!='/icon.svg' else 'cross-origin',
        'Cross-Origin-Opener-Policy':'same-origin',
        'Content-Security-Policy':"default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'; img-src 'self' blob:; media-src 'self' blob:"
    })
    return res


@app.errorhandler(HTTPException)
def error(exc):
    return jsonify(error=exc.description),exc.code


@app.get('/healthz')
def health():
    return {'ok':True}


@app.get('/')
def home():
    return send_file(PUBLIC/'index.html')


@app.get('/<file>')
def resource(file):
    check(file in ('app.js','book-images.js','press.js','style.css','icon.svg'), 'Not found',404)
    return send_file(PUBLIC/file)


@app.get('/fonts/<face>')
def typeface(face):
    check(face in books.FACES, 'Not found', 404)
    return send_file(books.FONTS / (books.FACES[face]+'.ttf'), mimetype='font/ttf')


def profile(pid):
    row = g.db.execute('SELECT * FROM profiles WHERE id=?',(pid,)).fetchone()
    check(row, 'Profile not found',404)
    return row


def manager(pid):
    check(pid==g.unlocked,'Unlock this profile first.',403)


def admin():
    manager(lib.OWNER)
    check(g.owner,'Owner access required.',403)


def creator(row):
    return g.owner if row['id']==lib.OWNER else row['creator']==g.login


@app.get('/api/check')
def session_status():
    return {'active':bool(g.unlocked)}


@app.get('/api/profiles')
def profiles():
    people = []
    for r in g.db.execute('SELECT * FROM profiles ORDER BY id=? DESC, name',(lib.OWNER,)):
        people.append(dict(id=r['id'],name=r['name'],locked=bool(r['password']),
                           setup=r['id']==lib.OWNER and not r['password'] and g.owner,
                           editable=bool(r['password']) or creator(r)))
    return dict(people=people, owner=g.owner,
                canCreate=bool(profile(lib.OWNER)['password']))


def secret(pw):
    check(isinstance(pw,str) and 10<=len(pw)<=256, 'Use 10–256 characters for the password.')
    return passwords.hash(pw)


def rate_limit(pid):
    with state_lock:
        queue = attempts[(pid,g.login)]
        now = time.time()
        while queue and queue[0] < now-300:
            queue.popleft()
        check(len(queue)<8,'Too many attempts. Try again in five minutes.',429)
        queue.append(now)


def verify(row,pw):
    rate_limit(row['id'])
    check(isinstance(pw,str) and len(pw)<=256)
    try:
        passwords.verify(row['password'],pw)
    except VerificationError:
        abort(403,description='That password did not match.')
    with state_lock:
        attempts.pop((row['id'],g.login),None)



# Persistent cookies can only be exchanged for short-lived session tokens
# by this origin. The database holds digests, never browser credentials.
DEVICE = '__Secure-folio'
DEVICE_PATH = '/api/device'


def device_digest(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def forget(digest):
    if not digest:
        return
    with g.db:
        g.db.execute('DELETE FROM remembered WHERE digest=? AND login=?',(digest,g.login))
    for key,s in list(sessions.items()):
        if s['device']==digest and s['login']==g.login:
            sessions.pop(key)


def issue(pid, digest='', expires=0):
    now = time.time()
    for key,s in list(sessions.items()):
        expired = (s['expires']<=now or s['last']+86400<=now) if s['device'] else (
            s['last']+1800<=now or s['created']+28800<=now)
        if expired:
            sessions.pop(key)
    token=secrets.token_urlsafe(32)
    sessions[token]=dict(profile=pid,login=g.login,last=now,created=now,device=digest,expires=expires)
    return jsonify(id=pid,token=token,remembered=bool(digest),expires=expires)


def clear_cookie(res):
    res.delete_cookie(DEVICE,path=DEVICE_PATH,secure=True,httponly=True,samesite='Strict')
    return res


def signed_in(pid):
    with state_lock:
        prior=sessions.get(g.token)
        if prior and prior['login']==g.login:
            sessions.pop(g.token)
            forget(prior['device'])
        if data().get('remember') is not True or not profile(pid)['password']:
            return clear_cookie(issue(pid))
        raw=secrets.token_urlsafe(32)
        digest=device_digest(raw)
        expires=int(time.time())+lib.MONTH
        with g.db:
            g.db.execute('INSERT INTO remembered VALUES(?,?,?,?)',(digest,g.login,pid,expires))
        res=issue(pid,digest,expires)
        res.set_cookie(DEVICE,raw,max_age=lib.MONTH,path=DEVICE_PATH,
                       secure=True,httponly=True,samesite='Strict')
        return res


@app.post('/api/device')
def device():
    raw=request.cookies.get(DEVICE)
    action=data().get('action')
    check(action in ('resume','forget'))
    with state_lock:
        digest=device_digest(raw) if raw else ''
        if action=='forget':
            forget(digest)
            prior=sessions.get(g.token)
            if prior and prior['login']==g.login:
                sessions.pop(g.token)
                forget(prior['device'])
            return clear_cookie(jsonify({}))
        if not raw:
            return {}
        row=g.db.execute('SELECT profile,expires FROM remembered WHERE digest=? AND login=? AND expires>?',
                         (digest,g.login,time.time())).fetchone()
        if not row:
            return clear_cookie(jsonify({}))
        return issue(row['profile'],digest,row['expires'])


@app.post('/api/create')
def create():
    check(profile(lib.OWNER)['password'],'Owner must finish setup.',403)
    body = data()
    name = string(body.get('name'),40,True)
    pw = body.get('password')
    pid = lib.ident()
    rate_limit('create')
    try:
        with g.db:
            g.db.execute('INSERT INTO profiles VALUES(?,?,?,?)',
                         (pid,name,secret(pw) if pw else None,g.login))
    except sqlite3.IntegrityError:
        abort(409,description='That profile name is in use.')
    return signed_in(pid)


@app.post('/api/<pid>/unlock')
def unlock(pid):
    row = profile(pid)
    pw = data().get('password')
    if row['password']:
        verify(row,pw)
    else:
        check(creator(row),'Only the creator can manage this profile.',403)
        if pid==lib.OWNER:
            rate_limit('setup')
            with g.db:
                check(g.db.execute('UPDATE profiles SET password=? WHERE id=? AND password IS NULL',
                                 (secret(pw),pid)).rowcount,'Already set up. Refresh to sign in.',409)
    with state_lock:
        # A concurrent password change invalidates pending unlock attempts.
        if row['password'] or pid!=lib.OWNER:
            check(profile(pid)['password']==row['password'],'Sign in again.',409)
        return signed_in(pid)


@app.post('/api/lock')
def lock():
    with state_lock:
        prior=sessions.get(g.token)
        if prior and prior['login']==g.login:
            sessions.pop(g.token)
            forget(prior['device'])
    return clear_cookie(jsonify({}))


@app.post('/api/<pid>/password')
def change_password(pid):
    manager(pid)
    body = data()
    row = profile(pid)
    if row['password']:
        verify(row,body.get('old'))
    encoded=secret(body.get('password'))
    with state_lock:
        with g.db:
            check(g.db.execute('UPDATE profiles SET password=? WHERE id=? AND password IS ?',
                              (encoded,pid,row['password'])).rowcount,'Sign in again.',409)
            g.db.execute('DELETE FROM remembered WHERE profile=?',(pid,))
        for key,s in list(sessions.items()):
            if s['profile']==pid:
                sessions.pop(key)
    return {}


@app.route('/api/members',methods=['GET','POST'])
def members():
    admin()
    if request.method=='POST':
        body=data()
        login=string(body.get('login'),200,True).lower()
        check(login!=g.login and '@' in login and ' ' not in login,'Enter another Tailscale login.')
        with state_lock, g.db:
            if body.get('remove') is True:
                g.db.execute('DELETE FROM members WHERE login=?',(login,))
                g.db.execute('DELETE FROM remembered WHERE login=?',(login,))
                with state_lock:
                    for key,s in list(sessions.items()):
                        if s['login']==login:
                            sessions.pop(key)
            else:
                g.db.execute('INSERT OR IGNORE INTO members VALUES(?)',(login,))
    return {'logins':[r[0] for r in g.db.execute('SELECT login FROM members ORDER BY login')]}


def listing(pid,mode='family'):
    check(mode in ('all','family','private','trash'))
    if mode!='family':
        manager(pid)
    filters = {'all':'deleted IS NULL','family':'deleted IS NULL AND private=0',
               'private':'deleted IS NULL AND private=1','trash':'deleted>?'}
    args = (pid,time.time()-lib.MONTH) if mode=='trash' else (pid,)
    return g.db.execute(f"SELECT * FROM photos WHERE profile=? AND {filters[mode]} ORDER BY taken,id", args).fetchall()


def info(r, unlocked):
    fields='id folder taken source video duration private favorite caption'.split()
    obj = {k:r[k] for k in fields}
    if unlocked:
        obj.update(name=lib.pretty_name(r), original=r['original'],country=r['country'],
                   en=lib.location(r['country'],'en'), da=lib.location(r['country'],'da'),
                   imported=r['imported'],deleted=r['deleted'])
    return obj


def get_books(pid, mode, ids):
    if mode=='trash':
        return []
    docs=[]
    for r in g.db.execute('SELECT * FROM books WHERE profile=? AND id NOT IN (SELECT id FROM removed_books) ORDER BY rowid DESC',(pid,)):
        doc = json.loads(r['document'])
        if doc['private'] and mode=='family':
            continue
        view = books.visible(doc,ids)
        if view:
            docs.append(dict(view,id=r['id'],version=r['version']))
    return docs


@app.get('/api/<pid>/library')
def library(pid):
    mode=request.args.get('mode','family')
    rows=listing(pid,mode)
    allowed={r['id'] for r in rows}
    return dict(**extras(pid,mode,allowed),items=[info(r,pid==g.unlocked) for r in rows],
                books=get_books(pid,mode,allowed),
                trips=[[r['id'] for r in event] for event in books.trips(rows)]
                      if pid==g.unlocked and mode!='trash' else [])


def asset(pid,uid):
    row=g.db.execute('SELECT * FROM photos WHERE profile=? AND id=?',(pid,uid)).fetchone()
    check(row and (not row['deleted'] or row['deleted']>time.time()-lib.MONTH) and
          (g.unlocked==pid or not(row['private'] or row['deleted'])),'Unavailable',404)
    return row


@app.get('/api/<pid>/media/<uid>/<kind>')
def media(pid,uid,kind):
    row=asset(pid,uid)
    folder=lib.ROOT/'media'/uid
    if kind=='original':
        manager(pid)
        return send_file(folder/'original',as_attachment=True,download_name=lib.pretty_name(row),
                         mimetype='application/octet-stream')
    if kind=='leaf':
        check(not row['video'])
        # Send smaller copies for page turns. PDFs still use the full view.jpg.
        with media_job, Image.open(folder/'view.jpg') as image:
            if max(image.size)<=1280:
                return send_file(folder/'view.jpg')
            stream=io.BytesIO()
            image.draft('RGB',(1280,1280))
            image.thumbnail((1280,1280),Image.Resampling.LANCZOS)
            image.save(stream,'JPEG',quality=86)
            stream.seek(0)
        return send_file(stream,mimetype='image/jpeg')
    check(kind in ('thumb','view'))
    name='thumb.jpg' if kind=='thumb' else ('view.mp4' if row['video'] else 'view.jpg')
    return send_file(folder/name,conditional=True)


def selection(ids):
    check(isinstance(ids,list) and 1<=len(ids)<=20000 and
          all(isinstance(i,str) and len(i)==32 for i in ids) and len(set(ids))==len(ids),
          'Choose one or more items.')
    return ids


@app.post('/api/<pid>/edit')
def edit(pid):
    manager(pid)
    body=data()
    action=body.get('action')
    ids=selection(body.get('ids'))
    values={}
    if action=='date':
        date=string(body.get('value'),19)
        try:
            values.update(taken=lib.dt.datetime.fromisoformat(date).replace(tzinfo=None).isoformat() if date else '',
                          source='manual' if date else 'unknown')
        except ValueError:
            abort(400,description='Check the date.')
    elif action in ('favorite','private'):
        check(type(body.get('value')) is bool)
        if action=='private' and body['value']:
            check(profile(pid)['password'],'Set a profile password first.',403)
        values[action]=body['value']
    elif action in ('caption','folder'):
        values[action]=string(body.get('value'),120 if action=='folder' else 400)
    elif action in ('delete','restore'):
        values['deleted']=int(time.time()) if action=='delete' else None
    else:
        abort(400)
    with g.db:
        g.db.execute('BEGIN IMMEDIATE')
        for uid in ids:
            row=asset(pid,uid)
            check(bool(row['deleted'])==(action=='restore'),'Refresh this selection.',409)
            g.db.execute('UPDATE photos SET '+','.join(k+'=?' for k in values)+' WHERE profile=? AND id=?',
                         (*values.values(),pid,uid))
    return {}



@app.post('/api/<pid>/upload')
def upload(pid):
    manager(pid)
    f = request.files.get('file')
    check(f and f.filename,'Select a file.')
    name = string(Path(f.filename.replace('\\','/')).name,255,True)
    folder = string(request.form.get('folder',''),120)
    private = bool(profile(pid)['password'])
    stamp=request.form.get('modified','')
    try:
        fallback = int(stamp)//1000 if stamp else None
        check(not fallback or 0<fallback<time.time()+86400)
        with media_job, tempfile.NamedTemporaryFile(dir=lib.ROOT) as temp:
            f.save(temp)
            temp.flush()
            result=lib.add(Path(temp.name),name,pid,folder,private,fallback)
    except (ValueError,OSError,subprocess.SubprocessError,Image.DecompressionBombError):
        abort(422,description='Could not process this photo or video. Try a smaller file or another format.')
    return {'added':bool(result)}


@app.post('/api/<pid>/draft')
def draft(pid):
    manager(pid)
    body=data()
    lang=body.get('lang')
    check(lang in ('da','en'))
    photos={r['id']:r for r in listing(pid,'all') if not r['video']}
    ids=selection(body.get('ids'))
    check(all(i in photos for i in ids),'Choose photos from this profile.')
    doc=books.draft([photos[i] for i in ids],lang)
    doc['private']=bool(profile(pid)['password'])
    return doc


PHOTO_SIZES = ('auto','small','large','fill')
TEXT_STYLES = {
    'font': ('serif','sans','italic'),
    'align': ('left','center','right'),
    'size': ('small','normal','large'),
}


def book_text(part, preview):
    result = dict(title=string(part.get('title'),120,not preview),
                  text=string(part.get('text'),4000))
    if 'style' in part:
        style = part['style']
        check(isinstance(style,dict) and
              all(k in TEXT_STYLES and v in TEXT_STYLES[k] for k,v in style.items()),
              'Invalid text style.')
        result['style'] = style
    return result


def validate_book(body, allowed, preview=False):
    """Drafts can have empty fields while the author is typing or moving photos."""
    check(body.get('lang') in ('da','en') and type(body.get('private')) is bool)
    sections=body.get('sections')
    check(isinstance(sections,list) and len(sections)<=250 and (preview or sections),
          'Keep between 1 and 250 sections.')
    doc=dict(book_text(body,preview),private=body['private'],lang=body['lang'],sections=[])
    if 'coverSize' in body:
        check(body['coverSize'] in PHOTO_SIZES,'Invalid cover size.')
        doc['coverSize']=body['coverSize']
    total=0
    for sec in sections:
        check(isinstance(sec,dict))
        part=book_text(sec,preview)
        ids=sec.get('ids')
        text_only=sec.get('textOnly',False)
        check(isinstance(ids,list) and type(text_only) is bool)
        if text_only:
            check(ids==[] and (preview or part['text']),'A text section needs writing and no photos.')
            part['textOnly']=True
        elif ids:
            selection(ids)
            check(all(i in allowed for i in ids),'A photo is missing. Refresh before editing.',409)
        else:
            check(preview,'Add a photo or make this a text section.')
        total+=len(ids)
        check(total<=500,'Keep each book to 500 photos or fewer.')
        if 'sizes' in sec:
            sizes=sec['sizes']
            check(isinstance(sizes,dict) and sizes.keys()<=set(ids) and
                  all(size in PHOTO_SIZES for size in sizes.values()),'Invalid photo size.')
            part['sizes']=sizes
        doc['sections'].append(dict(part,ids=ids))
    check(preview or total,'Choose at least one photo for the book.')
    if 'coverId' in body:
        check(any(body['coverId'] in s['ids'] for s in doc['sections']), 'Choose a cover from this book.')
        doc['coverId']=body['coverId']
    return doc


@app.post('/api/<pid>/books')
def save(pid):
    manager(pid)
    body=data()
    with g.db:
        g.db.execute('BEGIN IMMEDIATE')
        allowed={r['id'] for r in listing(pid,'all') if not r['video']}
        doc=validate_book(body,allowed)
        check(not doc['private'] or profile(pid)['password'],'Set a profile password first.')
        uid=body.get('id')
        if uid:
            uid=string(uid,32)
            version=body.get('version')
            check(type(version) is int)
            cur=g.db.execute('UPDATE books SET document=?,version=version+1 WHERE id=? AND profile=? AND version=? AND id NOT IN (SELECT id FROM removed_books)',
                             (json.dumps(doc),uid,pid,version))
            check(cur.rowcount,'Book changed on another device. Reopen to edit.',409)
            version+=1
        else:
            uid=lib.ident()
            version=1
            g.db.execute('INSERT INTO books VALUES(?,?,?,1)',(uid,pid,json.dumps(doc)))
    return dict(id=uid,version=version)


@app.post('/api/<pid>/layout/<paper>')
def draft_layout(pid,paper):
    manager(pid)
    check(paper in ('A4','A5'))
    allowed={r[0] for r in g.db.execute(
        'SELECT id FROM photos WHERE profile=? AND deleted IS NULL AND video=0',(pid,))}
    return books.layout(validate_book(data(),allowed,preview=True),paper)


@app.get('/api/<pid>/books/<uid>/<paper>')
def download_pdf(pid,uid,paper):
    check(paper in ('A4','A5'))
    mode=request.args.get('mode','family')
    allowed={r['id'] for r in listing(pid,mode) if not r['video']}
    doc=next((doc for doc in get_books(pid,mode,allowed) if doc['id']==uid),None)
    check(doc,'Book not available.',404)
    if 'layout' in request.args:
        return books.layout(doc,paper)
    if 'page' in request.args:
        page=request.args.get('page',type=int)
        check(page is not None and 0<=page<=9999)
        with media_job:
            image,total=books.preview(doc,paper,page)
        if page==0:
            return dict(pages=total)
        check(image,'Page not available.',404)
        return send_file(image,mimetype='image/jpeg')
    return send_file(books.pdf(doc,paper),mimetype='application/pdf',as_attachment=True,
                     download_name='Folio-'+paper+'.pdf')


@app.post('/api/<pid>/archive')
def archive(pid):
    """Use a short-lived single-use download so iPad Safari needn't buffer a ZIP in JS."""
    manager(pid)
    ids=data().get('ids')
    if ids is not None:
        selection(ids)
    key=secrets.token_urlsafe(32)
    with state_lock:
        for ticket,(expires,_,_) in list(tickets.items()):
            if expires<time.time():
                tickets.pop(ticket)
        tickets[key]=(time.time()+60,g.token,ids)
    return {'href':'/download/'+key}


class ZipStream:
    """Non-seekable output lets zipfile write data descriptors after each file."""
    def __init__(self):
        self.buffer=bytearray()
        self.offset=0

    def write(self,chunk):
        self.buffer.extend(chunk)
        self.offset+=len(chunk)
        return len(chunk)

    def tell(self):
        return self.offset

    def flush(self):
        pass

    def read(self):
        data=bytes(self.buffer)
        self.buffer.clear()
        return data


def zipped(rows,docs):
    stream=ZipStream()
    with zipfile.ZipFile(stream,'w',allowZip64=True) as archive:
        manifest=[]
        for r in rows:
            name='Originals/'+organize.zip_folder(r['folder'])+'/'+lib.pretty_name(r)
            manifest.append(dict(info(r,True),file=name,sha256=r['digest']))
            src=lib.ROOT/'media'/r['id']/'original'
            with src.open('rb') as file, archive.open(name,'w',force_zip64=True) as dst:
                while chunk:=file.read(512*1024):
                    dst.write(chunk)
                    yield stream.read()
        archive.writestr('Folio.json',json.dumps(dict(photos=manifest,books=docs),ensure_ascii=False,indent=2))
    yield stream.read()


@app.get('/download/<key>')
def download(key):
    check(request.method=='GET','Download expired.',404)
    with state_lock:
        expires,token,ids=tickets.get(key,(0,'',None))
        check(expires>time.time() and active(token),'Download expired. Create a new copy.',404)
        pid=g.unlocked=sessions[token]['profile']
        tickets.pop(key)
    rows=listing(pid,'all')
    if ids:
        wanted=set(ids)
        rows=[r for r in rows if r['id'] in wanted]
        check(len(rows)==len(ids),'Selection changed.',409)
    docs=get_books(pid,'all',{r['id'] for r in rows}) if not ids else []
    return app.response_class(zipped(rows,docs),mimetype='application/zip',
                              headers={'Content-Disposition':'attachment; filename="Folio-'+time.strftime('%Y-%m-%d')+'.zip"'})



@app.post('/api/<pid>/books/<uid>/change')
def remove_book(pid,uid):
    manager(pid)
    body=data()
    action=body.get('action')
    check(action in ('remove','restore'))
    with g.db:
        g.db.execute('BEGIN IMMEDIATE')
        row=g.db.execute('SELECT version FROM books WHERE id=? AND profile=?',(uid,pid)).fetchone()
        check(row,'Book unavailable.',404)
        check(body.get('version')==row['version'],'Book changed. Reopen it first.',409)
        if action=='remove':
            cur=g.db.execute('INSERT OR IGNORE INTO removed_books VALUES(?,?)',(uid,int(time.time())))
        else:
            cur=g.db.execute('DELETE FROM removed_books WHERE id=? AND deleted>?',(uid,time.time()-lib.MONTH))
        check(cur.rowcount,'Book unavailable.',404)
        g.db.execute('UPDATE books SET version=version+1 WHERE id=?',(uid,))
    return {}


@app.post('/api/<pid>/folder')
def new_folder(pid):
    manager(pid)
    name=string(data().get('name'),120,True)
    check(name!='•' and name==organize.zip_folder(name),'Choose a folder name without special path characters.')
    with g.db:
        g.db.execute('BEGIN IMMEDIATE')
        check(not g.db.execute('SELECT id FROM photos WHERE profile=? AND folder=?',(pid,name)).fetchone(),
              'Folder already exists.',409)
        uid=lib.ident()
        check(g.db.execute('INSERT OR IGNORE INTO bins VALUES(?,?,?)',(uid,pid,name)).rowcount,
              'Folder already exists.',409)
    return dict(id=uid)


@app.post('/api/<pid>/organize')
def organize_photos(pid):
    manager(pid)
    body=data()
    action=body.get('action')
    check(action in ('undo','preview','apply'))
    with g.db:
        g.db.execute('BEGIN IMMEDIATE')
        if action=='undo':
            return dict(count=organize.undo(g.db,pid))
        method=body.get('method')
        check(method in ('smart','date','place','topic'))
        rows=organize.proposed(g.db,pid,method,body.get('replace') is True)
        summary=organize.preview(rows)
        if action=='apply':
            check(body.get('groups')==summary['groups'],'Library changed. Preview the groups again.',409)
            organize.apply(g.db,pid,rows)
        return summary



def extras(pid,mode,allowed):
    if g.unlocked!=pid:
        return {}
    if mode=='trash':
        gone=g.db.execute("""SELECT b.id,b.document,b.version,r.deleted FROM books b
             JOIN removed_books r ON r.id=b.id WHERE b.profile=? AND r.deleted>? ORDER BY r.deleted DESC""",
             (pid,time.time()-lib.MONTH))
        return dict(removed=[dict(id=r['id'],title=json.loads(r['document'])['title'],
                                  version=r['version'],deleted=r['deleted']) for r in gone])
    people={}
    for row in g.db.execute("""SELECT f.id,f.person,f.photo,p.name FROM faces f
                               JOIN people p ON p.id=f.person WHERE p.profile=? ORDER BY f.rowid""",(pid,)):
        if row['photo'] not in allowed:
            continue
        group=people.setdefault(row['person'],dict(id=row['person'],name=row['name'],faces=[]))
        group['faces'].append(dict(id=row['id'],photo=row['photo']))
    categories={r[0]:r[1] for r in g.db.execute("""SELECT i.photo,i.category FROM features i
                 JOIN photos p ON p.id=i.photo WHERE p.profile=? AND p.deleted IS NULL""",(pid,)) if r[0] in allowed}
    undo=g.db.execute("""SELECT count(*) FROM moves m JOIN photos p ON m.photo=p.id
                     WHERE p.profile=? AND p.folder=m.after""",(pid,)).fetchone()[0]
    return dict(people=list(people.values()),categories=categories,enabled=discovery.enabled(g.db,pid),
                folders=organize.existing(g.db,pid),undo=undo)


@app.post('/api/<pid>/search')
def search(pid):
    manager(pid)
    body=data()
    check(discovery.enabled(g.db,pid),'Local indexing is disabled.')
    query=string(body.get('query'),120,True)
    mode=body.get('mode')
    check(mode in ('all','family','private'))
    allowed={r['id'] for r in listing(pid,mode)}
    return dict(ids=discovery.ranked(g.db,pid,query,allowed))


@app.post('/api/<pid>/index')
def indexing(pid):
    manager(pid)
    check(profile(pid)['password'],'Set a profile password first.')
    state=data().get('enabled')
    check(type(state) is bool)
    with g.db:
        g.db.execute('INSERT OR REPLACE INTO search_options VALUES(?,?)',(pid,state))
        if not state:
            g.db.execute('DELETE FROM features WHERE photo IN (SELECT id FROM photos WHERE profile=?)',(pid,))
            g.db.execute('DELETE FROM faces WHERE person IN (SELECT id FROM people WHERE profile=?)',(pid,))
            g.db.execute('DELETE FROM people WHERE profile=?',(pid,))
    return {}


@app.get('/api/<pid>/faces/<face>')
def face_crop(pid,face):
    manager(pid)
    row=g.db.execute("""SELECT f.photo,f.box FROM faces f JOIN photos p ON p.id=f.photo
                       WHERE f.id=? AND p.profile=? AND p.deleted IS NULL""",(face,pid)).fetchone()
    check(row,'Unavailable',404)
    with Image.open(lib.ROOT/'media'/row['photo']/'thumb.jpg') as im:
        x,y,w,h=json.loads(row['box'])
        cx,cy=(x+w/2)*im.width,(y+h/2)*im.height
        r=max(10,max(w*im.width,h*im.height)*.78)
        crop=im.crop((cx-r,cy-r,cx+r,cy+r))
        crop.thumbnail((200,200))
        out=io.BytesIO()
        crop.save(out,'JPEG',quality=90)
        out.seek(0)
    return send_file(out,mimetype='image/jpeg')


@app.post('/api/<pid>/person')
def manage_person(pid):
    manager(pid)
    body=data()
    uid=string(body.get('person'),32,True)
    action=body.get('action')
    check(action in ('rename','separate','merge','ignore'))
    def owns(key):
        check(g.db.execute('SELECT 1 FROM people WHERE id=? AND profile=?',(key,pid)).fetchone(),
              'Group unavailable.',404)
    with g.db:
        g.db.execute('BEGIN IMMEDIATE')
        owns(uid)
        if action=='rename':
            name=string(body.get('name'),80)
            g.db.execute('UPDATE people SET name=? WHERE id=?',(name,uid))
        elif action=='merge':
            dest=string(body.get('dest'),32,True)
            owns(dest)
            check(dest!=uid)
            g.db.execute('UPDATE faces SET person=? WHERE person=?',(dest,uid))
        else:
            face=string(body.get('face'),32,True)
            check(g.db.execute("""SELECT 1 FROM faces f JOIN photos p ON p.id=f.photo
                                  WHERE f.id=? AND f.person=? AND p.profile=? AND p.deleted IS NULL""",
                               (face,uid,pid)).fetchone(),'Face unavailable.',404)
            if action=='ignore':
                g.db.execute('DELETE FROM faces WHERE id=?',(face,))
            else:
                dest=lib.ident()
                g.db.execute('INSERT INTO people VALUES(?,?,?)',(dest,pid,string(body.get('name',''),80)))
                g.db.execute('UPDATE faces SET person=? WHERE id=?',(dest,face))
        g.db.execute('DELETE FROM people WHERE id=? AND NOT EXISTS (SELECT 1 FROM faces WHERE person=?)',(uid,uid))
    return {}



if __name__=='__main__':
    import sys
    lib.initialize()
    if '--purge' in sys.argv:
        print('Expired items removed:',lib.purge(time.time()))
    else:
        from waitress import serve
        serve(app,unix_socket='/run/photo-books/service.sock',unix_socket_perms='660',
              threads=6,max_request_body_size=1024**3,channel_timeout=1200)
