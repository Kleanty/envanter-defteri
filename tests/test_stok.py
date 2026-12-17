import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app'))
import os
import random
import sqlite3
import tempfile
import threading
import unittest

import stok
from stok import StokHatasi, StokYetersiz

BIN = 1000


def yeni_db():
    c = stok.baglan(':memory:')
    stok.kur(c)
    c.execute("INSERT INTO users(username,password_hash,role) VALUES('ali','x','yonetici')")
    return c


def depo(c):
    d = stok.konum_ekle(c, 'DEPO-A', 'depo')
    r = stok.konum_ekle(c, 'A01', 'raf', d)
    return d, stok.konum_ekle(c, 'A01-01', 'bolme', r), stok.konum_ekle(c, 'A01-02', 'bolme', r)


def toplam_hareket(c, urun, konum):
    return c.execute('SELECT COALESCE(SUM(delta_milli),0) t FROM stock_movements WHERE product_id=? AND location_id=?',
                     (urun, konum)).fetchone()['t']


def tutarli(t, c):
    """stock tablosu hareket toplamına eşit, zincir kopuk değil, eksi yok (negatif ayarı kapalıyken)."""
    for r in c.execute('SELECT product_id p, location_id l, qty_milli q FROM stock'):
        t.assertEqual(r['q'], toplam_hareket(c, r['p'], r['l']))
        t.assertGreaterEqual(r['q'], 0)
        onceki = 0
        for m in c.execute('SELECT before_milli b, after_milli a, delta_milli d FROM stock_movements '
                           'WHERE product_id=? AND location_id=? ORDER BY id', (r['p'], r['l'])):
            t.assertEqual(m['b'], onceki)
            t.assertEqual(m['a'], m['b'] + m['d'])
            onceki = m['a']


class Kodlar(unittest.TestCase):
    def setUp(self):
        self.c = yeni_db()

    def test_sema_kurulur(self):
        n = self.c.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
        self.assertGreaterEqual(n, 25)

    def test_sistem_kodu_ve_sku(self):
        a = stok.urun_ekle(self.c, 'Yağ filtresi')
        self.assertEqual(self.c.execute('SELECT sku FROM products WHERE id=?', (a,)).fetchone()[0], 'P%07d' % a)
        self.c.execute("UPDATE products SET name='Başka ad', sku='FLT-1' WHERE id=?", (a,))
        self.assertEqual(stok.kod_coz(self.c, 'P%07d' % a), {'tur': 'urun', 'ids': [a]})   # ad/SKU değişse de kod aynı

    def test_sistem_kodu_tekrar_verilmez(self):
        a = stok.urun_ekle(self.c, 'A')
        with self.assertRaises(sqlite3.IntegrityError):               # kodu olan ürün doğrudan silinemez
            self.c.execute('DELETE FROM products WHERE id=?', (a,))
        self.c.execute('DELETE FROM product_codes WHERE product_id=?', (a,))
        self.c.execute('DELETE FROM products WHERE id=?', (a,))      # hareketi yok, silinebilir
        b = stok.urun_ekle(self.c, 'B')
        self.assertGreater(b, a)

    def test_ayni_barkod_iki_urune_verilemez(self):
        a, b = stok.urun_ekle(self.c, 'Ürün A'), stok.urun_ekle(self.c, 'Ürün B')
        stok.kod_ekle(self.c, a, 'ean13', '4006381333931')
        with self.assertRaises(StokHatasi) as e:
            stok.kod_ekle(self.c, b, 'ean13', '4006381333931')
        self.assertIn('Ürün A', str(e.exception))

    def test_birden_fazla_barkod_ve_ortak_oem(self):
        a, b = stok.urun_ekle(self.c, 'A'), stok.urun_ekle(self.c, 'B')
        stok.kod_ekle(self.c, a, 'ean13', '4006381333931')
        stok.kod_ekle(self.c, a, 'barkod', 'XYZ123')
        stok.kod_ekle(self.c, a, 'oem', '04E115561T')
        stok.kod_ekle(self.c, b, 'oem', '04E-115 561T')              # aynı OEM, başka ürün: serbest
        self.assertEqual(sorted(stok.kod_coz(self.c, '04e115561t')['ids']), sorted([a, b]))

    def test_ean13_kontrol_hanesi(self):
        self.assertTrue(stok.ean13_gecerli('4006381333931'))
        self.assertFalse(stok.ean13_gecerli('4006381333932'))
        self.assertFalse(stok.ean13_gecerli('123'))

    def test_kod_cozme_yollari(self):
        a = stok.urun_ekle(self.c, 'A', sku='FLT-1')
        k = stok.konum_ekle(self.c, 'RAF1', 'depo')
        stok.kod_ekle(self.c, a, 'ean13', '4006381333931')
        kod = 'P%07d' % a
        self.assertEqual(stok.kod_coz(self.c, kod)['ids'], [a])
        self.assertEqual(stok.kod_coz(self.c, 'HTTP://192.168.1.20:8000/P/' + kod)['ids'], [a])  # QR adresi
        self.assertEqual(stok.kod_coz(self.c, '4006381333931')['ids'], [a])
        self.assertEqual(stok.kod_coz(self.c, 'flt1')['ids'], [a])
        self.assertEqual(stok.kod_coz(self.c, 'L%07d' % k), {'tur': 'konum', 'ids': [k]})
        self.assertEqual(stok.kod_coz(self.c, 'YOKTUR99')['tur'], 'yok')


