"""Local media store. The web server never exposes a directory of originals."""
import datetime as dt
from contextlib import closing
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import subprocess
import tempfile
import time
from functools import lru_cache

from babel import Locale
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener()
ROOT = Path(os.environ["PHOTO_STATE"])
WORLD = Path(os.environ["PHOTO_WORLD"])
MOVIES = {'.mov', '.mp4', '.m4v'}
PICTURES = {'.jpg', '.jpeg', '.heic', '.heif', '.webp', '.png', '.avif'}
MONTH = 30 * 86400
OWNER = 'hjalte'
Image.MAX_IMAGE_PIXELS = 65_000_000


def ident():
    return secrets.token_hex(16)


def connect():
    db = sqlite3.connect(ROOT / 'album.sqlite', timeout=20)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def initialize():
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    (ROOT / 'media').mkdir(exist_ok=True)
    with closing(connect()) as db, db:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS profiles (
            id TEXT PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE NOT NULL,
            password TEXT, creator TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS members (login TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS remembered (
            digest TEXT PRIMARY KEY, login TEXT NOT NULL,
            profile TEXT NOT NULL REFERENCES profiles(id), expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS photos (
            id TEXT PRIMARY KEY, profile TEXT NOT NULL REFERENCES profiles(id),
            digest TEXT NOT NULL, original TEXT NOT NULL, folder TEXT NOT NULL,
            taken TEXT NOT NULL, source TEXT NOT NULL, country TEXT NOT NULL,
            video INTEGER NOT NULL, duration REAL NOT NULL, private INTEGER NOT NULL,
            favorite INTEGER DEFAULT 0, caption TEXT DEFAULT '', imported INTEGER NOT NULL,
            deleted INTEGER);
        CREATE INDEX IF NOT EXISTS library ON photos(profile,deleted,taken);
        CREATE INDEX IF NOT EXISTS hashes ON photos(profile,digest);
        CREATE TABLE IF NOT EXISTS bins (
            id TEXT PRIMARY KEY, profile TEXT NOT NULL REFERENCES profiles(id),
            name TEXT NOT NULL, UNIQUE(profile,name));
        CREATE TABLE IF NOT EXISTS moves (
            photo TEXT PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
            before TEXT NOT NULL, after TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS removed_books (
            id TEXT PRIMARY KEY REFERENCES books(id) ON DELETE CASCADE, deleted INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS search_options (
            profile TEXT PRIMARY KEY REFERENCES profiles(id), enabled INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS features (
            photo TEXT PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
            vector BLOB NOT NULL, category TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS people (
            id TEXT PRIMARY KEY, profile TEXT NOT NULL REFERENCES profiles(id),
            name TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS faces (
            id TEXT PRIMARY KEY, photo TEXT NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
            person TEXT NOT NULL REFERENCES people(id), box TEXT NOT NULL, vector BLOB NOT NULL);
        CREATE INDEX IF NOT EXISTS by_photo ON faces(photo);
        CREATE INDEX IF NOT EXISTS by_person ON faces(person);
        CREATE TABLE IF NOT EXISTS books (
            id TEXT PRIMARY KEY, profile TEXT NOT NULL REFERENCES profiles(id),
            document TEXT NOT NULL, version INTEGER NOT NULL);
        """)
        db.execute("INSERT OR IGNORE INTO profiles VALUES(?, 'Hjalte', NULL, 'owner')", (OWNER,))


@lru_cache(maxsize=1)
def countries():
    polygons = []
    for feature in json.loads(WORLD.read_bytes())['features']:
        shape = feature['geometry']
        code = feature['properties']['ISO_A2_EH']
        if len(code) != 2:
            continue
        coords = shape['coordinates']
        for rings in (coords if shape['type'] == 'MultiPolygon' else [coords]):
            xs, ys = zip(*rings[0])
            polygons.append((min(xs), min(ys), max(xs), max(ys), code, rings))
    return polygons


def inside(x, y, ring):
    hit = False
    a, b = ring[-1]
    for c, d in ring:
        if (b > y) != (d > y) and x < a + (y - b) * (c - a) / (d - b):
            hit = not hit
        a, b = c, d
    return hit


def country(lat, lon):
    code = land(lat, lon)
    if code or (not lat and not lon):
        return code
    # Generalized coastlines omit some city centres. Require unambiguous
    # nearby land within about 2 km, never send coordinates to a geocoder.
    scale = max(.15, math.cos(math.radians(lat)))
    nearby = {land(lat+y*radius, lon+x*radius/scale)
              for radius in (.008,.016) for x,y in
              [(-1,0),(1,0),(0,1),(0,-1),(.7,.7),(-.7,.7),(.7,-.7),(-.7,-.7)]}
    nearby.discard('')
    return next(iter(nearby)) if len(nearby)==1 else ''


def land(lat, lon):
    for left, bottom, right, top, code, rings in countries():
        if left <= lon <= right and bottom <= lat <= top:
            if inside(lon, lat, rings[0]) and not any(inside(lon, lat, r) for r in rings[1:]):
                return code
    return ''


def gps_country(gps):
    def degrees(parts, sign):
        return sum(float(part) / 60**i for i, part in enumerate(parts)) * (-1 if sign in ('S','W') else 1)
    try:
        return country(degrees(gps[2], gps[1]), degrees(gps[4], gps[3]))
    except (ValueError, KeyError, TypeError, ZeroDivisionError, OverflowError):
        return ''


def location(code, lang):
    return Locale.parse(lang).territories.get(code, code)


def capture(values, name, fallback):
    for raw in values:
        try:
            date = dt.datetime.fromisoformat(str(raw).strip('\x00')[:10].replace(':','-') + str(raw)[10:].strip('\x00'))
            if date.year >= 1800:
                return date.replace(tzinfo=None, microsecond=0).isoformat(), 'camera'
        except ValueError:
            pass
    match = re.search(r'(?<!\d)((?:19|20)\d{2})[-_.]?(\d\d)[-_.]?(\d\d)(?:[ _T-]?(\d\d)[:.-]?(\d\d)[:.-]?(\d\d))?(?!\d)', name)
    if match:
        try:
            return dt.datetime(*map(int, match.groups('0'))).isoformat(), 'filename'
        except ValueError:
            pass
    return (dt.datetime.fromtimestamp(fallback).replace(microsecond=0).isoformat(), 'file') if fallback else ('', 'unknown')


def jpeg(image, output, size, quality):
    image.thumbnail((size, size), Image.Resampling.LANCZOS)
    if image.has_transparency_data:
        rgba = image.convert('RGBA')
        image = Image.new('RGB', rgba.size, 'white')
        image.paste(rgba, mask=rgba.getchannel('A'))
    clean = image.convert('RGB')
    clean.info.clear()
    clean.save(output, 'JPEG', quality=quality)


def picture(path, out, name, fallback):
    with Image.open(path) as im:
        if im.width * im.height > Image.MAX_IMAGE_PIXELS:
            raise ValueError('Photo exceeds 65 megapixels')
        exif = im.getexif()
        cam = exif.get_ifd(34665)
        date, source = capture([cam.get(36867), exif.get(36867), cam.get(36868),
                                exif.get(306), im.info.get('creation_time')], name, fallback)
        code = gps_country(exif.get_ifd(34853))
        rotated = ImageOps.exif_transpose(im)
        jpeg(rotated, out / 'view.jpg', 2560, 90)
        jpeg(rotated, out / 'thumb.jpg', 480, 84)
    return date, source, code, 0


def movie(path, out, name, fallback):
    # Reject playlists and external protocols, and remove location tags from derivatives.
    inp = ['-v', 'error', '-protocol_whitelist', 'file', '-f', 'mov']
    info = json.loads(subprocess.check_output(
        ['ffprobe', *inp, '-show_format', '-show_streams', '-of', 'json', str(path)],
        timeout=30, stderr=subprocess.DEVNULL))
    stream = next((s for s in info['streams'] if s['codec_type'] == 'video'), None)
    if not stream or stream['width'] * stream['height'] > 35_000_000:
        raise ValueError('Unsupported video')
    tags = info['format'].get('tags', {})
    date, source = capture([tags.get('com.apple.quicktime.creationdate'),
                            tags.get('creation_time'), stream.get('tags', {}).get('creation_time')], name, fallback)
    geo = re.match(r'^([+-][\d.]+)([+-][\d.]+)', tags.get('com.apple.quicktime.location.ISO6709', tags.get('location','')))
    code = country(*map(float, geo.groups())) if geo else ''
    length = float(info['format'].get('duration', 0))
    if not math.isfinite(length) or length > 3600:
        raise ValueError('Unsupported video duration')
    cmd = ['ffmpeg', '-nostdin', *inp, '-threads', '2', '-i', str(path), '-map_metadata', '-1', '-map_chapters', '-1']
    subprocess.run([*cmd, '-frames:v', '1', '-vf', 'scale=480:480:force_original_aspect_ratio=decrease',
                    '-q:v','3', str(out / 'thumb.jpg')], check=True, timeout=60, stderr=subprocess.DEVNULL)
    if not (out / 'thumb.jpg').exists():
        raise ValueError('No video frame')
    subprocess.run([*cmd, '-map', '0:v:0', '-map', '0:a:0?', '-c:v', 'libx264', '-threads', '3',
                    '-vf', "scale=w='min(1600,iw)':h='min(1600,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,format=yuv420p",
                    '-crf', '22', '-preset', 'veryfast', '-c:a', 'aac', '-movflags', '+faststart',
                    str(out / 'view.mp4')], check=True, timeout=900, stderr=subprocess.DEVNULL)
    return date, source, code, length


def add(path, name, profile, folder='', private=True, fallback=None, keep_copies=False):
    extension = Path(name).suffix.lower()
    if extension not in PICTURES | MOVIES:
        raise ValueError('Unsupported file type')
    with path.open('rb') as f:
        digest = hashlib.file_digest(f, 'sha256').hexdigest()
    uid = ident()
    is_video = extension in MOVIES

    def duplicate(db):
        return not keep_copies and db.execute(
            "SELECT id FROM photos WHERE profile=? AND digest=?", (profile, digest)).fetchone()

    with closing(connect()) as db, db:
        if duplicate(db):
            return False
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='processing-') as tmp:
        out = Path(tmp)
        taken, source, code, duration = (movie if is_video else picture)(path, out, name, fallback)
        shutil.copyfile(path, out / 'original')
        with closing(connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if duplicate(db):
                return False
            db.execute("""INSERT INTO photos(id,profile,digest,original,folder,taken,source,country,
                        video,duration,private,imported) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (uid, profile, digest, name, folder, taken, source, code,
                        is_video, duration, private, int(time.time())))
            out.rename(ROOT / 'media' / uid)
    return uid


def purge(now):
    with closing(connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('DELETE FROM remembered WHERE expires<=?',(now,))
        db.execute('DELETE FROM books WHERE id IN (SELECT id FROM removed_books WHERE deleted<=?)',(now - MONTH,))
        expired = {r[0] for r in db.execute('SELECT id FROM photos WHERE deleted<=?', (now - MONTH,))}
        if not expired:
            return 0
        for row in db.execute('SELECT id,document FROM books').fetchall():
            doc = json.loads(row['document'])
            if doc.get('coverId') in expired:
                del doc['coverId']
            for section in doc['sections']:
                section['ids'] = [i for i in section['ids'] if i not in expired]
                if 'sizes' in section:
                    section['sizes'] = {i:v for i,v in section['sizes'].items() if i not in expired}
            if json.dumps(doc) != row['document']:
                db.execute('UPDATE books SET document=?,version=version+1 WHERE id=?', (json.dumps(doc),row['id']))
        for uid in expired:
            folder = ROOT / 'media' / uid
            if folder.exists():
                shutil.rmtree(folder)
            db.execute('DELETE FROM photos WHERE id=?', (uid,))
            db.execute('DELETE FROM people WHERE NOT EXISTS (SELECT 1 FROM faces WHERE person=people.id)')
    return len(expired)


def pretty_name(row):
    when = row['taken'].replace('T', '_').replace(':','-') if row['source'] not in ('unknown','file') else 'Undated'
    ext = Path(row['original']).suffix.lower()
    return f"{when}_{row['id'][:12]}{ext}"
