"""Trip drafts and a print layout shared by both paper sizes."""
from collections import defaultdict, Counter
import datetime as dt
import io
import os
from pathlib import Path
import threading
import subprocess
from babel.dates import format_date, format_interval
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, A5
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
import library
from library import location

FONTS = Path(os.environ["PHOTO_FONTS"])
for name, font in [('Text','DejaVuSans'), ('Title','DejaVuSerif'), ('Label','DejaVuSans-Bold')]:
    pdfmetrics.registerFont(TTFont(name, FONTS / (font + '.ttf')))
rendering = threading.Lock()


def day(row):
    return row['taken'][:10] if row['source'] not in ('unknown','file') else ''


def trips(rows):
    bydate = defaultdict(list)
    for row in rows:
        if day(row) and not row['video']:
            bydate[day(row)].append(row)
    events = []
    for iso, photos in sorted(bydate.items()):
        date = dt.date.fromisoformat(iso)
        codes = Counter(r['country'] for r in photos if r['country'])
        groups = defaultdict(list)
        for r in photos:
            code = r['country'] or (next(iter(codes)) if len(codes)==1 else '')
            groups[code].append(r)
        for code, items in groups.items():
            previous = events[-1] if events else None
            if (previous and (date - previous['last']).days <= 3 and
                    (date - previous['first']).days <= 13 and code == previous['place']):
                previous['photos'].extend(items)
                previous['last'] = date
            else:
                events.append(dict(place=code, first=date, last=date, photos=items[:]))
    return [e['photos'] for e in reversed(events) if len(e['photos']) >= 2]


def draft(rows, lang):
    da = lang=='da'
    rows = sorted(rows, key=lambda r:(day(r) or 'z', r['taken'], r['id']))
    codes = Counter(r['country'] for r in rows if r['country'])
    place = location(next(iter(codes)), lang) if len(codes)==1 else ''
    grouped = defaultdict(list)
    for r in rows:
        grouped[day(r)].append(r['id'])
    dates = [dt.date.fromisoformat(d) for d in grouped if d]
    title = place or ('Øjeblikke' if da else 'Moments')
    if dates:
        first, last = dates[0], dates[-1]
        span = format_interval(first,last,skeleton='yMMMd',locale=lang)
        title += ' · ' + format_date(first, 'y' if place else 'MMMM y', locale=lang)
        if place:
            intro = (f"Vi tog til {place}. Her er de øjeblikke fra turen, vi gerne vil huske." if da else
                     f"Our time in {place}, told through the moments we stopped to photograph.")
        else:
            intro = ('Små glimt af de dage, vi gerne vil huske.' if da else
                     'A few small moments from days worth remembering.')
        intro = span + '\n' + intro
    else:
        intro = 'Fra vores fotoalbum' if da else 'From our family album'
    sections = []
    for d, ids in grouped.items():
        heading = (format_date(dt.date.fromisoformat(d),'EEEE d. MMMM' if da else 'EEEE, MMMM d',locale=lang)
                   if d else ('Fra albummet' if da else 'From the album'))
        sections.append(dict(title=heading[0].upper()+heading[1:], text='', ids=ids))
    return dict(title=title, text=intro, sections=sections, lang=lang, private=True)


def visible(document, permitted):
    sections = []
    for section in document['sections']:
        ids = [i for i in section['ids'] if i in permitted]
        if ids:
            sections.append(dict(section,ids=ids))
    return dict(document,sections=sections) if sections else None


def lines(text, font, size, width):
    for paragraph in text.split('\n'):
        current = ''
        for word in paragraph.split():
            if current and pdfmetrics.stringWidth(current+' '+word,font,size)>width:
                yield current
                current = ''
            for char in (' ' if current else '') + word:
                if pdfmetrics.stringWidth(current+char,font,size)>width:
                    yield current
                    current = ''
                current += char
        yield current


def pdf(doc, paper):
    with rendering:
        return print_book(doc, paper)


def preview(doc, paper, page):
    # The PDF and screen use exactly the same line breaks and pagination.
    with rendering:
        pdf_stream, pages = print_book(doc,paper,page)
    if not 1<=page<=pages:
        return None,pages
    result=subprocess.run(['pdftoppm','-singlefile','-jpeg','-jpegopt','quality=90',
                           '-scale-to','1440','-f',str(page),'-l',str(page),'-'],
                          input=pdf_stream.getvalue(),capture_output=True,check=True,timeout=25)
    return io.BytesIO(result.stdout),pages


def print_book(doc, paper, page=None):
    # Work in A5 points and scale everything, margins included, for A4.
    out = io.BytesIO()
    size = A5 if paper == 'A5' else A4
    w, h = A5
    scale = min(size[0]/w, size[1]/h)
    c = Canvas(out, pagesize=size, pageCompression=1)
    c.setTitle(doc['title'])
    c.setAuthor('Folio')
    margin, width = 34, w-68
    green, ink, faint = '#23584E', '#192F29', '#68746F'
    da = doc['lang'] == 'da'

    def label(x,y,string, font='Text', sz=10, color=ink):
        c.setFillColor(colors.HexColor(color))
        c.setFont(font,sz)
        c.drawString(x,y,string)

    def start(kind):
        c.scale(scale,scale)
        c.setFillColor(colors.HexColor('#FCFBF6'))
        c.rect(0,0,w,h,stroke=0,fill=1)
        label(margin,h-36,kind, 'Label',8,green)
        c.setStrokeColor(colors.HexColor('#D1D8CC'))
        c.line(margin,43,w-margin,43)
        label(margin,26,'F O L I O', 'Label',7,faint)
        label(w-margin-19,26,'%02d'%c.getPageNumber(),'Text',8,faint)
        return h-66

    def writing(title, text, kind, cover):
        y = start(kind)
        for part,font,sz,lead in [(title,'Title',24 if cover else 19,30 if cover else 24),(text,'Text',10,15)]:
            if not part:
                continue
            for line in lines(part,font,sz,width):
                if y < 62:
                    c.showPage()
                    y=start(kind)
                label(margin,y,line,font,sz)
                y-=lead
            y-=6
        if y < 200:
            c.showPage()
            y=start(kind)
        return y

    def photo(uid,y,extent):
        if page is not None and c.getPageNumber()!=page:
            return
        # View copies are orientation-correct, large and contain no EXIF.
        c.drawImage(str(library.ROOT/'media'/uid/'view.jpg'), margin,y,width,extent,
                    preserveAspectRatio=True, anchor='c')

    sections = doc['sections']
    top = writing(doc['title'],doc['text'],'F O T O B O G' if da else 'P H O T O   B O O K',True)
    photo(sections[0]['ids'][0],57,top-57)
    c.showPage()
    for index,section in enumerate(sections,1):
        header = ('K A P I T E L' if da else 'C H A P T E R') + f'    /    {index:02d}'
        top = writing(section['title'],section['text'],header,False)
        ids = section['ids'][:]
        while ids:
            count = 2 if len(ids)>1 and top>345 else 1
            slot = (top-57-(count-1)*12)/count
            for i in range(count):
                photo(ids.pop(0),top-slot-i*(slot+12),slot)
            c.showPage()
            if ids:
                top = start(header)
    pages = c.getPageNumber()-1
    c.save()
    out.seek(0)
    return out if page is None else (out,pages)
