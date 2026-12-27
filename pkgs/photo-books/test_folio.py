from contextlib import closing
import io
import json
import secrets
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from pypdf import PdfReader

import books
import library as lib
import server


class Folio(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = patch.object(lib,'ROOT',Path(temp.name))
        root.start()
        self.addCleanup(root.stop)
        lib.initialize()
        server.attempts.clear()
        server.sessions.clear()
        self.client=server.app.test_client()
        self.admin={'X-Album-Login':'owner@example.invalid','X-Album-Owner':'1',
                    'X-Folio':'1','Origin':server.ORIGIN}
        self.pw=secrets.token_urlsafe(24)
        self.url='/api/hjalte'
        r=self.client.post(self.url+'/unlock',headers=self.admin,json={'password':self.pw})
        self.assertEqual(r.status_code,200)
        self.h={**self.admin,'X-Album-Session':r.json['token']}
        self.ids=[]
        for i in [1,2,3]:
            img=Image.new('RGB',(90,100),(30*i,140,90))
            path=lib.ROOT/f'202{i}-12-01 095012.jpg'
            img.save(path)
            self.ids.append(lib.add(path,path.name,'hjalte',private=i!=1))

    def post(self,path,**body):
        return self.client.post(self.url+path,json=body,headers=self.h)

    def test_password_and_profile_boundaries(self):
        other={'X-Album-Login':'family@example.invalid','Origin':server.ORIGIN,'X-Folio':'1'}
        self.assertEqual(self.client.get('/api/profiles',headers=other).status_code,403)
        self.assertEqual(self.client.post('/api/members',headers=self.h,json={'login':other['X-Album-Login']}).status_code,200)
        r=self.client.post('/api/create',headers=other,json={'name':'Parent','password':secrets.token_hex(8)})
        pid=r.json['id']
        wrong={**other,'X-Album-Session':r.json['token']}
        self.assertEqual(self.client.get(self.url+'/library?mode=all',headers=wrong).status_code,403)
        self.assertEqual(self.client.get(self.url+'/library?mode=trash',headers=wrong).status_code,403)
        self.assertEqual(self.client.post(self.url+'/unlock',headers=other,json={'password':'wrong'}).status_code,403)
        self.assertEqual(self.client.get('/api/'+pid+'/library?mode=all',headers=self.h).status_code,403)
        for kind in ('thumb','leaf','view','original'):
            r=self.client.get(self.url+'/media/'+self.ids[1]+'/'+kind,headers=wrong)
            self.assertEqual(r.status_code,404)
        self.assertEqual(self.client.post(self.url+'/edit',json={},headers={**self.h,'Origin':'https://else.invalid'}).status_code,403)
        self.assertEqual(self.client.post('/api/lock',headers=self.h,json={}).status_code,200)
        self.assertEqual(self.client.get(self.url+'/library',headers=self.h).status_code,401)

    def test_delete_restore_and_expire(self):
        a,b,_=self.ids
        self.post('/edit',ids=[a,b],action='delete')
        r=self.client.get(self.url+'/library',headers=self.admin)
        self.assertEqual(r.json['items'],[])
        self.assertEqual(self.client.get(self.url+'/media/'+a+'/view',headers=self.admin).status_code,404)
        self.assertEqual(len(self.client.get(self.url+'/library?mode=trash',headers=self.h).json['items']),2)
        self.assertEqual(lib.purge(time.time()+29*86400),0)
        self.assertEqual(self.post('/edit',ids=[a],action='restore').status_code,200)
        self.assertEqual(lib.purge(time.time()+lib.MONTH+1),1)
        self.assertFalse((lib.ROOT/'media'/b).exists())
        self.assertTrue((lib.ROOT/'media'/a/'original').is_file())


    def test_book_and_pdf_privacy(self):
        doc=self.post('/draft',ids=self.ids,lang='da').json
        doc['private']=False
        doc['text']='Sommer på øen'
        doc['sections'][1]['text']='Private chapter'
        saved=self.post('/books',**doc)
        self.assertEqual(saved.status_code,200)
        result=self.client.get(self.url+'/library',headers=self.admin).json
        self.assertEqual(len(result['items']),1)
        self.assertEqual(len(result['books'][0]['sections']),1)
        self.assertNotIn(self.ids[1],str(result))
        for mode,headers,pages in [('family',self.admin,2),('all',self.h,4),('private',self.h,3)]:
            url=self.url+'/books/'+saved.json['id']+'/A5?mode='+mode
            res=self.client.get(url,headers=headers)
            pdf=PdfReader(io.BytesIO(res.data))
            self.assertEqual(len(pdf.pages),pages)
            text=' '.join(page.extract_text() for page in pdf.pages)
            self.assertIn('Sommer på øen',text)
            self.assertEqual('Private chapter' in text,mode!='family')
        doc.update(saved.json)
        self.assertEqual(self.post('/books',**doc).status_code,200)
        self.assertEqual(self.post('/books',**doc).status_code,409)

    def test_book_formatting_and_text_section_privacy(self):
        a,b,c=self.ids
        essay=dict(title='Prologue',text='Our first day',textOnly=True,ids=[],
                   style=dict(font='italic',align='center',size='large'))
        photos=dict(title='Coast',text='Dusk',ids=[a,b],sizes={a:'large',b:'small'})
        hidden=dict(title='Private chapter',text='Private notes',ids=[c],sizes={c:'fill'})
        doc=dict(title='Summer',text='By the sea',lang='en',private=False,
                 style=dict(font='sans'),coverSize='fill',coverId=c,sections=[essay,photos,hidden])
        saved=self.post('/books',**doc)
        self.assertEqual(saved.status_code,200)
        library=self.url+'/library'
        all_books=self.client.get(library+'?mode=all',headers=self.h).json['books']
        self.assertEqual(all_books,[dict(doc,**saved.json)])
        family=self.client.get(library,headers=self.admin).json['books'][0]
        self.assertEqual(family['sections'],[essay,dict(photos,ids=[a],sizes={a:'large'})])
        self.assertNotIn(b,str(family))
        self.assertNotIn(c,str(family))
        path=self.url+'/books/'+saved.json['id']+'/A4?layout=1'
        view=self.client.get(path,headers=self.admin).json
        self.assertEqual(view['pages'][0]['photos'][0]['id'],a)
        self.assertNotIn(c,str(view))
        self.assertNotIn('Private notes',str(view))
        self.assertEqual(self.client.get(path+'&mode=all',headers=self.admin).status_code,403)
        self.assertEqual(self.client.post(self.url+'/layout/A4',json=doc,headers=self.admin).status_code,403)
        self.post('/edit',ids=[a],action='delete')
        self.assertEqual(self.client.get(library,headers=self.admin).json['books'],[])
        self.assertEqual(lib.purge(time.time()+lib.MONTH+1),1)
        with closing(lib.connect()) as db:
            row=db.execute('SELECT document,version FROM books WHERE id=?',(saved.json['id'],)).fetchone()
            self.assertNotIn(a,row['document'])
            self.assertEqual(row['version'],2)

    def test_book_layout_validation(self):
        a,b,_=self.ids
        section=dict(title='Morning',text='Breakfast',ids=[a])
        doc=dict(title='Trip',text='',lang='en',private=True,sections=[section])
        for invalid in [dict(style={'size':'giant'}),dict(coverSize='giant'),dict(coverId=b),dict(style=None),
                        dict(style={'test':'value'}),dict(sections=[])]:
            with self.subTest(invalid=invalid):
                self.assertEqual(self.post('/books',**dict(doc,**invalid)).status_code,400)
        for invalid in [dict(style={'font':'unknown'}),dict(sizes={a:'giant'}),dict(sizes={b:'large'}),
                        dict(ids=[]),dict(textOnly=True),dict(ids=[],textOnly=True,text='   '),
                        dict(textOnly='yes')]:
            with self.subTest(invalid=invalid):
                body=dict(doc,sections=[section,dict(section,**invalid)])
                self.assertEqual(self.post('/books',**body).status_code,400)
        essay=dict(section,ids=[],textOnly=True)
        self.assertEqual(self.post('/books',**dict(doc,sections=[essay])).status_code,400)
        draft=dict(doc,title='',sections=[dict(essay,title='',text=''),dict(section,ids=[])])
        self.assertEqual(server.validate_book(draft,set(),preview=True),draft)
        self.assertEqual(server.validate_book(dict(draft,sections=[]),set(),preview=True)['sections'],[])
        self.assertEqual(self.post('/layout/A4',**draft).status_code,200)
        missing=dict(section,ids=['x'*32])
        self.assertEqual(self.post('/layout/A4',**dict(draft,sections=[missing])).status_code,409)

    def test_edit_reader_and_print_share_layout(self):
        a,b,c=self.ids
        for uid,width in [(a,1600),(b,1800)]:
            Image.new('RGB',(width,1000),'navy').save(lib.ROOT/'media'/uid/'view.jpg')
        doc=dict(title='På tur',text='\n'.join('Dag '+str(i) for i in range(10)),
                 private=True,lang='da',coverId=c,coverSize='fill',sections=[
                     dict(title='Havet',text='August',ids=[a,b,c],sizes={c:'large'}),
                     dict(title='Aften',text='Lang tekst. '*300+'Godnat',textOnly=True,ids=[],
                          style=dict(font='italic',size='large',align='center'))])
        saved=self.post('/books',**doc).json
        for paper in ['A5','A4']:
            path=self.url+'/books/'+saved['id']+'/'+paper+'?mode=all'
            with patch.object(books,'pdf',side_effect=AssertionError('Layout generated a PDF')):
                draft=self.post('/layout/'+paper,**doc).json
                self.assertEqual(self.client.get(path+'&layout=1',headers=self.h).json,draft)
            pages=draft['pages']
            pdf=PdfReader(io.BytesIO(self.client.get(path,headers=self.h).data))
            self.assertEqual(len(pdf.pages),len(pages))
            self.assertEqual(pages[0]['photos'][0]['id'],c)
            self.assertTrue(pages[0]['photos'][0]['fill'])
            self.assertIn('Dag 9',pdf.pages[1].extract_text())
            self.assertIn('Godnat',pdf.pages[-1].extract_text())
            self.assertEqual(pages[-1]['lines'][-1]['font'],'Italic')
            self.assertEqual([p['id'] for p in pages[2]['photos']],[a,b])
            self.assertAlmostEqual(*[p['w'] for p in pages[2]['photos']])
            for page,printed in zip(pages,pdf.pages):
                self.assertEqual(len(page['photos']),len(printed.images))
                for photo in page['photos']:
                    self.assertGreater(photo['w'],0)
                    self.assertGreater(photo['h'],0)
                    self.assertLessEqual(photo['y']+photo['h'],draft['height'])
                self.assertTrue(all(0<line['y']<draft['height'] for line in page['lines']))
        res=self.client.get(self.url+'/media/'+a+'/leaf',headers=self.h)
        self.assertEqual(Image.open(io.BytesIO(res.data)).size,(1280,800))
        self.assertIn('no-store',res.headers['Cache-Control'])

    def test_portable_copy(self):
        self.post('/edit',ids=self.ids[:1],action='delete')
        href=self.post('/archive').json['href']
        res=self.client.get(href,headers=self.admin)
        with zipfile.ZipFile(io.BytesIO(res.data)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()),3)
            manifest=json.loads(z.read('Folio.json'))
            self.assertEqual({p['id'] for p in manifest['photos']},set(self.ids[1:]))
        self.assertEqual(self.client.get(href,headers=self.admin).status_code,404)

    def test_offline_country_and_date(self):
        self.assertEqual(lib.country(59.33,18.06),'SE')
        self.assertEqual(lib.country(55.6761,12.5683),'DK')
        self.assertEqual(lib.capture(['2022:12:31 23:59:59'],'2024-01-02.jpg',0),
                         ('2022-12-31T23:59:59','camera'))

    def test_remember_opt_in_and_lock(self):
        def resume():
            return self.client.post('/api/device',json={'action':'resume'},headers=self.admin)
        self.assertEqual(resume().json,{})
        res=self.post('/unlock',password=self.pw,remember=True)
        for flag in ('HttpOnly','Secure','SameSite=Strict','Max-Age=2592000','Path=/api/device'):
            self.assertIn(flag,res.headers['Set-Cookie'])
        server.sessions.clear()
        session=resume().json
        self.assertTrue(session['remembered'])
        h={**self.admin,'X-Album-Session':session['token']}
        self.assertEqual(self.client.get(self.url+'/library?mode=all',headers=h).status_code,200)
        self.assertEqual(self.client.post('/api/device',json={'action':'forget'},headers=h).status_code,200)
        self.assertEqual(self.client.get(self.url+'/library?mode=all',headers=h).status_code,401)
        self.assertEqual(resume().json,{})

    def test_remember_expiry_change_and_origin(self):
        res=self.post('/unlock',password=self.pw,remember=True)
        session=res.json
        self.h['X-Album-Session']=session['token']
        bad={**self.admin,'Origin':'https://else.invalid'}
        self.assertEqual(self.client.post('/api/device',json={'action':'resume'},headers=bad).status_code,403)
        with patch.object(server.time,'time',return_value=time.time()+lib.MONTH+1):
            self.assertEqual(self.client.post('/api/device',json={'action':'resume'},headers=self.admin).json,{})
        session=self.post('/unlock',password=self.pw,remember=True).json
        self.h['X-Album-Session']=session['token']
        self.assertTrue(self.client.post('/api/device',json={'action':'resume'},headers=self.admin).json['remembered'])
        self.assertEqual(self.post('/password',old=self.pw,password=secrets.token_urlsafe(24)).status_code,200)
        self.assertEqual(self.client.post('/api/device',json={'action':'resume'},headers=self.admin).json,{})

    def test_book_removal_restore_and_preview(self):
        doc=self.post('/draft',ids=self.ids,lang='en').json
        book=self.post('/books',**doc).json
        path='/books/'+book['id']
        for paper in ['A4','A5']:
            url=self.url+path+'/'+paper+'?mode=all'
            pdf=PdfReader(io.BytesIO(self.client.get(url,headers=self.h).data))
            pages=self.client.get(url+'&page=0',headers=self.h).json
            self.assertEqual(pages['pages'],len(pdf.pages))
            preview=self.client.get(url+'&page=2',headers=self.h)
            self.assertEqual(Image.open(io.BytesIO(preview.data)).height,1440)
            self.assertEqual(self.client.get(url+'&page=2',headers=self.admin).status_code,403)
        self.assertEqual(self.client.post(self.url+path+'/change',headers=self.admin,json={'action':'remove','version':1}).status_code,403)
        self.assertEqual(self.post(path+'/change',action='remove',version=1).status_code,200)
        self.assertEqual(self.client.get(url,headers=self.h).status_code,404)
        gone=self.client.get(self.url+'/library?mode=trash',headers=self.h).json['removed']
        self.assertEqual(gone[0]['title'],doc['title'])
        self.assertEqual(self.post(path+'/change',action='restore',version=gone[0]['version']).status_code,200)
        self.assertEqual(self.client.get(url,headers=self.h).status_code,200)
        self.post(path+'/change',action='remove',version=3)
        lib.purge(time.time()+lib.MONTH+1)
        self.assertEqual(self.post(path+'/change',action='restore',version=4).status_code,404)
        self.assertEqual(len(self.client.get(self.url+'/library?mode=all',headers=self.h).json['items']),3)

    def test_folders_organize_restore_and_zip(self):
        self.assertEqual(self.post('/folder',name='Cabin').status_code,200)
        self.assertEqual(self.post('/folder',name='../escape').status_code,400)
        self.post('/edit',action='folder',ids=self.ids[:1],value='Cabin')
        plan=self.post('/organize',action='preview',method='smart').json
        self.assertEqual(plan['count'],2)
        self.assertEqual(self.post('/organize',action='apply',method='smart',groups=plan['groups']).status_code,200)
        href=self.post('/archive').json['href']
        archive=self.client.get(href,headers=self.admin)
        with zipfile.ZipFile(io.BytesIO(archive.data)) as z:
            self.assertIsNone(z.testzip())
            self.assertTrue(any(f.startswith('Originals/Cabin/') for f in z.namelist()))
            self.assertTrue(any(f.startswith('Originals/2022/') for f in z.namelist()))
        self.post('/edit',action='folder',ids=self.ids[1:2],value='Manual')
        self.assertEqual(self.post('/organize',action='undo').json['count'],1)
        rows=self.client.get(self.url+'/library?mode=all',headers=self.h).json['items']
        self.assertEqual([r['folder'] for r in rows],['Cabin','Manual',''])

    def test_faces_and_search_are_profile_private(self):
        person=lib.ident()
        face=lib.ident()
        with closing(lib.connect()) as db,db:
            db.execute("INSERT INTO people VALUES(?,?,'')",(person,'hjalte'))
            db.execute('INSERT INTO faces VALUES(?,?,?,?,?)',(face,self.ids[0],person,'[0.1,0.2,0.3,0.4]',bytes(512)))
        self.assertEqual(self.post('/person',action='rename',person=person,name='Kim Fisher').status_code,200)
        self.assertNotIn('Kim Fisher',self.client.get(self.url+'/library',headers=self.admin).get_data(as_text=True))
        self.assertEqual(self.client.get(self.url+'/library?mode=all',headers=self.h).json['people'][0]['name'],'Kim Fisher')
        res=self.client.post('/api/create',headers=self.admin,json={'name':'Other','password':secrets.token_urlsafe(24)})
        other={**self.admin,'X-Album-Session':res.json['token']}
        for headers in [self.admin,other]:
            self.assertEqual(self.client.get(self.url+'/faces/'+face,headers=headers).status_code,403)
            self.assertEqual(self.client.post(self.url+'/search',json={'query':'Kim','mode':'all'},headers=headers).status_code,403)
        self.assertEqual(self.client.get('/api/'+res.json['id']+'/faces/'+face,headers=other).status_code,404)
        self.assertEqual(self.post('/person',action='separate',person=person,face=face,name='Kim F').status_code,200)
        self.assertEqual(self.post('/index',enabled=False).status_code,200)
        self.assertEqual(self.client.get(self.url+'/faces/'+face,headers=self.h).status_code,404)
