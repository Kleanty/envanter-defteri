import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app'))
import katalog
import stok
from test_satis import FisTemel


class Muadil(FisTemel):
    def setUp(self):
        super().setUp()
        self.urun('Balata B', '0', sell='170,00')
        self.urun('Balata C', '3', sell='160,00')
        self.p = {r['name']: r['id'] for r in self.c1.execute('SELECT id,name FROM products')}

    def test_iki_urun_muadil_olur_karsilikli(self):
        katalog.muadil_ekle(self.c1, self.p['Fren balatası'], self.p['Balata B'])
        a = [r['name'] for r in katalog.muadilleri(self.c1, self.p['Fren balatası'])]
        b = [r['name'] for r in katalog.muadilleri(self.c1, self.p['Balata B'])]
        self.assertEqual((a, b), (['Balata B'], ['Fren balatası']))

    def test_gecisli_gruplar_birlesir(self):
        katalog.muadil_ekle(self.c1, self.p['Fren balatası'], self.p['Balata B'])
        katalog.muadil_ekle(self.c1, self.p['Balata B'], self.p['Balata C'])
        a = {r['name'] for r in katalog.muadilleri(self.c1, self.p['Fren balatası'])}
        self.assertEqual(a, {'Balata B', 'Balata C'})
        katalog.muadil_ekle(self.c1, self.p['Yağ filtresi'], self.p['Balata C'])         # iki ayrı grubu birleştirir
        self.assertEqual(len(katalog.muadilleri(self.c1, self.p['Fren balatası'])), 3)

    def test_stoklu_olan_once_gelir_ve_pasif_gelmez(self):
        katalog.muadil_ekle(self.c1, self.p['Fren balatası'], self.p['Balata B'])
        katalog.muadil_ekle(self.c1, self.p['Fren balatası'], self.p['Balata C'])
        self.assertEqual([r['name'] for r in katalog.muadilleri(self.c1, self.p['Fren balatası'])], ['Balata C', 'Balata B'])
        self.c1.execute('UPDATE products SET active=0 WHERE id=?', (self.p['Balata C'],))
        self.assertEqual([r['name'] for r in katalog.muadilleri(self.c1, self.p['Fren balatası'])], ['Balata B'])

    def test_cikarinca_tek_kalan_grup_dagilir_kendisi_muadil_olamaz(self):
        katalog.muadil_ekle(self.c1, self.p['Fren balatası'], self.p['Balata B'])
        katalog.muadil_cikar(self.c1, self.p['Balata B'])
        self.assertEqual(katalog.muadilleri(self.c1, self.p['Fren balatası']), [])
        with self.assertRaises(stok.StokHatasi):
            katalog.muadil_ekle(self.c1, self.p['Fren balatası'], self.p['Fren balatası'])

    def test_sayfadan_muadil_ekle(self):
        r = self.c.get('/urun/%d/muadil?q=Balata B' % self.p['Fren balatası'])
        self.assertIn('Muadil yap', r.get_data(as_text=True))
        r = self.post('/urun/%d/muadil' % self.p['Fren balatası'], {'hedef': str(self.p['Balata B'])})
        t = r.get_data(as_text=True)
        self.assertIn('Muadil olarak bağlandı', t)
        self.assertIn('Balata B', t)


