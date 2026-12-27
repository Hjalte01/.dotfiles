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
        for kind in ('thumb','view','original'):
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
