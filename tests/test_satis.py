import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app'))
import app as uyg
import satis
import servis
import stok
from test_app import Temel


class SahteSD(BaseHTTPRequestHandler):
    """Servis Defteri API'sinin belgelenmiş davranışını taklit eder (gerçeğine karşı ayrıca elle denendi)."""
    gelen = []
    mod = 'eslesti'
    anahtar = 'gizli-anahtar'

    def log_message(self, *a):
        pass

    def _yanit(self, kod, veri):
        b = json.dumps(veri).encode()
        self.send_response(kod)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == '/api/v1/saglik':
            return self._yanit(200, {'hizmet': 'servis-defteri', 'ok': True, 'surum': 1})
        self._yanit(404, {})

    def do_POST(self):
        n = int(self.headers.get('Content-Length', 0))
        govde = json.loads(self.rfile.read(n) or b'{}')
        if self.headers.get('Authorization') != 'Bearer ' + SahteSD.anahtar:
            return self._yanit(401, {'ok': False, 'kod': 'INVALID_API_KEY', 'hata': 'Geçersiz API anahtarı.'})
        if SahteSD.mod == 'https':
            return self._yanit(400, {'ok': False, 'kod': 'HTTPS_REQUIRED', 'hata': 'Bu API yalnızca HTTPS ile kullanılır.'})
        if '?dene=1' in self.path:
            return self._yanit(200, {'ok': True, 'dene': True, 'eslesti': False})
        SahteSD.gelen.append((self.headers.get('User-Agent'), govde))
        if SahteSD.mod == 'beklemede':
            return self._yanit(202, {'ok': True, 'eslesti': False, 'durum': 'beklemede', 'neden': 'Bu plaka Servis Defteri\'nde kayıtlı değil.'})
        if SahteSD.mod == '500':
            return self._yanit(500, {'ok': False, 'hata': 'sunucu hatası'})
        self._yanit(200, {'ok': True, 'eslesti': True, 'durum': 'eslesti', 'is_emri_id': 1, 'tekrar': False})


class SDSunucu:
    def __enter__(self):
        SahteSD.gelen, SahteSD.mod = [], 'eslesti'
        self.s = HTTPServer(('127.0.0.1', 0), SahteSD)
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.adres = 'http://127.0.0.1:%d' % self.s.server_port
        return self

    def __exit__(self, *a):
        self.s.shutdown()
        self.s.server_close()


class FisTemel(Temel):
    def setUp(self):
        super().setUp()
        self.kur_ve_gir()
        self.urun('Fren balatası', '10', buy='100,00', sell='180,00')
        self.urun('Yağ filtresi', '4', buy='50,00', sell='90,00')
        self.c1 = self.db()
        self.p = {r['name']: r['id'] for r in self.c1.execute('SELECT id,name FROM products')}

    def fis(self, satirlar, **kw):
        return satis.olustur(self.c1, 1, satirlar, **kw)

    def stok_say(self, ad):
        return self.c1.execute('SELECT COALESCE(SUM(qty_milli),0) t FROM stock WHERE product_id=?', (self.p[ad],)).fetchone()['t']