class AracUyumu(FisTemel):
    def test_uyum_ekle_ve_aracaGore_bul(self):
        f, y = self.p['Fren balatası'], self.p['Yağ filtresi']
        katalog.uyum_ekle(self.c1, f, 'Renault', 'Clio', 2005, 2012, '1.5 dCi')
        katalog.uyum_ekle(self.c1, y, 'Renault', 'Clio', None, None)
        katalog.uyum_ekle(self.c1, y, 'Fiat', 'Linea', 2007, 2015)
        ad = lambda l: sorted(r['name'] for r in l)
        self.assertEqual(ad(katalog.araca_gore(self.c1, 'renault', 'clio')), ['Fren balatası', 'Yağ filtresi'])
        self.assertEqual(ad(katalog.araca_gore(self.c1, 'Renault', 'Clio', 2010)), ['Fren balatası', 'Yağ filtresi'])
        self.assertEqual(ad(katalog.araca_gore(self.c1, 'Renault', 'Clio', 2018)), ['Yağ filtresi'])    # balata 2012'de bitiyor
        self.assertEqual(ad(katalog.araca_gore(self.c1, 'Fiat')), ['Yağ filtresi'])
        self.assertEqual(ad(katalog.araca_gore(self.c1, 'Renault', 'Clio', None, 'balata')), ['Fren balatası'])

    def test_ayni_arac_tekrar_eklenince_cogalmaz_silinince_yetim_kalmaz(self):
        f, y = self.p['Fren balatası'], self.p['Yağ filtresi']
        a = katalog.uyum_ekle(self.c1, f, 'Renault', 'Clio', 2005, 2012)
        b = katalog.uyum_ekle(self.c1, y, 'RENAULT', 'clio', 2005, 2012)
        self.assertEqual(a, b)
        katalog.uyum_sil(self.c1, f, a)
        self.assertTrue(self.c1.execute('SELECT 1 FROM vehicles WHERE id=?', (a,)).fetchone())      # yağ filtresi hâlâ kullanıyor
        katalog.uyum_sil(self.c1, y, a)
        self.assertIsNone(self.c1.execute('SELECT 1 FROM vehicles WHERE id=?', (a,)).fetchone())

    def test_gecersiz_girdiler(self):
        f = self.p['Fren balatası']
        for kw in (dict(marka='', model='x'), dict(marka='x', model=''), dict(marka='x', model='y', yil_bas=1900),
                   dict(marka='x', model='y', yil_bas=2012, yil_son=2005)):
            with self.assertRaises(stok.StokHatasi):
                katalog.uyum_ekle(self.c1, f, kw.get('marka'), kw.get('model'), kw.get('yil_bas'), kw.get('yil_son'))

    def test_sayfalar(self):
        f = self.p['Fren balatası']
        r = self.post('/urun/%d/uyum' % f, {'marka': 'Renault', 'model': 'Clio', 'yil_bas': '2005', 'yil_son': '2012'})
        self.assertIn('Renault Clio', r.get_data(as_text=True))
        r = self.c.get('/uyum?marka=renault&model=clio&yil=2008')
        self.assertIn('Fren balatası', r.get_data(as_text=True))
        r = self.c.get('/uyum?marka=renault&yil=abc')
        self.assertIn('Yıl sayı olmalı', r.get_data(as_text=True))
        self.assertEqual(self.c.get('/uyum').status_code, 200)


if __name__ == '__main__':
    unittest.main()


class SepetteMuadil(FisTemel):
    def test_stoksuz_kalem_icin_muadil_onerilir_ve_degistirilir(self):
        self.urun('Balata B', '5', sell='170,00')
        p = {r['name']: r['id'] for r in self.c1.execute('SELECT id,name FROM products')}
        katalog.muadil_ekle(self.c1, p['Fren balatası'], p['Balata B'])
        self.post('/satis', {'eylem': 'sec', 'pid': str(p['Fren balatası'])})
        r = self.post('/satis', {'eylem': 'ekle', 'q': '', 'm0': '99'})            # 10 var, 99 isteniyor
        t = r.get_data(as_text=True)
        self.assertIn('stok yetmiyor', t)
        self.assertIn('Muadil: <b>Balata B</b>', t)
        r = self.post('/satis', {'eylem': 'degistir', 'i': '0', 'pid': str(p['Balata B']), 'm0': '2'})
        t = r.get_data(as_text=True)
        self.assertIn('Balata B', t)
        self.assertNotIn('stok yetmiyor', t)
        with self.c.session_transaction() as s:
            self.assertEqual([x[0] for x in s['sepet']['sat']], [p['Balata B']])
