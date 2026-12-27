"""Trip drafts and a print layout shared by both paper sizes."""
from collections import defaultdict, Counter
import datetime as dt
from functools import lru_cache
from PIL import Image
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
FACES = {'Text':'DejaVuSans', 'Title':'DejaVuSerif', 'Italic':'DejaVuSerif-Italic',
         'Label':'DejaVuSans-Bold'}
for name, font in FACES.items():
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
        # A photo chapter whose images were filtered out must not reveal its prose.
        if not ids and not section.get('textOnly'):
            continue
        part = dict(section,ids=ids)
        if 'sizes' in part:
            part['sizes'] = {i:part['sizes'][i] for i in ids if i in part['sizes']}
        sections.append(part)
    if any(s['ids'] for s in sections):
        result = dict(document,sections=sections)
        if result.get('coverId') not in permitted:
            result.pop('coverId',None)
        return result
    return None


def lines(text, font, size, width):
    """Wrap once in print points, including unbroken words and paragraph breaks."""
    space = pdfmetrics.stringWidth(' ', font, size)
    for paragraph in text.split('\n'):
        current, used = '', 0
        for word in paragraph.split():
            length = pdfmetrics.stringWidth(word, font, size)
            if current and used + space + length > width:
                yield current
                current, used = '', 0
            if length > width:
                for char in word:
                    advance = pdfmetrics.stringWidth(char, font, size)
                    if used + advance > width:
                        yield current
                        current, used = '', 0
                    current += char
                    used += advance
            else:
                if current:
                    current += ' '
                    used += space
                current += word
                used += length
        yield current


@lru_cache(maxsize=2048)
def ratio(path):
    # Derivatives are immutable. Only read their headers, never decode a whole book.
    with Image.open(path) as image:
        return image.width / image.height


def view(uid):
    return library.ROOT / 'media' / uid / 'view.jpg'


PINE, INK, GOLD, PAPER = '#193F36', '#263A34', '#BC9358', '#FFFEFA'
W, H = A5
MARGIN = 32
WIDTH = W - 2 * MARGIN


def sheet(index, background=PAPER):
    return dict(section=index, background=background, marks=[], lines=[], photos=[])


def rule(page, x, y, width, height=.7, color=GOLD):
    page['marks'].append(dict(x=x, y=y, w=width, h=height, color=color))


def label(page, value, y, font, size, color, align='left', field='', margin=MARGIN):
    width = pdfmetrics.stringWidth(value, font, size)
    x = {'left':margin, 'right':W-margin-width, 'center':(W-width)/2}[align]
    page['lines'].append(dict(x=x, y=y, value=value, font=font, size=size, color=color, field=field))


def frame(page, uid, top, bottom, size):
    width = WIDTH
    height = bottom - top
    if size != 'fill':
        aspect = ratio(view(uid))
        if size == 'large':
            width += 18
            height += 12
        width = min(width, height * aspect)
        if size == 'small':
            width *= .72
        height = width / aspect
    page['photos'].append(dict(id=uid, x=(W-width)/2, y=(top+bottom-height)/2,
                               w=width, h=height, fill=size=='fill'))


def typography(part, cover=False):
    style = part.get('style', {})
    align = style.get('align', 'center' if cover else 'left')
    face = {'sans':'Text', 'serif':'Title', 'italic':'Italic'}[style.get('font','serif')]
    size = {'small':9.5, 'normal':11, 'large':13}[style.get('size','normal')]
    return align, face, size


def cover_page(doc):
    page = sheet(-1, PINE)
    for x in (13, W-13):
        rule(page, x, 13, .55, H-26)
    for y in (13, H-13):
        rule(page, 13, y, W-26, .55)
    kind = 'F O T O B O G' if doc['lang']=='da' else 'P H O T O   B O O K'
    label(page, kind, 50, 'Label', 8, '#E7CA93', 'center')
    align, face, size = typography(doc, True)
    # Reserve room for a photograph even with a long title.
    for title_size in (29, 25, 21, 17, 14):
        title = list(lines(doc['title'].replace('\n',' '), 'Title', title_size, WIDTH))
        if len(title) * title_size <= 105:
            break
    y = 69
    for line in title:
        label(page, line, y + title_size, 'Title', title_size, PAPER, align, 'title')
        y += title_size * 1.22
    intro = list(lines(doc['text'], face, size, WIDTH-12)) if doc['text'] else []
    lead = size*1.52
    bottom = H-49-min(len(intro),5)*lead
    uid = doc.get('coverId') or next((s['ids'][0] for s in doc['sections'] if s['ids']), None)
    if uid:
        frame(page, uid, y+21, bottom-16, doc.get('coverSize','auto'))
    for i, line in enumerate(intro[:5]):
        label(page, line, bottom+size+i*lead, face, size, '#F5EFDF', align, 'text', MARGIN+6)
    rule(page, W/2-13, H-32, 26, 1)
    return page, intro[5:]


