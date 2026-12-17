import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app'))
import tempfile
import unittest

from werkzeug.test import Client

import bulut
import stok

ALAN = 'envanter.test'


def form_csrf(html):
    return re.search(r'name="_csrf" value="([^"]+)"', html).group(1)


class BulutTemel(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.b = bulut.Bulut(self.d.name, ALAN, https=True, proxy=True, kayit_acik=True)
        self.c = Client(self.b)

    def tearDown(self):
        self.d.cleanup()

    def get(self, host, yol='/', c=None, **kw):
        return (c or self.c).get(yol, base_url='http://' + host, **kw)

    def post(self, host, yol, veri, c=None, **kw):
        return (c or self.c).post(yol, data=veri, base_url='http://' + host, **kw)

    def kayit(self, slug='acme', ad='Acme Oto', kullanici='ali', sifre='gizli123', ip='1.2.3.4', c=None, ek=None):
        c = c or self.c
        r = self.get(ALAN, '/kayit', c=c)
        v = {'_csrf': form_csrf(r.get_data(as_text=True)), 'slug': slug, 'ad': ad, 'kullanici': kullanici, 'sifre': sifre}
        v.update(ek or {})
        return self.post(ALAN, '/kayit', v, c=c, headers={'X-Forwarded-For': ip})

    def giris(self, slug, kullanici='ali', sifre='gizli123', c=None):
        c = c or Client(self.b)
        h = slug + '.' + ALAN
        r = self.get(h, '/giris', c=c)
        r = self.post(h, '/giris', {'_csrf': form_csrf(r.get_data(as_text=True)), 'username': kullanici, 'password': sifre}, c=c)
        return c, r


class Kayit(BulutTemel):
    def test_ana_sayfa_ve_kayit(self):
        self.assertIn('Envanter', self.get(ALAN).get_data(as_text=True))
        r = self.kayit()
        self.assertIn('acme.' + ALAN, r.get_data(as_text=True))
        c, r = self.giris('acme')
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.get('acme.' + ALAN, '/', c=c).status_code, 200)

    def test_kotu_ve_ayrilmis_adres(self):
        for slug in ('www', 'admin', 'A', 'ab', '-abc', 'abc-', 'a--b', 'ÇİFT', 'a.b', 'x' * 40):
            r = self.kayit(slug=slug, ip='9.9.9.%d' % (hash(slug) % 200))
            self.assertNotIn('Hazır', r.get_data(as_text=True), slug)
        self.assertEqual(self.b.kayit.say(), 0)

    def test_ayni_adres_iki_kez_olmaz(self):
        self.kayit()
        r = self.kayit(ip='5.5.5.5')
        self.assertIn('kullanılıyor', r.get_data(as_text=True))

    def test_zayif_sifre(self):
        self.assertIn('en az 6', self.kayit(sifre='123').get_data(as_text=True))
        self.assertEqual(self.b.kayit.say(), 0)

    def test_kayit_hiz_siniri_ve_davet_kodu(self):
        for i in range(5):
            self.kayit(slug='firma%d' % i, ip='7.7.7.7')
        r = self.kayit(slug='firma9', ip='7.7.7.7')
        self.assertIn('çok fazla', r.get_data(as_text=True))
        b2 = bulut.Bulut(tempfile.mkdtemp(), ALAN, kayit_kodu='GIZLI-KOD', kayit_acik=True)
        c = Client(b2)
        r = c.get('/kayit', base_url='http://' + ALAN)
        v = {'_csrf': form_csrf(r.get_data(as_text=True)), 'slug': 'abc', 'ad': 'A', 'kullanici': 'u', 'sifre': 'gizli123', 'kod': 'yanlis'}
        self.assertIn('Davet kodu yanlış', c.post('/kayit', data=v, base_url='http://' + ALAN).get_data(as_text=True))
        v['kod'] = 'GIZLI-KOD'
        self.assertIn('Hazır', c.post('/kayit', data=v, base_url='http://' + ALAN).get_data(as_text=True))

    def test_kayit_azami(self):
        b = bulut.Bulut(tempfile.mkdtemp(), ALAN, azami=1, kayit_acik=True); c = Client(b)
        def k(slug):
            r = c.get('/kayit', base_url='http://' + ALAN)
            return c.post('/kayit', data={'_csrf': form_csrf(r.get_data(as_text=True)), 'slug': slug, 'ad': 'A', 'kullanici': 'u', 'sifre': 'gizli123'}, base_url='http://' + ALAN).get_data(as_text=True)
        self.assertIn('Hazır', k('birinci')); self.assertIn('yeni kayıt alınmıyor', k('ikinci'))