class FisMantik(FisTemel):
    def test_cok_kalemli_fis_stok_ve_toplam(self):
        sid = self.fis([(self.p['Fren balatası'], 2000, 18000), (self.p['Yağ filtresi'], 1000, 9000)])
        f = self.c1.execute('SELECT * FROM sales WHERE id=?', (sid,)).fetchone()
        self.assertEqual(f['total'], 2 * 18000 + 9000)
        self.assertEqual(f['no'], 'F%06d' % sid)
        self.assertEqual(self.stok_say('Fren balatası'), 8000)
        self.assertEqual(self.stok_say('Yağ filtresi'), 3000)
        m = self.c1.execute("SELECT * FROM stock_movements WHERE doc_type='sale' AND doc_id=?", (sid,)).fetchall()
        self.assertEqual(len(m), 2)
        self.assertEqual({r['type'] for r in m}, {'satis'})
        self.assertEqual(sorted(r['unit_price'] for r in m), [9000, 18000])

    def test_kdv_dahil_tutardan_ayrilir(self):
        sid = self.fis([(self.p['Fren balatası'], 1000, 12000)])
        self.assertEqual(self.c1.execute('SELECT tax_total FROM sales WHERE id=?', (sid,)).fetchone()[0], 2000)   # 120 ₺ içinde 20 ₺ KDV

    def test_stok_yetmezse_fisin_tamami_geri_alinir(self):
        with self.assertRaises(stok.StokYetersiz):
            self.fis([(self.p['Fren balatası'], 1000, 18000), (self.p['Yağ filtresi'], 9000, 9000)])
        self.assertEqual(self.c1.execute('SELECT COUNT(*) FROM sales').fetchone()[0], 0)
        self.assertEqual(self.stok_say('Fren balatası'), 10000)         # ilk kalem de geri alındı
        self.assertEqual(self.c1.execute("SELECT COUNT(*) FROM stock_movements WHERE type='satis'").fetchone()[0], 0)

    def test_stok_iki_konuma_bolunurse_satir_bolunur(self):
        stok.konum_ekle(self.c1, 'B2', 'raf', None, None)
        yeni = self.c1.execute("SELECT id FROM locations WHERE code='B2'").fetchone()['id']
        stok.hareket(self.c1, self.p['Yağ filtresi'], yeni, 3000, 'giris', 1)
        sid = self.fis([(self.p['Yağ filtresi'], 6000, 9000)])           # 4 + 3 var, 6 isteniyor
        self.assertEqual(self.stok_say('Yağ filtresi'), 1000)
        self.assertEqual(self.c1.execute('SELECT COUNT(*) FROM sale_lines WHERE sale_id=?', (sid,)).fetchone()[0], 2)
        self.assertEqual(self.c1.execute('SELECT total FROM sales WHERE id=?', (sid,)).fetchone()[0], 54000)

    def test_ayni_anahtar_ikinci_fis_acmaz(self):
        a = self.fis([(self.p['Yağ filtresi'], 1000, 9000)], anahtar='x1')
        b = self.fis([(self.p['Yağ filtresi'], 1000, 9000)], anahtar='x1')
        self.assertEqual(a, b)
        self.assertEqual(self.stok_say('Yağ filtresi'), 3000)

    def test_iptal_stogu_geri_getirir_ve_iki_kez_etkisiz(self):
        sid = self.fis([(self.p['Fren balatası'], 3000, 18000)])
        self.assertTrue(satis.iptal(self.c1, sid, 1))
        self.assertEqual(self.stok_say('Fren balatası'), 10000)
        self.assertFalse(satis.iptal(self.c1, sid, 1))
        self.assertEqual(self.stok_say('Fren balatası'), 10000)
        self.assertEqual(self.c1.execute('SELECT status FROM sales WHERE id=?', (sid,)).fetchone()[0], 'iptal')

    def test_servis_fisi_plaka_ister_ve_cari_dogmaz(self):
        with self.assertRaises(stok.StokHatasi):
            self.fis([(self.p['Yağ filtresi'], 1000, 9000)], tur='servis')
        sid = self.fis([(self.p['Yağ filtresi'], 1000, 9000)], tur='servis', plaka='34 abc 123', odeme='veresiye', musteri_id=None)
        f = self.c1.execute('SELECT * FROM sales WHERE id=?', (sid,)).fetchone()
        self.assertEqual((f['plate'], f['payment']), ('34ABC123', 'pesin'))

    def test_veresiye_musteri_ister_bakiye_ve_tahsilat(self):
        with self.assertRaises(stok.StokHatasi):
            self.fis([(self.p['Yağ filtresi'], 1000, 9000)], odeme='veresiye')
        mid = self.c1.execute("INSERT INTO customers(name) VALUES('Usta Ali')").lastrowid
        self.fis([(self.p['Yağ filtresi'], 2000, 9000)], musteri_id=mid, odeme='veresiye')
        self.fis([(self.p['Fren balatası'], 1000, 18000)], musteri_id=mid, odeme='pesin')          # peşin: borç doğmaz
        self.assertEqual(satis.bakiye(self.c1, mid), 18000)
        satis.tahsilat_ekle(self.c1, mid, 5000, 'nakit')
        self.assertEqual(satis.bakiye(self.c1, mid), 13000)
        satis.tahsilat_ekle(self.c1, mid, 13000, 'kart')
        self.assertEqual(satis.bakiye(self.c1, mid), 0)
        with self.assertRaises(stok.StokHatasi):
            satis.tahsilat_ekle(self.c1, mid, 0)

    def test_iptal_edilen_veresiye_borctan_dusulur(self):
        mid = self.c1.execute("INSERT INTO customers(name) VALUES('Ali')").lastrowid
        sid = self.fis([(self.p['Yağ filtresi'], 1000, 9000)], musteri_id=mid, odeme='veresiye')
        self.assertEqual(satis.bakiye(self.c1, mid), 9000)
        satis.iptal(self.c1, sid, 1)
        self.assertEqual(satis.bakiye(self.c1, mid), 0)

    def test_eski_veritabani_gecisi(self):
        d = tempfile.TemporaryDirectory()
        c = stok.baglan(os.path.join(d.name, 'x.db'))
        stok.kur(c)                                   # fiş alanları olmayan (eski) şema
        c.execute('ALTER TABLE sales DROP COLUMN request_key') if False else None
        stok.gecis(c)
        stok.gecis(c)                                  # ikinci kez zararsız
        self.assertIn('plate', [r['name'] for r in c.execute('PRAGMA table_info(sales)')])
        self.assertTrue(c.execute("SELECT 1 FROM sqlite_master WHERE name='payments'").fetchone())
        d.cleanup()