def layout(doc, paper):
    """One top-down display list for the editable SVG, reader, JPEG and PDF."""
    cover, overflow = cover_page(doc)
    pages = [cover]
    da = doc['lang']=='da'

    def next_page(index):
        page = sheet(index)
        pages.append(page)
        if index < 0:
            chapter = 'I N D L E D N I N G' if da else 'I N T R O D U C T I O N'
        else:
            chapter = ('K A P I T E L' if da else 'C H A P T E R') + f'    {index+1:02d}'
        label(page, chapter, 35, 'Label', 7.6, PINE)
        rule(page, MARGIN, 45, 28, 1.2)
        side = 'left' if len(pages)%2==0 else 'right'
        label(page, f'{len(pages):02d}', H-23, 'Text', 8, '#596860', side)
        return page

    for index, part in enumerate([doc, *doc['sections']], -1):
        if index < 0 and not overflow:
            continue
        page = next_page(index)
        align, face, size = typography(part, index < 0)
        heading = [] if index < 0 else list(lines(part['title'],'Title',21,WIDTH))
        body = overflow if index < 0 else list(lines(part['text'],face,size,WIDTH)) if part['text'] else []
        ids = [] if index < 0 else part['ids']
        sizes = part.get('sizes', {})
        bottom = H-44
        y = 60
        if not ids:
            # Give a short piece of prose space to stand on its own.
            y += max(0, (bottom-y-len(heading)*27-len(body)*size*1.52-14)*.36)
        for block, field, font, pt, lead in [(heading,'title','Title',21,27),
                                             (body,'text',face,size,size*1.52)]:
            for line in block:
                if y+lead > bottom:
                    page, y = next_page(index), 60
                label(page, line, y+pt, font, pt, PINE if field=='title' else INK, align, field)
                y += lead
            if block:
                y += 10

        i = 0
        while i < len(ids):
            if bottom-y < 166:
                page, y = next_page(index), 60
            pair = ids[i:i+2]
            # Landscape pairs share a page. Portraits and large frames stand alone.
            double = (len(pair)==2 and bottom-y >= 355 and
                      all(sizes.get(uid)=='small' or
                          (sizes.get(uid,'auto')=='auto' and ratio(view(uid)) >= 1.1)
                          for uid in pair))
            slots = 2 if double else 1
            # Share a common edge even for two different landscape ratios.
            if double:
                weights = [1/ratio(view(uid)) for uid in pair]
                common = min(WIDTH, (bottom-y-14)/sum(weights))
                heights = [common*r for r in weights]
                top = (bottom+y-sum(heights)-14)/2
            else:
                heights, top = [bottom-y], y
            for j, uid in enumerate(pair[:slots]):
                frame(page, uid, top, top+heights[j], sizes.get(uid,'auto'))
                top += heights[j]+14
            i += slots
            if i < len(ids):
                page, y = next_page(index), 60

    # A4 and A5 have slightly different aspect ratios due to millimetre rounding.
    width, height = A4 if paper=='A4' else A5
    return dict(width=W, height=W*height/width, pages=pages)


def draw_page(c, page, height):
    def color(value):
        c.setFillColor(colors.HexColor(value))

    color(page['background'])
    c.rect(0, 0, W, height, stroke=0, fill=1)
    for r in page['marks']:
        color(r['color'])
        c.rect(r['x'], height-r['y']-r['h'], r['w'], r['h'], stroke=0, fill=1)
    for line in page['lines']:
        color(line['color'])
        c.setFont(line['font'], line['size'])
        c.drawString(line['x'], height-line['y'], line['value'])
    for photo in page['photos']:
        path = view(photo['id'])
        x, w, h = photo['x'], photo['w'], photo['h']
        y = height-photo['y']-h
        c.saveState()
        if photo['fill']:
            clip = c.beginPath()
            clip.rect(x, y, w, h)
            c.clipPath(clip, stroke=0)
            aspect = ratio(path)
            fw, fh = max(w, h*aspect), max(h, w/aspect)
            x, y = x+(w-fw)/2, y+(h-fh)/2
            w, h = fw, fh
        c.drawImage(str(path), x, y, w, h)
        c.restoreState()
    c.showPage()


def pdf(doc, paper, plan=None):
    plan = plan or layout(doc, paper)
    size = A5 if paper == 'A5' else A4
    out = io.BytesIO()
    with rendering:
        c = Canvas(out, pagesize=size, pageCompression=1)
        c.setTitle(doc['title'])
        c.setAuthor('Folio')
        for page in plan['pages']:
            c.scale(size[0]/W, size[0]/W)
            draw_page(c, page, plan['height'])
        c.save()
    out.seek(0)
    return out


def preview(doc, paper, page):
    plan = layout(doc, paper)
    total = len(plan['pages'])
    if not 1<=page<=total:
        return None,total
    plan['pages'] = [plan['pages'][page-1]]
    stream = pdf(doc, paper, plan)
    result=subprocess.run(['pdftoppm','-singlefile','-jpeg','-jpegopt','quality=90',
                           '-scale-to','1440','-'],
                          input=stream.getvalue(),capture_output=True,check=True,timeout=25)
    return io.BytesIO(result.stdout),total