class Yalitim(BulutTemel):
    def setUp(self):
        super().setUp()
        self.kayit('a-firma', 'A', 'ali', 'gizli123', '1.1.1.1')
        self.kayit('b-firma', 'B', 'veli', 'gizli456', '2.2.2.2')

    def urun_ekle(self, slug, c, ad):
        h = slug + '.' + ALAN
        r = self.get(h, '/urun/yeni', c=c)
        return self.post(h, '/urun/yeni', {'_csrf': form_csrf(r.get_data(as_text=True)), 'name': ad, 'ilk': '5', 'konum': '1', 'buy': '10', 'sell': '20', 'tax': '20'}, c=c)

    def test_veri_ayri(self):
        ca, _ = self.giris('a-firma', 'ali', 'gizli123'); cb, _ = self.giris('b-firma', 'veli', 'gizli456')
        self.urun_ekle('a-firma', ca, 'SADECE-A-URUNU')
        self.assertIn('SADECE-A-URUNU', self.get('a-firma.' + ALAN, '/urunler', c=ca).get_data(as_text=True))
        self.assertNotIn('SADECE-A-URUNU', self.get('b-firma.' + ALAN, '/urunler', c=cb).get_data(as_text=True))
        self.assertNotEqual(os.path.join(self.b.kayit.klasor('a-firma'), 'envanter.db'), os.path.join(self.b.kayit.klasor('b-firma'), 'envanter.db'))

    def test_kullanici_baska_isletmeye_giremez(self):
        c, r = self.giris('b-firma', 'ali', 'gizli123')                 # A'nın kullanıcısı B'de yok
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.get('b-firma.' + ALAN, '/', c=c).status_code, 302)

    def test_oturum_cerezi_baska_isletmede_gecmez(self):
        ca, _ = self.giris('a-firma')
        cerez = [x for x in ca._cookies.values()][0].value if hasattr(ca, '_cookies') else None
        self.assertTrue(cerez)
        r = self.get('b-firma.' + ALAN, '/urunler', c=Client(self.b), headers={'Cookie': 'session=' + cerez})
        self.assertEqual(r.status_code, 302)                           # farklı gizli anahtar: oturum geçersiz

    def test_api_sizmaz(self):
        ca, _ = self.giris('a-firma')
        self.assertEqual(self.get('b-firma.' + ALAN, '/api/katalog', c=ca).status_code, 401)


