"""Virtual folders keep IDs stable in books and give exports a portable hierarchy."""
from collections import Counter
import re
import unicodedata

import library as lib


def zip_folder(name):
    parts=[]
    for part in name.replace('\\','/').split('/'):
        clean=re.sub(r'[\x00-\x1f<>:"|?*]', '_', unicodedata.normalize('NFC',part)).strip(' .')
        if not clean:
            continue
        if re.match(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)',clean,re.I):
            clean='_'+clean
        parts.append(clean.encode('utf-8')[:180].decode('utf-8','ignore'))
    return '/'.join(parts) or 'Unfiled'


def existing(db,pid):
    return [dict(row) for row in db.execute('SELECT id,name FROM bins WHERE profile=? ORDER BY name',(pid,))]


def proposed(db,pid,style='smart',replace=False):
    rows=db.execute("""SELECT p.*, f.category FROM photos p
          LEFT JOIN features f ON p.id=f.photo
          WHERE profile=? AND deleted IS NULL AND (folder='' OR ?)
          ORDER BY taken,id""",(pid,replace)).fetchall()
    dated=[r for r in rows if r['source'] not in ('file','unknown')]
    months=Counter((r['taken'][:7],r['country']) for r in dated)
    years=Counter((r['taken'][:4],r['country']) for r in dated)
    result=[]
    for row in rows:
        date = row['taken'][:7] if row['source'] not in ('file','unknown') else ''
        place = lib.location(row['country'],'en') if row['country'] else ''
        topic = row['category'] or ('Videos' if row['video'] else 'Photos')
        if style=='smart':
            # Avoid dozens of one-picture folders. Keep busy months separate.
            if not date:
                title='Undated · '+topic
            else:
                span=date if months[date,row['country']]>=20 else date[:4]
                where=place if years[date[:4],row['country']]>=4 else ''
                title=' · '.join(filter(None,[span,where]))
        elif style=='date':
            title = date or 'Undated'
        elif style=='place':
            title = place or 'No location · '+(date or 'Undated')
        elif style=='topic':
            title = topic
        else:
            raise ValueError('Unknown organization method')
        if row['folder']!=title:
            result.append((row['id'],row['folder'],title))
    return result


def preview(rows):
    counts=Counter(title for _,_,title in rows)
    return dict(count=len(rows),groups=[dict(name=k,count=v) for k,v in sorted(counts.items())])


def apply(db,pid,rows):
    if not rows:
        return
    db.execute('DELETE FROM moves WHERE photo IN (SELECT id FROM photos WHERE profile=?)',(pid,))
    db.executemany('INSERT INTO moves VALUES(?,?,?)',rows)
    db.executemany('UPDATE photos SET folder=? WHERE id=? AND profile=?',
                   ((title,photo,pid) for photo,_,title in rows))


def undo(db,pid):
    result=db.execute("""UPDATE photos SET folder=m.before FROM moves m
                       WHERE m.photo=photos.id AND profile=? AND folder=m.after""",(pid,))
    db.execute('DELETE FROM moves WHERE photo IN (SELECT id FROM photos WHERE profile=?)',(pid,))
    return result.rowcount
