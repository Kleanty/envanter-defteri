import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app'))
import stok
import tedarik
from test_satis import FisTemel


class Siparis(FisTemel):
    def setUp(self):
        super().setUp()
        self.tid = self.c1.execute("INSERT INTO suppliers(name,phone) VALUES('Güven Oto','0212')").lastrowid
        self.f, self.y = self.p['Fren balatası'], self.p['Yağ filtresi']
        self.c1.execute('UPDATE products SET supplier_id=?, min_milli=? WHERE id IN (?,?)', (self.tid, 5000, self.f, self.y))
        self.konum = self.c1.execute('SELECT id FROM locations WHERE active=1 LIMIT 1').fetchone()['id']

    def kabul(self, sid, miktarlar, fiyat=None):
        s = tedarik.satirlar(self.c1, sid)
        return tedarik.mal_kabul(self.c1, sid, [(l['id'], m, self.konum, fiyat or l['price']) for l, m in zip(s, miktarlar)], 1)

    def test_oneri_yalniz_asgari_altini_ve_yoldakini_dusurerek(self):
        o = tedarik.oneri(self.c1)
        self.assertEqual(len(o), 1)
        tid, ad, satir = o[0]
        self.assertEqual((tid, ad), (self.tid, 'Güven Oto'))
        self.assertEqual([s['name'] for s in satir], ['Yağ filtresi'])        # 4 ≤ 5; balata 10 > 5
        self.assertEqual(satir[0]['onerilen'], 6000)                           # 2×5 − 4
        sid = tedarik.siparis_olustur(self.c1, self.tid, [(self.y, 6000, 5000)], 1)
        self.assertEqual(tedarik.oneri(self.c1), [])                           # yoldaki 6 düşünce ihtiyaç kalmadı

    def test_tedarikcisiz_urun_ayri_grupta(self):
        self.c1.execute('UPDATE products SET supplier_id=NULL WHERE id=?', (self.y,))
        o = tedarik.oneri(self.c1)
        self.assertEqual((o[0][0], o[0][1]), (None, 'Tedarikçisiz'))

    def test_siparis_stogu_degistirmez_kabul_artirir_ortalama_maliyet(self):
        sid = tedarik.siparis_olustur(self.c1, self.tid, [(self.y, 6000, 7000)], 1, 'acil')
        self.assertEqual(self.stok_say('Yağ filtresi'), 4000)
        self.kabul(sid, [4000])
        self.assertEqual(self.stok_say('Yağ filtresi'), 8000)
        p = self.c1.execute('SELECT avg_cost, buy_price FROM products WHERE id=?', (self.y,)).fetchone()
        self.assertEqual(p['buy_price'], 7000)
        self.assertEqual(p['avg_cost'], 6000)                                  # (4×50 + 4×70)/8 = 60 ₺
        self.assertEqual(self.c1.execute('SELECT status FROM purchase_orders').fetchone()[0], 'kismen')
        self.kabul(sid, [2000])
        self.assertEqual(self.c1.execute('SELECT status FROM purchase_orders').fetchone()[0], 'tamam')
        with self.assertRaises(stok.StokHatasi):
            self.kabul(sid, [1000])

    def test_bos_kabul_ve_gecersiz_miktar(self):
        sid = tedarik.siparis_olustur(self.c1, self.tid, [(self.y, 1000, 5000)], 1)
        with self.assertRaises(stok.StokHatasi):
            self.kabul(sid, [0])
        with self.assertRaises(stok.StokHatasi):
            tedarik.siparis_olustur(self.c1, self.tid, [], 1)
        with self.assertRaises(stok.StokHatasi):
            tedarik.siparis_olustur(self.c1, 999, [(self.y, 1000, 5000)], 1)

    def test_kabul_hatasi_hicbir_seyi_yazmaz(self):
        sid = tedarik.siparis_olustur(self.c1, self.tid, [(self.y, 1000, 5000), (self.f, 1000, 9000)], 1)
        s = tedarik.satirlar(self.c1, sid)
        with self.assertRaises(stok.StokHatasi):
            tedarik.mal_kabul(self.c1, sid, [(s[0]['id'], 1000, self.konum, 5000), (s[1]['id'], 1000, 9999, 9000)], 1)   # 2. konum yok
        self.assertEqual(self.stok_say('Yağ filtresi'), 4000)
        self.assertEqual(self.c1.execute('SELECT COUNT(*) FROM goods_receipts').fetchone()[0], 0)

    def test_iptal_gelen_varsa_kalani_kapatir(self):
        sid = tedarik.siparis_olustur(self.c1, self.tid, [(self.y, 6000, 5000)], 1)
        self.kabul(sid, [2000])
        tedarik.siparis_iptal(self.c1, sid)
        self.assertEqual(self.c1.execute('SELECT status FROM purchase_orders').fetchone()[0], 'tamam')
        s2 = tedarik.siparis_olustur(self.c1, self.tid, [(self.y, 1000, 5000)], 1)
        tedarik.siparis_iptal(self.c1, s2)
        self.assertEqual(self.c1.execute('SELECT status FROM purchase_orders WHERE id=?', (s2,)).fetchone()[0], 'iptal')

    def test_whatsapp_metni(self):
        stok.kod_ekle(self.c1, self.y, 'oem', 'OEM-123')
        sid = tedarik.siparis_olustur(self.c1, self.tid, [(self.y, 6000, 5000)], 1, 'Yarın teslim')
        m = tedarik.siparis_metni(self.c1, sid)
        for parca in ('Güven Oto', 'Yağ filtresi', 'OEM-123', '× 6', 'Yarın teslim'):
            self.assertIn(parca, m)

    def test_sayfalar_uctan_uca(self):
        self.post('/tedarikciler', {'ad': 'Yeni Toptancı', 'tel': '0555'})
        self.assertIn('Yeni Toptancı', self.c.get('/tedarikciler').get_data(as_text=True))
        r = self.c.get('/siparisler/oneri')
        self.assertIn('Yağ filtresi', r.get_data(as_text=True))
        r = self.post('/siparisler/oneri', {'tedarikci': str(self.tid), 'sec': str(self.y), 'm%d' % self.y: '6', 'f%d' % self.y: '55,00'})
        self.assertIn('Sipariş oluşturuldu', r.get_data(as_text=True))
        sid = self.c1.execute('SELECT id FROM purchase_orders').fetchone()['id']
        l = tedarik.satirlar(self.c1, sid)[0]
        r = self.post('/siparis/%d/kabul' % sid, {'m%d' % l['id']: '6', 'f%d' % l['id']: '55,00', 'k%d' % l['id']: str(self.konum)})
        self.assertIn('Mal kabul edildi', r.get_data(as_text=True))
        self.assertEqual(self.stok_say('Yağ filtresi'), 10000)
        r = self.post('/urun/%d/tedarikci' % self.f, {'tedarikci': ''})
        self.assertIn('Tedarikçi kaydedildi', r.get_data(as_text=True))

    def test_tedarikciye_iade_stogu_dusurur(self):
        r = self.post('/stok/cikis', {'tur': 'alis_iadesi', 'urun': str(self.y), 'konum': str(self.konum), 'miktar': '1', '_anahtar': 'iade1'})
        self.assertEqual(self.stok_say('Yağ filtresi'), 3000)


if __name__ == '__main__':
    unittest.main()