class Hareketler(unittest.TestCase):
    def setUp(self):
        self.c = yeni_db()
        self.d, self.k1, self.k2 = depo(self.c)
        self.u = stok.urun_ekle(self.c, 'ExFiltre OF-1234')

    def test_belgedeki_ornek_defter(self):
        for delta, tur in ((6, 'giris'), (-2, 'satis'), (4, 'giris'), (-6, 'satis')):
            stok.hareket(self.c, self.u, self.k1, delta * BIN, tur, 1)
        satir = [(r['before_milli'] // BIN, r['delta_milli'] // BIN, r['after_milli'] // BIN)
                 for r in self.c.execute('SELECT * FROM stock_movements ORDER BY id')]
        self.assertEqual(satir, [(0, 6, 6), (6, -2, 4), (4, 4, 8), (8, -6, 2)])
        self.assertEqual(stok.stok(self.c, self.u, self.k1), 2 * BIN)
        tutarli(self, self.c)

    def test_negatif_stok_kapaliyken_reddeder_ve_yarim_kayit_birakmaz(self):
        stok.hareket(self.c, self.u, self.k1, 2 * BIN, 'giris')
        with self.assertRaises(StokYetersiz) as e:
            stok.hareket(self.c, self.u, self.k1, -3 * BIN, 'satis')
        self.assertIn("A01-01'de 2 adet", str(e.exception))
        self.assertEqual(self.c.execute('SELECT count(*) FROM stock_movements').fetchone()[0], 1)
        self.assertEqual(stok.stok(self.c, self.u, self.k1), 2 * BIN)

    def test_negatif_stok_ayari_acikken_izin_verir(self):
        self.c.execute("UPDATE settings SET value='1' WHERE key='negatif_stok'")
        stok.hareket(self.c, self.u, self.k1, -1 * BIN, 'satis')
        self.assertEqual(stok.stok(self.c, self.u, self.k1), -1 * BIN)

    def test_yanlis_isaret_ve_sifir_reddedilir(self):
        with self.assertRaises(StokHatasi):
            stok.hareket(self.c, self.u, self.k1, 1 * BIN, 'satis')
        with self.assertRaises(StokHatasi):
            stok.hareket(self.c, self.u, self.k1, 0, 'giris')

    def test_stok_alt_bolmeli_konuma_girmez(self):
        with self.assertRaises(StokHatasi):
            stok.hareket(self.c, self.u, self.d, 1 * BIN, 'giris')

    def test_cift_gonderim_etkisiz(self):
        a = stok.hareket(self.c, self.u, self.k1, 5 * BIN, 'giris', anahtar='form-1')
        b = stok.hareket(self.c, self.u, self.k1, 5 * BIN, 'giris', anahtar='form-1')
        self.assertEqual(a, b)
        self.assertEqual(stok.stok(self.c, self.u, self.k1), 5 * BIN)

    def test_hareket_degistirilemez_silinemez(self):
        h = stok.hareket(self.c, self.u, self.k1, BIN, 'giris')
        with self.assertRaises(sqlite3.DatabaseError):
            self.c.execute('UPDATE stock_movements SET delta_milli=5000 WHERE id=?', (h,))
        with self.assertRaises(sqlite3.DatabaseError):
            self.c.execute('DELETE FROM stock_movements WHERE id=?', (h,))

    def test_iptal_ters_hareket_yazar(self):
        stok.hareket(self.c, self.u, self.k1, 6 * BIN, 'giris')
        s = stok.hareket(self.c, self.u, self.k1, -2 * BIN, 'satis')
        t = stok.iptal(self.c, s, 1)
        self.assertEqual(stok.stok(self.c, self.u, self.k1), 6 * BIN)
        self.assertEqual(self.c.execute('SELECT count(*) FROM stock_movements').fetchone()[0], 3)   # eski kayıt duruyor
        self.assertEqual(self.c.execute('SELECT reverses_id FROM stock_movements WHERE id=?', (t,)).fetchone()[0], s)
        with self.assertRaises(StokHatasi):
            stok.iptal(self.c, s)          # ikinci iptal
        with self.assertRaises(StokHatasi):
            stok.iptal(self.c, t)          # iptalin iptali
        tutarli(self, self.c)

    def test_girisi_iptal_stok_eksiye_duserse_reddedilir(self):
        g = stok.hareket(self.c, self.u, self.k1, 6 * BIN, 'giris')
        stok.hareket(self.c, self.u, self.k1, -5 * BIN, 'satis')
        with self.assertRaises(StokYetersiz):
            stok.iptal(self.c, g)

    def test_transfer(self):
        stok.hareket(self.c, self.u, self.k1, 5 * BIN, 'giris')
        grup = stok.transfer(self.c, self.u, self.k1, self.k2, 2 * BIN, 1)
        self.assertEqual((stok.stok(self.c, self.u, self.k1), stok.stok(self.c, self.u, self.k2)), (3 * BIN, 2 * BIN))
        self.assertEqual(self.c.execute('SELECT count(*) FROM stock_movements WHERE transfer_group=?', (grup,)).fetchone()[0], 2)
        with self.assertRaises(StokYetersiz):
            stok.transfer(self.c, self.u, self.k1, self.k2, 9 * BIN)
        self.assertEqual((stok.stok(self.c, self.u, self.k1), stok.stok(self.c, self.u, self.k2)), (3 * BIN, 2 * BIN))
        self.assertEqual(self.c.execute('SELECT count(*) FROM stock_movements').fetchone()[0], 3)  # giriş + 2 transfer ayağı
        tutarli(self, self.c)

    def test_ortalama_maliyet(self):
        stok.hareket(self.c, self.u, self.k1, 6 * BIN, 'giris', maliyet=18000)
        stok.hareket(self.c, self.u, self.k1, 4 * BIN, 'giris', maliyet=20000)
        self.assertEqual(self.c.execute('SELECT avg_cost FROM products WHERE id=?', (self.u,)).fetchone()[0], 18800)

    def test_kesirli_birim(self):
        m = stok.urun_ekle(self.c, 'Hortum', birim_id=4)    # metre
        stok.hareket(self.c, m, self.k1, 2500, 'giris')     # 2,5 m
        with self.assertRaises(StokYetersiz) as e:
            stok.hareket(self.c, m, self.k1, -3000, 'satis')
        self.assertIn('2,5', str(e.exception))


class Sayim(unittest.TestCase):
    def setUp(self):
        self.c = yeni_db()
        _, self.k1, _ = depo(self.c)
        self.u = stok.urun_ekle(self.c, 'P')
        stok.hareket(self.c, self.u, self.k1, 5 * BIN, 'giris')

    def test_onaydan_once_stok_degismez_sonra_fark_hareketi(self):
        o = stok.sayim_ac(self.c, 'Kasım', 1)
        stok.sayim_say(self.c, o, self.u, self.k1, 3 * BIN, 1)
        self.assertEqual(stok.stok(self.c, self.u, self.k1), 5 * BIN)
        stok.hareket(self.c, self.u, self.k1, -1 * BIN, 'satis')      # sayımdan sonra bir satış
        farklar = stok.sayim_onayla(self.c, o, 1)
        self.assertEqual(farklar, [(self.u, self.k1, -2 * BIN)])      # fark = sayılan − sayım anındaki stok
        self.assertEqual(stok.stok(self.c, self.u, self.k1), 2 * BIN)  # 3 sayıldı, 1 satıldı
        with self.assertRaises(StokHatasi):
            stok.sayim_onayla(self.c, o, 1)
        with self.assertRaises(StokHatasi):
            stok.sayim_say(self.c, o, self.u, self.k1, 1 * BIN)

    def test_fark_yoksa_hareket_yok(self):
        o = stok.sayim_ac(self.c, 'x')
        stok.sayim_say(self.c, o, self.u, self.k1, 5 * BIN)
        before = self.c.execute('SELECT count(*) FROM stock_movements').fetchone()[0]
        self.assertEqual(stok.sayim_onayla(self.c, o), [])
        self.assertEqual(self.c.execute('SELECT count(*) FROM stock_movements').fetchone()[0], before)


class Rastgele(unittest.TestCase):
    def test_rastgele_islem_dizileri_tutarli_kalir(self):
        rnd = random.Random(42)
        c = yeni_db()
        _, k1, k2 = depo(c)
        urunler = [stok.urun_ekle(c, 'U%d' % i) for i in range(3)]
        hata = 0
        for _ in range(600):
            u, k = rnd.choice(urunler), rnd.choice((k1, k2))
            islem = rnd.choice(('giris', 'satis', 'transfer', 'iptal', 'iade'))
            try:
                if islem == 'giris':
                    stok.hareket(c, u, k, rnd.randint(1, 9) * BIN, 'giris')
                elif islem == 'satis':
                    stok.hareket(c, u, k, -rnd.randint(1, 9) * BIN, 'satis')
                elif islem == 'iade':
                    stok.hareket(c, u, k, rnd.randint(1, 3) * BIN, 'iade')
                elif islem == 'transfer':
                    stok.transfer(c, u, k, k2 if k == k1 else k1, rnd.randint(1, 5) * BIN)
                else:
                    son = c.execute('SELECT id FROM stock_movements ORDER BY RANDOM() LIMIT 1').fetchone()
                    if son:
                        stok.iptal(c, son['id'])
            except StokHatasi:
                hata += 1
        self.assertGreater(hata, 0)
        self.assertGreater(c.execute('SELECT count(*) FROM stock_movements').fetchone()[0], 100)
        tutarli(self, c)


class Eszamanli(unittest.TestCase):
    def test_sekiz_kullanici_ayni_urunde_satis(self):
        d = tempfile.mkdtemp()
        yol = os.path.join(d, 'e.db')
        c = stok.baglan(yol)
        stok.kur(c)
        _, k1, _ = depo(c)
        u = stok.urun_ekle(c, 'Tek ürün')
        stok.hareket(c, u, k1, 100 * BIN, 'giris')
        basarili, reddedilen, diger = [], [], []

        def calis():
            cc = stok.baglan(yol)
            for _ in range(20):                    # 8 x 20 = 160 deneme, stok 100
                try:
                    stok.hareket(cc, u, k1, -1 * BIN, 'satis')
                    basarili.append(1)
                except StokYetersiz:
                    reddedilen.append(1)
                except Exception as e:             # kilit hatası vb. olmamalı
                    diger.append(repr(e))
            cc.close()

        isler = [threading.Thread(target=calis) for _ in range(8)]
        [t.start() for t in isler]
        [t.join() for t in isler]
        self.assertEqual(diger, [])
        self.assertEqual((len(basarili), len(reddedilen)), (100, 60))
        self.assertEqual(stok.stok(c, u, k1), 0)
        tutarli(self, c)


if __name__ == '__main__':
    unittest.main()