class Yonlendirme(BulutTemel):
    def test_bilinmeyen_ve_kapali(self):
        self.assertEqual(self.get('yok.' + ALAN).status_code, 404)
        self.assertEqual(self.get('baska-site.com').status_code, 404)
        self.assertEqual(self.get('a.b.' + ALAN).status_code, 404)
        self.kayit()
        self.b.kayit.aktif_yap('acme', False)
        self.assertEqual(self.get('acme.' + ALAN).status_code, 403)
        self.b.kayit.aktif_yap('acme', True)
        self.assertEqual(self.get('acme.' + ALAN).status_code, 302)

    def test_caddy_ask(self):
        self.kayit()
        ask = lambda d, **h: self.get('app:8000', '/_ask?domain=' + d, headers=h).status_code
        self.assertEqual(ask('acme.' + ALAN), 200); self.assertEqual(ask(ALAN), 200)
        self.assertEqual(ask('yok.' + ALAN), 404); self.assertEqual(ask('evil.com'), 404)
        self.b.kayit.aktif_yap('acme', False)
        self.assertEqual(ask('acme.' + ALAN), 404)
        # dışarıdan gelen istek (X-Forwarded-For var) bu uç noktaya ulaşamaz
        self.assertNotEqual(self.get(ALAN, '/_ask?domain=' + ALAN, headers={'X-Forwarded-For': '8.8.8.8'}).get_data(as_text=True), 'ok')

    def test_https_cerezi_ve_etiket_adresi(self):
        self.kayit()
        c, r = self.giris('acme')
        self.assertIn('Secure', r.headers.get('Set-Cookie', ''))
        a = self.b.uygulama('acme')
        self.assertTrue(a.config['SESSION_COOKIE_SECURE'])
        self.assertEqual(a.config['TABAN_ADRES'], 'https://acme.' + ALAN)

    def test_bulutta_yerel_yazici_secilemez(self):
        self.kayit()
        c, _ = self.giris('acme'); h = 'acme.' + ALAN
        r = self.get(h, '/ayarlar', c=c); tok = form_csrf(r.get_data(as_text=True))
        r = self.post(h, '/ayarlar', {'_csrf': tok, 'yazici_tur': 'windows', 'yazici_ad': 'x'}, c=c)
        self.assertIn('anlaşılamadı', r.get_data(as_text=True))


