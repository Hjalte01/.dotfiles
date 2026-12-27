"""Import or re-check a directory. Source files are only read."""
import argparse
from contextlib import closing
from collections import Counter
import hashlib
from pathlib import Path
from library import OWNER, ROOT, MOVIES, PICTURES, connect, initialize, add

parser = argparse.ArgumentParser()
parser.add_argument('directory',type=Path)
parser.add_argument('--profile',default=OWNER)
parser.add_argument('--verify',action='store_true')
args=parser.parse_args()
initialize()
root = args.directory
files = sorted([p for p in root.rglob('*') if p.is_file() and not p.is_symlink() and p.suffix.lower() in MOVIES | PICTURES],
               key=lambda p: p.suffix.lower() in MOVIES)
def digest(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()
with closing(connect()) as db:
    assert db.execute('SELECT 1 FROM profiles WHERE id=? AND (password IS NOT NULL OR id=?)',(args.profile, OWNER)).fetchone()
    rows=db.execute("SELECT id,original,folder,digest,video FROM photos WHERE profile=?", (args.profile,)).fetchall()
seen = {(r['folder'],r['original'],r['digest']):r for r in rows}
counts=Counter()
for n, file in enumerate(files, 1):
    folder='/'.join(file.relative_to(root).parts[:-1])[:120]
    try:
        row=seen.get((folder,file.name,digest(file)))
        if args.verify:
            out=ROOT/'media'/row['id']
            if digest(out/'original') != row['digest'] or not all((out/f).stat().st_size for f in ('thumb.jpg','view.mp4' if row['video'] else 'view.jpg')):
                raise ValueError('Mismatch')
            counts['verified']+=1
        elif row:
            counts['existing']+=1
        else:
            add(file,file.name,args.profile,folder,True,file.stat().st_mtime,keep_copies=True)
            counts['imported']+=1
    except Exception as exc:
        counts['failed']+=1
        print(n,file.suffix,type(exc).__name__,getattr(exc,'returncode',''),flush=True)
    if n%50==0:
        print(n,len(files),dict(counts),flush=True)
print(dict(counts))
raise SystemExit(bool(counts['failed']))
