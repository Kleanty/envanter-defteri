import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app'))
import re
import tempfile
import unittest

import app as uyg
import stok


class Temel(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.app = uyg.create_app(self.d.name)
        self.app.config['TESTING'] = True
        self.c = self.app.test_client()

    def tearDown(self):
        self.d.cleanup()

    def csrf(self, c=None):
        c = c or self.c
        with c.session_transaction() as s:
            s.setdefault('_csrf', 'tok')
            return s['_csrf']

    def post(self, yol, veri=None, c=None, **kw):
        c = c or self.c
        veri = dict(veri or {})
        veri['_csrf'] = self.csrf(c)
        return c.post(yol, data=veri, follow_redirects=kw.pop('follow', True), **kw)

    def kur_ve_gir(self):
        self.c.get('/kurulum')
        self.post('/kurulum', {'username': 'ahmet', 'password': 'gizli123'})
        self.post('/giris', {'username': 'ahmet', 'password': 'gizli123'})

    def db(self):
        return stok.baglan(self.app.config['DB_YOL'])

    def urun(self, ad='Fren balatası', ilk='10', **ek):
        veri = {'name': ad, 'ilk': ilk, 'konum': '1', 'buy': '100,00', 'sell': '180,00', 'tax': '20'}
        veri.update(ek)
        r = self.post('/urun/yeni', veri)
        return r


class Akis(Temel):
    def test_kurulumdan_once_giris_yonlendirir(self):
        r = self.c.get('/', follow_redirects=False)
        self.assertIn('/kurulum', r.headers['Location'])

    def test_giris_gerekli(self):
        self.kur_ve_gir()
        self.c.post('/cikis', data={'_csrf': self.csrf()})
        r = self.c.get('/urunler', follow_redirects=False)
        self.assertIn('/giris', r.headers['Location'])

    def test_yanlis_sifre(self):
        self.kur_ve_gir()
        c2 = self.app.test_client()
        r = self.post('/giris', {'username': 'ahmet', 'password': 'yanlis'}, c=c2)
        self.assertIn('yanlış', r.get_data(as_text=True))

    def test_csrf_olmadan_post_reddedilir(self):
        self.kur_ve_gir()
        r = self.c.post('/ayarlar', data={'negatif': '1'})
        self.assertEqual(r.status_code, 400)

    def test_urun_ekle_ilk_stokla_ve_aramalar(self):
        self.kur_ve_gir()
        r = self.urun(barkod='8690000000008', mpn='BR-1234', oem='04465-02220')
        h = r.get_data(as_text=True)
        self.assertIn('Ürün eklendi', h)
        self.assertIn('Fren balatası', h)
        c = self.db()
        self.assertEqual(stok.stok(c, 1, 1), 10000)
        self.assertEqual(c.execute('SELECT avg_cost FROM products').fetchone()[0], 10000)
        # barkod, sistem kodu, QR adresi, OEM → ürün sayfası
        for q in ('8690000000008', 'P0000001', 'http://x/P/P0000001', 'br1234', '04465 02220'):
            r = self.c.get('/ara', query_string={'q': q}, follow_redirects=False)
            self.assertIn('/urun/1', r.headers['Location'], q)
        # Türkçe karakter ve büyük/küçük harf farkı
        self.urun('Şanzıman yağı', ilk='')
        r = self.c.get('/urunler', query_string={'q': 'SANZIMAN'}).get_data(as_text=True)
        self.assertIn('Şanzıman yağı', r)
        r = self.c.get('/urunler', query_string={'q': 'sanzıman yağı'}).get_data(as_text=True)
        self.assertIn('Şanzıman yağı', r)

    def test_ayni_barkod_ikinci_urune_verilmez(self):
        self.kur_ve_gir()
        self.urun(barkod='8690000000008')
        r = self.urun('Başka', barkod='8690000000008')
        self.assertIn('zaten', r.get_data(as_text=True))
        self.assertEqual(self.db().execute('SELECT COUNT(*) FROM products').fetchone()[0], 1)  # geri alındı

    def test_giris_cikis_ve_yetersiz_stok(self):
        self.kur_ve_gir()
        self.urun(ilk='5')
        r = self.post('/stok/cikis', {'urun': '1', 'miktar': '2', 'tur': 'satis', '_anahtar': 'a1'})
        self.assertIn('düşüldü', r.get_data(as_text=True))
        r = self.post('/stok/cikis', {'urun': '1', 'miktar': '4', 'tur': 'satis', '_anahtar': 'a2'})
        self.assertIn('Stok yetersiz', r.get_data(as_text=True))
        self.assertEqual(stok.stok(self.db(), 1, 1), 3000)
        r = self.post('/stok/giris', {'urun': '1', 'miktar': '2,5', 'tur': 'giris', '_anahtar': 'a3', 'maliyet': '120'})
        self.assertEqual(stok.stok(self.db(), 1, 1), 5500)
        self.assertEqual(self.db().execute('SELECT buy_price FROM products').fetchone()[0], 12000)

    def test_kayit_sonrasi_geri_al_dugmesi(self):
        self.kur_ve_gir()
        self.urun(ilk='5')
        r = self.post('/stok/cikis', {'urun': '1', 'miktar': '2', 'tur': 'satis', '_anahtar': 'g1'})
        h = r.get_data(as_text=True)
        self.assertIn('Geri al', h)
        hid = self.db().execute("SELECT id FROM stock_movements WHERE type='satis'").fetchone()[0]
        r = self.post('/hareket/%d/iptal' % hid, {'don': '/stok/cikis'})
        self.assertEqual(stok.stok(self.db(), 1, 1), 5000)
        self.assertNotIn('Geri al', self.c.get('/stok/cikis?son=%d' % hid).get_data(as_text=True))

    def test_cift_gonderim_bir_kez_islenir(self):
        self.kur_ve_gir()
        self.urun(ilk='5')
        for _ in range(3):
            self.post('/stok/cikis', {'urun': '1', 'miktar': '1', 'tur': 'satis', '_anahtar': 'ayni'})
        self.assertEqual(stok.stok(self.db(), 1, 1), 4000)

    def test_gecersiz_miktar(self):
        self.kur_ve_gir()
        self.urun()
        for m in ('', 'abc', '0', '-1'):
            r = self.post('/stok/cikis', {'urun': '1', 'miktar': m, 'tur': 'satis', '_anahtar': 'k' + m})
            self.assertIn('Miktar', r.get_data(as_text=True), m)
        self.assertEqual(stok.stok(self.db(), 1, 1), 10000)

    def test_hareket_iptali(self):
        self.kur_ve_gir()
        self.urun(ilk='5')
        self.post('/stok/cikis', {'urun': '1', 'miktar': '2', 'tur': 'satis', '_anahtar': 'x'})
        hid = self.db().execute("SELECT id FROM stock_movements WHERE type='satis'").fetchone()[0]
        self.post('/hareket/%d/iptal' % hid)
        self.assertEqual(stok.stok(self.db(), 1, 1), 5000)
        r = self.post('/hareket/%d/iptal' % hid)
        self.assertIn('zaten iptal', r.get_data(as_text=True))
        self.assertEqual(stok.stok(self.db(), 1, 1), 5000)

    def test_pasife_alma_stoklu_urunde_reddedilir(self):
        self.kur_ve_gir()
        self.urun(ilk='5')
        r = self.post('/urun/1/durum')
        self.assertIn('Stoğu olan', r.get_data(as_text=True))
        self.post('/stok/cikis', {'urun': '1', 'miktar': '5', 'tur': 'satis', '_anahtar': 'z'})
        self.post('/urun/1/durum')
        self.assertEqual(self.db().execute('SELECT active FROM products').fetchone()[0], 0)
        self.assertNotIn('Fren balatası', self.c.get('/urunler').get_data(as_text=True))
        self.assertIn('Fren balatası', self.c.get('/urunler?durum=pasif').get_data(as_text=True))

    def test_konum_ve_stoklu_konuma_alt_bolum_yasak(self):
        self.kur_ve_gir()
        self.urun(ilk='5')
        r = self.post('/konumlar', {'kod': 'A01', 'ust': '1', 'tur': 'raf'})
        self.assertIn('stok var', r.get_data(as_text=True))
        self.post('/stok/cikis', {'urun': '1', 'miktar': '5', 'tur': 'satis', '_anahtar': 'y'})
        r = self.post('/konumlar', {'kod': 'A01', 'ust': '1', 'tur': 'raf'})
        self.assertIn('Konum eklendi', r.get_data(as_text=True))
        # artık Ana depo bölmeli → stok A01'e girilir, Ana depo'ya değil
        r = self.post('/stok/giris', {'urun': '1', 'miktar': '1', 'tur': 'giris', '_anahtar': 'q', 'konum': '1'})
        self.assertIn('alt bölmeleri', r.get_data(as_text=True))
        # tek uç konum kaldı (A01): konum sorulmaz, stok oraya girer
        self.post('/stok/giris', {'urun': '1', 'miktar': '2', 'tur': 'giris', '_anahtar': 'q2'})
        c = self.db()
        self.assertEqual(stok.stok(c, 1, c.execute("SELECT id FROM locations WHERE code='A01'").fetchone()[0]), 2000)

    def test_personel_yonetici_sayfalarina_giremez(self):
        self.kur_ve_gir()
        self.post('/kullanicilar', {'username': 'ali', 'password': 'sifre123', 'role': 'personel'})
        c2 = self.app.test_client()
        self.post('/giris', {'username': 'ali', 'password': 'sifre123'}, c=c2)
        for yol in ('/kullanicilar', '/ayarlar'):
            self.assertEqual(c2.get(yol).status_code, 403)
        self.assertEqual(self.post('/ayarlar', {'negatif': '1'}, c=c2).status_code, 403)
        self.assertEqual(c2.get('/urunler').status_code, 200)

    def test_eksi_stok_ayari(self):
        self.kur_ve_gir()
        self.urun(ilk='1')
        self.post('/ayarlar', {'negatif': '1'})
        self.post('/stok/cikis', {'urun': '1', 'miktar': '3', 'tur': 'satis', '_anahtar': 'n'})
        self.assertEqual(stok.stok(self.db(), 1, 1), -2000)

    def test_panel_kritik_stok(self):
        self.kur_ve_gir()
        self.urun('Az kalan', ilk='2', min='5')
        self.urun('Bol', ilk='50', min='5')
        h = self.c.get('/').get_data(as_text=True)
        self.assertIn('Az kalan', h)
        self.assertNotIn('Bol</div>', h.split('Son hareketler')[0])

    def test_kapali_kullanici_giremez(self):
        self.kur_ve_gir()
        self.post('/kullanicilar', {'username': 'ali', 'password': 'sifre123', 'role': 'personel'})
        c2 = self.app.test_client()
        self.post('/giris', {'username': 'ali', 'password': 'sifre123'}, c=c2)
        self.post('/kullanici/2/durum')
        self.assertIn('/giris', c2.get('/urunler', follow_redirects=False).headers['Location'])

    def test_acik_yonlendirme_engeli(self):
        self.kur_ve_gir()
        c2 = self.app.test_client()
        r = c2.post('/giris?sonra=//evil.com', data={'username': 'ahmet', 'password': 'gizli123',
                                                       '_csrf': self.csrf(c2)})
        self.assertNotIn('evil', r.headers['Location'])

    def test_fiyat_biçimleri(self):
        self.kur_ve_gir()
        self.urun(buy='1.250,50', sell='2000')
        r = self.db().execute('SELECT buy_price, sell_price FROM products').fetchone()
        self.assertEqual((r[0], r[1]), (125050, 200000))


class Etiket(Temel):
    def test_etiket_sayfasi_png_ve_prn(self):
        self.kur_ve_gir()
        self.urun(ilk='1')
        self.post('/ayarlar', {'taban_adres': 'http://192.168.1.20:8000', 'etiket_en': '50', 'etiket_boy': '30',
                               'etiket_bosluk': '2', 'etiket_dpi': '203', 'yazici_tur': 'yok'})
        self.assertIn('http://192.168.1.20:8000', self.db().execute(
            "SELECT value FROM settings WHERE key='taban_adres'").fetchone()[0])
        self.assertEqual(self.c.get('/etiket/urun/1').status_code, 200)
        r = self.c.get('/etiket/urun/1.png')
        self.assertEqual(r.data[:4], b'\x89PNG')
        r = self.c.get('/etiket/urun/1.prn?adet=3')
        self.assertTrue(r.data.startswith(b'SIZE 50 mm,30 mm'))
        self.assertTrue(r.data.rstrip().endswith(b'PRINT 1,3'))
        self.assertEqual(self.c.get('/etiket/konum/1.png').status_code, 200)
        self.assertEqual(self.c.get('/etiket/urun/99').status_code, 404)

    def test_qr_adresi_urune_acar(self):
        self.kur_ve_gir()
        self.urun(ilk='1')
        r = self.c.get('/P/P0000001', follow_redirects=False)
        self.assertIn('/urun/1', r.headers['Location'])
        r = self.c.get('/K/L0000001', follow_redirects=False)
        self.assertIn('/konumlar', r.headers['Location'])

    def test_adres_dogrulama(self):
        self.kur_ve_gir()
        r = self.post('/ayarlar', {'taban_adres': 'ftp://x/y'})
        self.assertIn('Adres şöyle olmalı', r.get_data(as_text=True))

    def test_yazdirma_aygit_dosyasina_yazar(self):
        self.kur_ve_gir()
        self.urun(ilk='1')
        aygit = self.d.name + '/lp0'
        open(aygit, 'wb').close()
        self.post('/ayarlar', {'yazici_tur': 'aygit', 'yazici_ad': aygit})
        r = self.post('/etiket/urun/1/yazdir', {'adet': '2'})
        self.assertIn('gönderildi', r.get_data(as_text=True))
        veri = open(aygit, 'rb').read()
        self.assertTrue(veri.startswith(b'SIZE 58 mm,40 mm'))
        self.assertIn(b'QRCODE', veri)
        self.assertIn(b'BARCODE', veri)
        self.assertTrue(veri.rstrip().endswith(b'PRINT 1,2'))
        self.post('/ayarlar', {'yazici_tur': 'aygit', 'yazici_ad': '/yok/lp9'})
        r = self.post('/etiket/urun/1/yazdir', {'adet': '1'})
        self.assertIn('Yazıcı bağlı değil', r.get_data(as_text=True))

    def test_yerel_tspl_komutlari(self):
        import etiket
        v = etiket.tspl_yerel('P0000001', 'Şanzıman yağı ığüşöç 75W-80', 'SKU-1',
                              etiket.qr_adresi('http://10.0.0.5:8000', 'P0000001')).decode('ascii')
        self.assertIn('QRCODE 20,20,L,4,A,0,"HTTP://10.0.0.5:8000/P/P0000001"', v)
        self.assertIn('BARCODE ', v)
        self.assertIn('Sanziman yagi', v)
        self.assertIn('igusoc 75W-80', v)
        self.assertTrue(v.rstrip().endswith('PRINT 1,1'))

    def test_resim_kipi_bitmap_gonderir(self):
        self.kur_ve_gir()
        self.urun(ilk='1')
        self.post('/ayarlar', {'etiket_mod': 'resim'})
        self.assertIn(b'BITMAP 0,0,58,320,0,', self.c.get('/etiket/urun/1.prn').data)

    def test_etiketteki_kodlar_okunur(self):
        import numpy as np
        import zxingcpp
        import etiket
        for dpi in (203, 300):
            url = etiket.qr_adresi('http://192.168.1.20:8000', 'P0000123')
            r = etiket.etiket_ciz('P0000123', 'Çok uzun bir ürün adı şanzıman yağı 75W-80 GL4 5 litre', 'SKU-1', url, dpi=dpi)
            oku = {x.format.name: x.text for x in zxingcpp.read_barcodes(np.array(r.convert('L')))}
            self.assertEqual(oku.get('QRCode'), 'HTTP://192.168.1.20:8000/P/P0000123')
            self.assertEqual(oku.get('Code128'), 'P0000123')


if __name__ == '__main__':
    unittest.main()


class Guvenlik(Temel):
    def test_giris_denemeleri_kilitlenir(self):
        self.kur_ve_gir()
        c2 = self.app.test_client()
        for _ in range(5):
            r = self.post('/giris', {'username': 'ahmet', 'password': 'yanlis'}, c=c2)
            self.assertIn('yanlış', r.get_data(as_text=True))
        r = self.post('/giris', {'username': 'ahmet', 'password': 'gizli123'}, c=c2)   # doğru şifre bile kilitliyken geçmez
        self.assertEqual(r.status_code, 429)
        r = self.post('/giris', {'username': 'ahmet', 'password': 'gizli123'}, c=self.app.test_client(),)  # aynı IP: yine kilitli
        self.assertEqual(r.status_code, 429)

    def test_basarili_giris_sayaci_sifirlar(self):
        self.kur_ve_gir()
        c2 = self.app.test_client()
        for _ in range(4):
            self.post('/giris', {'username': 'ahmet', 'password': 'yanlis'}, c=c2)
        r = self.post('/giris', {'username': 'ahmet', 'password': 'gizli123'}, c=c2)
        self.assertEqual(r.status_code, 200)
        self.assertIn('Panel', r.get_data(as_text=True))
        for _ in range(4):
            self.post('/giris', {'username': 'ahmet', 'password': 'yanlis'}, c=self.app.test_client())
        self.assertNotEqual(self.post('/giris', {'username': 'ahmet', 'password': 'yanlis'}, c=self.app.test_client()).status_code, 429)

    def test_https_adresinde_cerez_secure(self):
        import os
        os.environ['ENVANTER_ADRES'] = 'https://ornek.com'
        try:
            a = uyg.create_app(self.d.name + '/x')
            self.assertTrue(a.config['SESSION_COOKIE_SECURE'])
        finally:
            os.environ.pop('ENVANTER_ADRES')


class Telefon(Temel):
    def hazirla(self):
        self.kur_ve_gir()
        self.urun('Fren balatası', '10')
        d = self.db()
        self.pid = d.execute('select id from products').fetchone()[0]
        self.lid = d.execute('select id from locations').fetchone()[0]
        d.close()

    def senk(self, islemler, baslik=True):
        h = {'X-CSRF': self.csrf()} if baslik else {}
        return self.c.post('/api/senkron', json={'islemler': islemler}, headers=h)

    def islem(self, anahtar='anahtar-1', yon='cikis', tur='satis', m=2000):
        return {'anahtar': anahtar, 'urun': self.pid, 'konum': self.lid, 'yon': yon, 'tur': tur, 'miktar_milli': m, 'not': ''}

    def test_oturum_yokken_json_401(self):
        self.kur_ve_gir(); self.c.post('/cikis', data={'_csrf': self.csrf()})
        for y in ('/api/oturum', '/api/katalog'):
            r = self.c.get(y); self.assertEqual(r.status_code, 401); self.assertTrue(r.is_json)

    def test_katalog(self):
        self.hazirla()
        k = self.c.get('/api/katalog').get_json()
        self.assertEqual(len(k['urunler']), 1)
        self.assertEqual(k['stok'][str(self.pid)][str(self.lid)], 10000)
        self.assertTrue(any(self.pid in v for v in k['kodlar'].values()))

    def test_senkron_islem_ve_tekrar(self):
        self.hazirla()
        r = self.senk([self.islem()]).get_json()
        self.assertTrue(r['sonuc'][0]['ok'])
        self.senk([self.islem()])                                   # aynı anahtar tekrar: ikinci kez düşmez
        k = self.c.get('/api/katalog').get_json()
        self.assertEqual(k['stok'][str(self.pid)][str(self.lid)], 8000)

    def test_senkron_yetersiz_stok(self):
        self.hazirla()
        r = self.senk([self.islem('anahtar-b1', m=99000), self.islem('anahtar-b2', m=1000)]).get_json()['sonuc']
        self.assertFalse(r[0]['ok']); self.assertTrue(r[0]['mesaj'])
        self.assertTrue(r[1]['ok'])                                 # biri hata verince diğerleri işlenir

    def test_senkron_csrf_ve_bozuk_veri(self):
        self.hazirla()
        self.assertEqual(self.senk([self.islem()], baslik=False).status_code, 400)
        h = {'X-CSRF': self.csrf()}
        self.assertEqual(self.c.post('/api/senkron', data='x', headers=h).status_code, 400)
        self.assertEqual(self.c.post('/api/senkron', json={'islemler': 'x'}, headers=h).status_code, 400)


class TasimaSayim(Temel):
    def hazirla(self):
        self.kur_ve_gir()
        self.post('/konumlar', {'kod': 'B01', 'tur': 'raf'})
        self.urun('Fren balatası', '10')
        d = self.db()
        self.pid = d.execute('select id from products').fetchone()[0]
        self.k = [r[0] for r in d.execute('select id from locations order by id')]
        d.close()

    def stok_ver(self, lid):
        d = self.db(); r = stok.stok(d, self.pid, lid); d.close(); return r

    def test_transfer(self):
        self.hazirla()
        r = self.post('/transfer', {'urun': self.pid, 'kaynak': self.k[0], 'hedef': self.k[-1], 'miktar': '4', '_anahtar': 'x1'})
        self.assertIn('taşındı', r.get_data(as_text=True))
        self.assertEqual((self.stok_ver(self.k[0]), self.stok_ver(self.k[-1])), (6000, 4000))
        r = self.post('/transfer', {'urun': self.pid, 'kaynak': self.k[0], 'hedef': self.k[0], 'miktar': '1', '_anahtar': 'x2'})
        self.assertIn('aynı olamaz', r.get_data(as_text=True))

    def test_sayim_akisi(self):
        self.hazirla()
        r = self.c.post('/sayim', data={'_csrf': self.csrf(), 'ad': 'Deneme'}, follow_redirects=False)
        sid = int(r.headers['Location'].rstrip('/').split('/')[-1])
        self.post('/sayim/%d?urun=%d' % (sid, self.pid), {'urun': self.pid, 'sayilan': '7', 'konum': self.k[0]})
        self.assertEqual(self.stok_ver(self.k[0]), 10000)               # sayarken stok değişmez
        r = self.post('/sayim/%d' % sid, {'islem': 'onayla'})
        self.assertIn('onaylandı', r.get_data(as_text=True))
        self.assertEqual(self.stok_ver(self.k[0]), 7000)
        r = self.post('/sayim/%d' % sid, {'islem': 'onayla'})           # ikinci onay etkisiz
        self.assertEqual(self.stok_ver(self.k[0]), 7000)

    def test_sayim_kotu_miktar_ve_iptal(self):
        self.hazirla()
        r = self.c.post('/sayim', data={'_csrf': self.csrf()}, follow_redirects=False)
        sid = int(r.headers['Location'].rstrip('/').split('/')[-1])
        r = self.post('/sayim/%d?urun=%d' % (sid, self.pid), {'urun': self.pid, 'sayilan': 'abc', 'konum': self.k[0]})
        self.assertIn('anlaşılamadı', r.get_data(as_text=True))
        self.post('/sayim/%d?urun=%d' % (sid, self.pid), {'urun': self.pid, 'sayilan': '0', 'konum': self.k[0]})
        self.post('/sayim/%d' % sid, {'islem': 'iptal'})
        self.assertEqual(self.stok_ver(self.k[0]), 10000)

    def test_personel_sayimi_onaylayamaz(self):
        self.hazirla()
        r = self.c.post('/sayim', data={'_csrf': self.csrf()}, follow_redirects=False)
        sid = int(r.headers['Location'].rstrip('/').split('/')[-1])
        self.post('/kullanicilar', {'username': 'ali', 'password': 'gizli456', 'role': 'personel'})
        c2 = self.app.test_client()
        c2.get('/giris'); self.post('/giris', {'username': 'ali', 'password': 'gizli456'}, c=c2)
        r = self.post('/sayim/%d' % sid, {'islem': 'onayla'}, c=c2)
        self.assertEqual(r.status_code, 403)


class SatisFiyati(Telefon):
    def fiyatlar(self):
        d = self.db()
        r = [tuple(x) for x in d.execute("select type, unit_price, unit_cost from stock_movements where type in ('satis','iade') order by id")]
        d.close(); return r

    def test_ui_fiyat_yazilir_ve_varsayilan(self):
        self.hazirla()
        self.post('/stok/cikis', {'urun': self.pid, 'miktar': '1', 'tur': 'satis', 'konum': self.lid, 'fiyat': '150,50', '_anahtar': 'f1'})
        self.post('/stok/cikis', {'urun': self.pid, 'miktar': '1', 'tur': 'satis', 'konum': self.lid, 'fiyat': '', '_anahtar': 'f2'})
        f = self.fiyatlar()
        self.assertEqual(f[0][1], 15050)
        self.assertEqual(f[1][1], 18000)                       # boş bırakılırsa ürünün satış fiyatı
        self.post('/stok/cikis', {'urun': self.pid, 'miktar': '1', 'tur': 'fire', 'konum': self.lid, '_anahtar': 'f3'})
        d = self.db(); self.assertIsNone(d.execute("select unit_price from stock_movements where type='fire'").fetchone()[0]); d.close()

    def test_telefon_satisi_urun_fiyatiyla(self):
        self.hazirla()
        self.senk([self.islem('anahtar-fiyat', m=1000)])
        self.assertEqual(self.fiyatlar()[0][1], 18000)

    def test_eski_veritabani_gecisi(self):
        import sqlite3, tempfile
        d = tempfile.mkdtemp(); yol = os.path.join(d, 'e.db')
        c = stok.baglan(yol); stok.kur(c)
        c.execute('DROP TRIGGER trg_mov_no_update'); c.execute('ALTER TABLE stock_movements DROP COLUMN unit_price')
        self.assertNotIn('unit_price', [r[1] for r in c.execute('PRAGMA table_info(stock_movements)')])
        stok.gecis(c); stok.gecis(c)
        self.assertIn('unit_price', [r[1] for r in c.execute('PRAGMA table_info(stock_movements)')])


class Rapor(Telefon):
    def test_ciro_kar_iade_iptal(self):
        self.hazirla()                                   # 10 adet, alış 100,00, satış 180,00, KDV %20
        self.post('/stok/cikis', {'urun': self.pid, 'miktar': '2', 'tur': 'satis', 'konum': self.lid, 'fiyat': '150', '_anahtar': 'r1'})
        self.post('/stok/cikis', {'urun': self.pid, 'miktar': '1', 'tur': 'satis', 'konum': self.lid, 'fiyat': '999', '_anahtar': 'r2'})
        d = self.db(); hid = d.execute("select max(id) from stock_movements").fetchone()[0]; d.close()
        self.post('/hareket/%d/iptal' % hid, {})          # ikinci satış iptal: ciroya girmemeli
        r = self.c.get('/rapor').get_data(as_text=True)
        self.assertIn('300,00 ₺', r)                      # KDV dahil ciro
        self.assertIn('250,00 ₺', r)                      # KDV hariç
        self.assertIn('200,00 ₺', r)                      # maliyet
        self.assertIn('50,00 ₺', r)                       # kâr
        self.assertNotIn('999', r)
        self.post('/stok/giris', {'urun': self.pid, 'miktar': '1', 'tur': 'iade', 'konum': self.lid, 'fiyat': '150', '_anahtar': 'r3'})
        r = self.c.get('/rapor').get_data(as_text=True)
        self.assertIn('150,00 ₺', r)                      # iade düşülünce ciro 150

    def test_personel_raporu_goremez(self):
        self.hazirla()
        self.post('/kullanicilar', {'username': 'ali', 'password': 'gizli456', 'role': 'personel'})
        c2 = self.app.test_client(); c2.get('/giris'); self.post('/giris', {'username': 'ali', 'password': 'gizli456'}, c=c2)
        self.assertEqual(c2.get('/rapor').status_code, 403)

    def test_tarih_sinirlari_bozuk_girdi(self):
        self.hazirla()
        self.assertEqual(self.c.get('/rapor?bas=xx&bit=2026-99-99').status_code, 200)
        self.assertEqual(self.c.get('/rapor?bas=2026-12-31&bit=2026-01-01').status_code, 200)


class CsvAktar(Temel):
    def yukle(self, metin, kodlama='utf-8'):
        import io
        return self.c.post('/ice-aktar', data={'_csrf': self.csrf(), 'dosya': (io.BytesIO(metin.encode(kodlama)), 'u.csv')},
                           content_type='multipart/form-data')

    def uygula(self, metin):
        return self.post('/ice-aktar', {'adim': 'uygula', 'metin': metin})

    def test_onizle_ve_uygula_turkce_excel(self):
        self.kur_ve_gir()
        csv = ('Ürün Adı;Kod;Marka;Barkod;Alış;Satış;KDV;Miktar;Konum\r\n'
               'Ön fren balatası;BAL-1;Bosch;8690000000012;1.250,50;2.000,00;20;5;\r\n'
               'Yağ filtresi;FLT-2;Mann;;45,5;90;;;\r\n;X;Y;;;;;;\r\n')
        r = self.yukle(csv, 'cp1254').get_data(as_text=True)         # Excel Türkçe kodlaması
        self.assertIn('2</b> eklenebilir', r); self.assertIn('1 atlanacak', r)
        r = self.uygula(csv).get_data(as_text=True)
        self.assertIn('2 ürün eklendi', r)
        d = self.db()
        u = d.execute("select * from products where sku='BAL-1'").fetchone()
        self.assertEqual((u['buy_price'], u['sell_price'], u['tax_bp']), (125050, 200000, 2000))
        self.assertEqual(d.execute('select sum(qty_milli) from stock').fetchone()[0], 5000)
        self.assertEqual(d.execute("select count(*) from product_codes where kind='ean13'").fetchone()[0], 1)
        self.assertEqual(d.execute("select avg_cost from products where sku='BAL-1'").fetchone()[0], 125050)
        d.close()

    def test_ayni_kod_ve_hatali_satir_digerlerini_bozmaz(self):
        self.kur_ve_gir()
        self.urun('Var olan', '0', sku='AYNI-1') if False else None
        csv = 'Ad;Kod;Alış;Miktar\nBirinci;K1;10;abc\nİkinci;K1;10;\nÜçüncü;K3;10;\n'
        r = self.uygula(csv).get_data(as_text=True)
        self.assertIn('2 ürün eklendi', r)                          # K1 ilk satır miktar hatasından düştü, ikinci eklendi
        self.assertIn('miktar anlaşılamadı', r)
        d = self.db(); self.assertEqual(d.execute('select count(*) from products').fetchone()[0], 2); d.close()

    def test_baslik_yok_ve_yetki(self):
        self.kur_ve_gir()
        self.assertIn('Ad» sütunu', self.yukle('Kod;Marka\nA;B\n').get_data(as_text=True))
        self.post('/kullanicilar', {'username': 'ali', 'password': 'gizli456', 'role': 'personel'})
        c2 = self.app.test_client(); c2.get('/giris'); self.post('/giris', {'username': 'ali', 'password': 'gizli456'}, c=c2)
        self.assertEqual(c2.get('/ice-aktar').status_code, 403)


class Kopru(Telefon):
    def kur(self):
        self.hazirla()
        self.post('/ayarlar', {'yazici_tur': 'kopru', 'taban_adres': 'http://x.test'})
        html = self.post('/ayarlar/kopru-belirteci', {}).get_data(as_text=True)         # yönlendirmeyi izler: belirteç bu sayfada görünür
        self.belirtec = re.search(r'(kp_[A-Za-z0-9_\-]+)', html).group(1)
        self.assertNotIn(self.belirtec, self.c.get('/ayarlar').get_data(as_text=True))  # bir daha gösterilmez

    def api(self, yol, veri=None, belirtec=None):
        h = {'Authorization': 'Bearer ' + (belirtec or self.belirtec)}
        c = self.app.test_client()                                        # oturumsuz: yalnız belirteç
        return c.post(yol, json=veri or {}, headers=h)

    def bas(self):
        return self.post('/etiket/urun/%d/yazdir' % self.pid, {'adet': '2'})

    def test_kuyruk_al_bitti(self):
        self.kur()
        self.assertIn('bağlı görünmüyor', self.bas().get_data(as_text=True))        # köprü henüz hiç bağlanmadı
        r = self.api('/api/kopru/al').get_json()['is_']
        self.assertTrue(r['veri'] and r['baslik'])
        import base64
        self.assertIn(b'TEXT', base64.b64decode(r['veri']))                          # gerçek TSPL
        self.assertIsNone(self.api('/api/kopru/al').get_json()['is_'])               # alınan iş ikinci kez verilmez
        self.assertTrue(self.api('/api/kopru/bitti', {'id': r['id'], 'ok': True}).get_json()['ok'])
        self.assertIn('birkaç saniye', self.bas().get_data(as_text=True))            # köprü artık "bağlı"
        r2 = self.api('/api/kopru/al').get_json()['is_']
        self.api('/api/kopru/bitti', {'id': r2['id'], 'ok': False, 'mesaj': 'Kağıt bitti'})
        self.assertIn('Kağıt bitti', self.c.get('/ayarlar').get_data(as_text=True))

    def test_yanit_gelmeyen_is_yeniden_verilir(self):
        self.kur(); self.bas()
        r = self.api('/api/kopru/al').get_json()['is_']
        d = self.db(); d.execute("UPDATE print_jobs SET claimed_at='2000-01-01T00:00:00' WHERE id=?", (r['id'],)); d.commit(); d.close()
        self.assertEqual(self.api('/api/kopru/al').get_json()['is_']['id'], r['id'])  # köprü çöktü: iş kaybolmaz

    def test_yetkisiz(self):
        self.kur()
        self.assertEqual(self.app.test_client().post('/api/kopru/al').status_code, 401)
        self.assertEqual(self.api('/api/kopru/al', belirtec='kp_yanlis').status_code, 401)
        self.assertEqual(self.api('/api/kopru/bitti', {'id': 'x'}).status_code, 400)
        self.post('/ayarlar/kopru-belirteci', {})                                     # yeni belirteç eskisini geçersiz kılar
        self.assertEqual(self.api('/api/kopru/al').status_code, 401)

    def test_kuyruk_siniri(self):
        self.kur()
        for _ in range(100):
            self.bas()
        self.assertIn('çok fazla bekleyen', self.bas().get_data(as_text=True))