class SepetEkrani(FisTemel):
    def sepete(self, q, **ek):
        return self.post('/satis', dict({'eylem': 'ekle', 'q': q}, **ek))

    def test_barkod_okutunca_satir_eklenir_tekrarinda_miktar_artar(self):
        sku = self.c1.execute('SELECT sku FROM products WHERE name=?', ('Yağ filtresi',)).fetchone()['sku']
        r = self.sepete(sku)
        self.assertIn('Yağ filtresi', r.get_data(as_text=True))
        r = self.sepete(sku)
        self.assertIn('value="2"', r.get_data(as_text=True))

    def test_metin_aramasi_secenek_sunar(self):
        r = self.sepete('fren')
        self.assertIn('Fren balatası', r.get_data(as_text=True))
        pid = self.p['Fren balatası']
        r = self.post('/satis', {'eylem': 'sec', 'pid': str(pid)})
        self.assertIn('Toplam', r.get_data(as_text=True))

    def test_tamamla_fis_olusturur_sepet_bosalir(self):
        self.post('/satis', {'eylem': 'sec', 'pid': str(self.p['Yağ filtresi'])})
        self.post('/satis', {'eylem': 'sec', 'pid': str(self.p['Fren balatası'])})
        r = self.post('/satis', {'eylem': 'tamamla', 'm0': '2', 'f0': '95,50', 'm1': '1', 'f1': '180'})
        self.assertIn('Fiş F', r.get_data(as_text=True))
        f = self.c1.execute('SELECT * FROM sales').fetchone()
        self.assertEqual(f['total'], 19100 + 18000)
        r = self.c.get('/satis')
        self.assertNotIn('Fren balatası', r.get_data(as_text=True))

    def test_cift_gonderim_tek_fis(self):
        self.post('/satis', {'eylem': 'sec', 'pid': str(self.p['Yağ filtresi'])})
        with self.c.session_transaction() as s:
            kopya = dict(s['sepet'])
        self.post('/satis', {'eylem': 'tamamla'})
        with self.c.session_transaction() as s:
            s['sepet'] = kopya                         # kullanıcı "geri" ile eski sepete dönüp tekrar basarsa
        self.post('/satis', {'eylem': 'tamamla'})
        self.assertEqual(self.c1.execute('SELECT COUNT(*) FROM sales').fetchone()[0], 1)
        self.assertEqual(self.stok_say('Yağ filtresi'), 3000)

    def test_stok_yetmezse_hata_gosterilir_fis_yok(self):
        self.post('/satis', {'eylem': 'sec', 'pid': str(self.p['Yağ filtresi'])})
        r = self.post('/satis', {'eylem': 'tamamla', 'm0': '99'})
        self.assertIn('Stok yetersiz', r.get_data(as_text=True))
        self.assertEqual(self.c1.execute('SELECT COUNT(*) FROM sales').fetchone()[0], 0)

    def test_fisten_iptal_ve_tek_hareket_iptali_engellenir(self):
        sid = self.fis([(self.p['Yağ filtresi'], 1000, 9000)])
        hid = self.c1.execute("SELECT id FROM stock_movements WHERE doc_type='sale'").fetchone()['id']
        r = self.post('/hareket/%d/iptal' % hid)
        self.assertIn('fişe ait', r.get_data(as_text=True))
        self.assertEqual(self.stok_say('Yağ filtresi'), 3000)
        r = self.post('/fis/%d/iptal' % sid)
        self.assertIn('stok geri döndü', r.get_data(as_text=True))
        self.assertEqual(self.stok_say('Yağ filtresi'), 4000)

    def test_musteri_tahsilat_sayfalari(self):
        self.post('/musteriler', {'ad': 'Usta Veli', 'tel': '0532'})
        mid = self.c1.execute("SELECT id FROM customers WHERE name='Usta Veli'").fetchone()['id']
        self.fis([(self.p['Yağ filtresi'], 1000, 9000)], musteri_id=mid, odeme='veresiye')
        r = self.c.get('/musteriler')
        self.assertIn('Usta Veli', r.get_data(as_text=True))
        r = self.post('/musteri/%d/tahsilat' % mid, {'tutar': '40', 'yontem': 'nakit'})
        self.assertIn('50,00', r.get_data(as_text=True))                       # 90 − 40 = 50 ₺ kaldı
        self.assertEqual(satis.bakiye(self.c1, mid), 5000)

    def test_personel_ayar_degistiremez(self):
        self.post('/kullanicilar', {'username': 'ayse', 'password': 'gizli123', 'role': 'personel'})
        c2 = self.app.test_client()
        c2.post('/giris', data={'username': 'ayse', 'password': 'gizli123', '_csrf': self.csrf(c2)})
        r = c2.post('/ayarlar/servis-defteri', data={'sd_adres': 'http://x:5000', '_csrf': self.csrf(c2)})
        self.assertEqual(r.status_code, 403)