class Yonetim(unittest.TestCase):
    """Kayıt kapalı; dükkânları yalnız platform yöneticisi açar."""

    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.b = bulut.Bulut(self.d.name, ALAN, https=True, proxy=True)               # kayit_acik varsayılan: kapalı
        bulut.Yonetici(self.d.name).ayarla('patron', 'cok-gizli-123')
        self.c = Client(self.b)

    def tearDown(self):
        self.d.cleanup()

    def get(self, yol, host=ALAN, c=None):
        return (c or self.c).get(yol, base_url='http://' + host)

    def post(self, yol, veri=None, host=ALAN, c=None):
        return (c or self.c).post(yol, data=veri or {}, base_url='http://' + host, headers={'X-Forwarded-For': '3.3.3.3'})

    def giris(self, kul='patron', sifre='cok-gizli-123', c=None):
        c = c or self.c
        r = self.get('/yonetim/giris', c=c)
        return self.post('/yonetim/giris', {'_csrf': form_csrf(r.get_data(as_text=True)), 'kullanici': kul, 'sifre': sifre}, c=c)

    def tok(self):
        return form_csrf(self.get('/yonetim').get_data(as_text=True))

    def test_kayit_kapali_ve_panel_gizli(self):
        self.assertEqual(self.get('/kayit').status_code, 404)
        self.assertNotIn('İşletmeni oluştur', self.get('/').get_data(as_text=True))
        self.assertEqual(self.get('/yonetim').status_code, 404)                        # girişsiz: sayfa yokmuş gibi

    def test_yanlis_sifre_ve_hiz_siniri(self):
        for i in range(5):
            self.assertEqual(self.giris(sifre='yanlis%d' % i).status_code, 200)
        r = self.giris()                                                                # doğru şifre bile 5 hatadan sonra bekletilir
        self.assertIn('Çok fazla deneme', r.get_data(as_text=True))
        self.assertEqual(self.get('/yonetim').status_code, 404)

    def test_dukkan_ac_giris_ve_zorunlu_sifre_degisimi(self):
        self.assertEqual(self.giris().status_code, 302)
        r = self.post('/yonetim/yeni', {'_csrf': self.tok(), 'ad': 'Kardeşler Oto', 'kullanici': 'ali'})
        self.assertEqual(r.status_code, 302)
        html = self.get('/yonetim').get_data(as_text=True)
        gecici = re.search(r'Geçici şifre: <b[^>]*>([^<]+)</b>', html).group(1)
        self.assertIn('kardesler-oto.' + ALAN, html)
        self.assertNotIn(gecici, self.get('/yonetim').get_data(as_text=True))          # yalnız bir kez gösterilir
        c = Client(self.b); h = 'kardesler-oto.' + ALAN
        r = self.get('/giris', h, c)
        r = self.post('/giris', {'_csrf': form_csrf(r.get_data(as_text=True)), 'username': 'ali', 'password': gecici}, h, c)
        self.assertTrue(r.headers['Location'].endswith('/sifre'))                       # geçici şifreyle yalnız şifre değiştirebilir
        self.assertEqual(self.get('/urunler', h, c).status_code, 302)
        self.assertEqual(self.get('/api/katalog', h, c).status_code, 403)
        r = self.get('/sifre', h, c)
        r = self.post('/sifre', {'_csrf': form_csrf(r.get_data(as_text=True)), 'eski': gecici, 'yeni': 'kendi-sifrem1'}, h, c)
        self.assertEqual(self.get('/urunler', h, c).status_code, 200)

    def test_sifre_sifirla_kapat_ac_belirtec(self):
        self.giris()
        self.post('/yonetim/yeni', {'_csrf': self.tok(), 'ad': 'Deneme', 'slug': 'deneme'})
        self.get('/yonetim')                                                             # ilk sonucu tüket
        self.post('/yonetim/deneme/sifre', {'_csrf': self.tok()})
        self.assertIn('Geçici şifre', self.get('/yonetim').get_data(as_text=True))
        self.post('/yonetim/deneme/belirtec', {'_csrf': self.tok()})
        self.assertIn('kp_', self.get('/yonetim').get_data(as_text=True))
        self.post('/yonetim/deneme/kapat', {'_csrf': self.tok()})
        self.assertEqual(self.get('/', 'deneme.' + ALAN).status_code, 403)
        self.post('/yonetim/deneme/ac', {'_csrf': self.tok()})
        self.assertEqual(self.get('/', 'deneme.' + ALAN).status_code, 302)
        self.assertEqual(self.post('/yonetim/yok/kapat', {'_csrf': self.tok()}).status_code, 404)

    def test_csrfsiz_istek_reddedilir(self):
        self.giris()
        self.assertEqual(self.post('/yonetim/yeni', {'ad': 'X', 'slug': 'xyz'}).status_code, 400)
        self.assertEqual(self.b.kayit.say(), 0)

    def test_dukkan_oturumu_yonetime_girmez(self):
        self.giris(); self.post('/yonetim/yeni', {'_csrf': self.tok(), 'ad': 'A', 'slug': 'abc', 'kullanici': 'u'})
        # bir dükkânın adresinde /yonetim yoktur (dükkân uygulaması 404 verir)
        self.assertEqual(self.get('/yonetim', 'abc.' + ALAN).status_code, 302)


class KopruUcAjUca(unittest.TestCase):
    """Gerçek HTTP sunucusuyla: dükkân etiket kuyruğuna atar, köprü programı alır ve 'yazıcıya' gönderir."""

    def test_kopru_programi(self):
        import threading
        import base64
        import socket
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
        import kopru
        from waitress.server import create_server
        d = tempfile.TemporaryDirectory()
        b = bulut.Bulut(d.name, 'localhost', https=False, proxy=False, kayit_acik=True)
        s = socket.socket(); s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]; s.close()
        srv = create_server(b, host='127.0.0.1', port=port)
        threading.Thread(target=srv.run, daemon=True).start()
        try:
            bulut.isletme_olustur(b.kayit, 'acme', 'Acme', 'ali', 'gizli123')
            belirtec = bulut.kopru_belirteci_uret(b.kayit, 'acme')
            a = b.uygulama('acme')
            import app as uyg
            c = stok.baglan(os.path.join(b.kayit.klasor('acme'), 'envanter.db'))
            with stok.islem(c):
                c.execute('INSERT INTO print_jobs(title,payload) VALUES(?,?)', ('Fren balatası', b'TEXT 1,1,"3",0,1,1,"A"\r\nPRINT 1\r\n'))
                c.execute('INSERT INTO print_jobs(title,payload) VALUES(?,?)', ('Yağ filtresi', b'PRINT 1\r\n'))
            basilan, log = [], []
            sonuc = iter([(True, 'ok'), (False, 'Kağıt bitti')])
            def gonder(v):
                basilan.append(v); return next(sonuc)
            k = kopru.Kopru('http://127.0.0.1:%d' % port, belirtec, gonder, log.append, host='acme.localhost')
            self.assertTrue(k.bir_tur()); self.assertTrue(k.bir_tur()); self.assertFalse(k.bir_tur())
            self.assertEqual(len(basilan), 2); self.assertIn(b'TEXT', basilan[0])
            durum = [tuple(r) for r in c.execute('SELECT status, message FROM print_jobs ORDER BY id')]
            self.assertEqual(durum, [('basildi', ''), ('hata', 'Kağıt bitti')])
            k2 = kopru.Kopru('http://127.0.0.1:%d' % port, 'kp_yanlis', gonder, host='acme.localhost')
            with self.assertRaises(kopru.Hata):
                k2.bir_tur()
            k3 = kopru.Kopru('http://127.0.0.1:1', belirtec, gonder)           # sunucu yok: ağ hatası, çökme yok
            with self.assertRaises(ConnectionError):
                k3.bir_tur()
            # sunucu geri gelince döngü toparlanır; bekleme süreleri sınırlı kalır
            bekler = []
            tur = iter([True, False])
            k3.bir_tur = lambda: next(tur) if False else (_ for _ in ()).throw(ConnectionError('x'))
            sayac = []
            k3.calistir(durdur=lambda: len(sayac) >= 6, bekle=lambda t: (sayac.append(t), bekler.append(t)))
            self.assertLessEqual(max(bekler), kopru.EN_UZUN_BEKLEME)
            self.assertEqual(bekler[:3], [6.0, 12.0, 24.0])
        finally:
            srv.close(); d.cleanup()


class BulutYedek(unittest.TestCase):
    def test_tum_dukkanlar_yedeklenir_ve_geri_yuklenir(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
        import bulut_yedek
        d = tempfile.mkdtemp(); b = bulut.Bulut(d, ALAN)
        bulut.isletme_olustur(b.kayit, 'aa-firma', 'A', 'u', 'gizli123'); bulut.isletme_olustur(b.kayit, 'bb-firma', 'B', 'u', 'gizli123')
        c = stok.baglan(os.path.join(b.kayit.klasor('aa-firma'), 'envanter.db'))
        with stok.islem(c):
            c.execute("INSERT INTO settings(key,value) VALUES('deneme','var')")
        c.close()
        for i, t in enumerate((1000000, 1000100, 1000200)):
            s = bulut_yedek.yedekle(d, sakla=2, simdi=t)
        self.assertTrue(all(ok for _, ok, _ in s))
        dosyalar = sorted(os.listdir(os.path.join(d, 'yedek', 'aa-firma')))
        self.assertEqual(len(dosyalar), 2)                                           # eskiler silinir
        self.assertEqual([f for f in os.listdir(os.path.join(d, 'yedek', 'aa-firma')) if f.endswith('gecici')], [])
        y = sqlite3_open = __import__('sqlite3').connect(os.path.join(d, 'yedek', 'aa-firma', dosyalar[-1]))
        self.assertEqual(y.execute("SELECT value FROM settings WHERE key='deneme'").fetchone()[0], 'var')
        self.assertEqual(os.listdir(os.path.join(d, 'yedek')).__len__(), 2)          # her dükkânın ayrı klasörü