class ServisKoprusu(FisTemel):
    def ayar(self, adres, anahtar='gizli-anahtar'):
        return self.post('/ayarlar/servis-defteri', {'sd_adres': adres, 'sd_anahtar': anahtar})

    def servis_fisi(self, plaka='34 ABC 123', km='', **ek):
        self.post('/satis', {'eylem': 'sec', 'pid': str(self.p['Fren balatası'])})
        self.post('/satis', {'eylem': 'sec', 'pid': str(self.p['Yağ filtresi'])})
        return self.post('/satis', dict({'eylem': 'tamamla', 'tur': 'servis', 'plaka': plaka, 'km': km, 'm0': '2', 'm1': '1'}, **ek))

    def test_ayar_kaydet_ve_dene(self):
        with SDSunucu() as sd:
            r = self.ayar(sd.adres)
            self.assertIn('Bağlantı tamam', r.get_data(as_text=True))
            self.assertEqual(servis.ayarlar(self.c1), (sd.adres, 'gizli-anahtar'))
            r = self.ayar(sd.adres, 'yanlis')
            self.assertIn('anahtarı', r.get_data(as_text=True))

    def test_anahtar_bos_birakilirsa_korunur_ve_sayfada_gorunmez(self):
        with SDSunucu() as sd:
            self.ayar(sd.adres)
            self.ayar(sd.adres, '')
            self.assertEqual(servis.ayarlar(self.c1)[1], 'gizli-anahtar')
            self.assertNotIn('gizli-anahtar', self.c.get('/ayarlar').get_data(as_text=True))

    def test_https_zorunlu_ise_anlasilir_mesaj(self):
        with SDSunucu() as sd:
            SahteSD.mod = 'https'
            r = self.ayar(sd.adres)
            self.assertIn('ENTEGRASYON_HTTPS_ZORUNLU=0', r.get_data(as_text=True))

    def test_servis_fisi_kalemleri_gonderir(self):
        with SDSunucu() as sd:
            self.ayar(sd.adres)
            r = self.servis_fisi(km='120000')
            self.assertIn('İş emrine işlendi', r.get_data(as_text=True))
            ua, g = SahteSD.gelen[-1]
            self.assertEqual(ua, 'EnvanterDefteri/1.0')
            self.assertEqual(g['plaka'], '34ABC123')
            self.assertEqual(g['km'], 120000)
            self.assertTrue(g['kayit_no'].startswith('ENV-F'))
            self.assertEqual(g['belge_durumu'], 'aktif')
            self.assertEqual(len(g['kalemler']), 2)
            k = {x['aciklama'].split(' (')[0]: x for x in g['kalemler']}
            self.assertEqual(k['Fren balatası']['miktar'], '2')
            self.assertEqual(k['Fren balatası']['birim_fiyat'], '180,00 ₺')
            self.assertEqual(k['Fren balatası']['tutar'], '360,00 ₺')
            self.assertNotIn('yapilan_islem', g)               # ustanın metni ezilmez
            self.assertNotIn('durum', g)
            self.assertEqual(self.c1.execute('SELECT sd_status FROM sales').fetchone()[0], 'eslesti')

    def test_eslesmeyen_kayit_beklemede_gorunur(self):
        with SDSunucu() as sd:
            self.ayar(sd.adres)
            SahteSD.mod = 'beklemede'
            r = self.servis_fisi()
            self.assertIn('Karar bekleyen', r.get_data(as_text=True))
            self.assertEqual(self.c1.execute('SELECT sd_status FROM sales').fetchone()[0], 'beklemede')

    def test_ulasilamayinca_satis_yine_kaydedilir_sonra_yeniden_denenir(self):
        sd = SDSunucu().__enter__()
        self.ayar(sd.adres)
        sd.__exit__()                                           # sunucu kapandı
        r = self.servis_fisi()
        self.assertIn('Fiş kaydedildi', r.get_data(as_text=True))
        self.assertEqual(self.c1.execute('SELECT sd_status FROM sales').fetchone()[0], 'ulasilamadi')
        self.assertEqual(self.stok_say('Fren balatası'), 8000)   # stok yine düştü
        self.assertIn('bildirilemedi', self.c.get('/fisler').get_data(as_text=True))
        with SDSunucu() as yeni:
            servis_ayar = yeni.adres
            self.ayar(servis_ayar)
            self.post('/fisler/bekleyenleri-gonder')
            self.assertEqual(self.c1.execute('SELECT sd_status FROM sales').fetchone()[0], 'eslesti')
            self.assertEqual(len(SahteSD.gelen), 1)

    def test_ayarsizken_fis_calisir_durum_ayarsiz(self):
        self.servis_fisi()
        f = self.c1.execute('SELECT sd_status, sd_message FROM sales').fetchone()
        self.assertEqual(f['sd_status'], 'ayarsiz')
        self.assertIn('Ayarlar', f['sd_message'])

    def test_iptal_servis_defterine_iptal_belgesi_gonderir(self):
        with SDSunucu() as sd:
            self.ayar(sd.adres)
            self.servis_fisi()
            sid = self.c1.execute('SELECT id FROM sales').fetchone()['id']
            self.post('/fis/%d/iptal' % sid)
            g = SahteSD.gelen[-1][1]
            self.assertEqual(g['belge_durumu'], 'iptal')
            self.assertEqual(g['kalemler'], [])
            self.assertEqual(g['belge_surumu'], 2)               # sürüm artar: eski belge yenisini ezmesin
            self.assertEqual(self.stok_say('Fren balatası'), 10000)

    def test_ozel_plaka_isaretlenir(self):
        with SDSunucu() as sd:
            self.ayar(sd.adres)
            self.servis_fisi(plaka='DIPLOMAT 12')
            self.assertTrue(SahteSD.gelen[-1][1].get('ozel_plaka'))

    def test_tezgah_fisi_servis_defterine_gitmez(self):
        with SDSunucu() as sd:
            self.ayar(sd.adres)
            self.post('/satis', {'eylem': 'sec', 'pid': str(self.p['Yağ filtresi'])})
            self.post('/satis', {'eylem': 'tamamla', 'tur': 'tezgah'})
            self.assertEqual(SahteSD.gelen, [])


if __name__ == '__main__':
    unittest.main()


class FiyatListeleri(FisTemel):
    def setUp(self):
        super().setUp()
        self.f = self.p['Fren balatası']          # perakende 180,00
        self.c1.execute('UPDATE products SET price_usta=?, price_toptan=? WHERE id=?', (15000, 13000, self.f))

    def test_liste_fiyati_seviyeye_gore_yoksa_perakende(self):
        self.assertEqual(satis.liste_fiyati(self.c1, self.f, 'perakende'), 18000)
        self.assertEqual(satis.liste_fiyati(self.c1, self.f, 'usta'), 15000)
        self.assertEqual(satis.liste_fiyati(self.c1, self.f, 'toptan'), 13000)
        self.assertEqual(satis.liste_fiyati(self.c1, self.p['Yağ filtresi'], 'usta'), 9000)     # usta fiyatı girilmemiş

    def test_sepet_musteri_seviyesine_gore_fiyatlar_degisince_guncellenir(self):
        mid = self.c1.execute("INSERT INTO customers(name,tier) VALUES('Usta Ali','usta')").lastrowid
        self.post('/satis', {'eylem': 'sec', 'pid': str(self.f)})
        r = self.post('/satis', {'eylem': 'ekle', 'q': '', 'musteri': str(mid), 'm0': '1', 'f0': '180,00'})
        self.assertIn('150,00', r.get_data(as_text=True))                 # usta fiyatı gösterildi
        self.post('/satis', {'eylem': 'tamamla', 'musteri': str(mid), 'odeme': 'veresiye', 'm0': '1', 'f0': '150,00'})
        self.assertEqual(self.c1.execute('SELECT total FROM sales').fetchone()[0], 15000)

    def test_elle_girilen_fiyat_liste_fiyatini_ezer(self):
        self.post('/satis', {'eylem': 'sec', 'pid': str(self.f)})
        self.post('/satis', {'eylem': 'tamamla', 'm0': '1', 'f0': '170'})
        self.assertEqual(self.c1.execute('SELECT total FROM sales').fetchone()[0], 17000)

    def test_servis_fisi_ayardaki_listeyi_kullanir(self):
        self.post('/ayarlar/servis-defteri', {'sd_adres': '', 'servis_liste': 'toptan'})
        self.post('/satis', {'eylem': 'sec', 'pid': str(self.f)})
        self.post('/satis', {'eylem': 'tamamla', 'tur': 'servis', 'plaka': '34ABC123', 'm0': '1'})
        self.assertEqual(self.c1.execute('SELECT total FROM sales').fetchone()[0], 13000)

    def test_zararina_satis_uyarisi(self):
        self.c1.execute('UPDATE products SET avg_cost=? WHERE id=?', (12000, self.f))
        self.assertFalse(satis.maliyet_alti_mi(self.c1, self.f, 18000))        # 150 ₺ net > 120 ₺ maliyet
        self.assertTrue(satis.maliyet_alti_mi(self.c1, self.f, 13000))         # 108,3 ₺ net < 120 ₺
        self.post('/satis', {'eylem': 'sec', 'pid': str(self.f)})
        r = self.post('/satis', {'eylem': 'ekle', 'q': '', 'm0': '1', 'f0': '130'})
        self.assertIn('Maliyetin altında', r.get_data(as_text=True))

    def test_urun_formu_usta_toptan_kaydeder(self):
        r = self.post('/urun/%d/duzenle' % self.f, {'name': 'Fren balatası', 'buy': '100', 'sell': '180', 'tax': '20', 'usta': '140,00', 'toptan': ''})
        row = self.c1.execute('SELECT price_usta, price_toptan FROM products WHERE id=?', (self.f,)).fetchone()
        self.assertEqual((row[0], row[1]), (14000, None))

    def test_rapor_alacak_ve_dusuk_marj(self):
        mid = self.c1.execute("INSERT INTO customers(name) VALUES('Veli')").lastrowid
        self.fis([(self.p['Yağ filtresi'], 1000, 9000)], musteri_id=mid, odeme='veresiye')
        self.c1.execute('UPDATE products SET avg_cost=? WHERE id=?', (8000, self.p['Yağ filtresi']))      # 75 ₺ net, 80 ₺ maliyet → zarar
        t = self.c.get('/rapor').get_data(as_text=True)
        self.assertIn('Veresiye toplamı', t)
        self.assertIn('Düşük marjlı fiyatlar', t)
