import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(KOK, 'scripts')


class Betik(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.env = dict(os.environ, ENVANTER_DATA=self.d.name, PYTHONUTF8='1')
        for k in ('ETIKET_AYGIT', 'ETIKET_USB_ID', 'ETIKET_YAZICI_ADI'):
            self.env.pop(k, None)

    def tearDown(self):
        self.d.cleanup()

    def calistir(self, *a, girdi=None, env=None):
        return subprocess.run([sys.executable] + list(a), capture_output=True, text=True, input=girdi,
                              env=env or self.env, cwd=KOK, timeout=60)

    def sifre(self, ad='ahmet', s='gizli123'):
        return self.calistir(os.path.join(S, 'sifre_ayarla.py'), ad, env=dict(self.env, ENVANTER_YENI_SIFRE=s))

    def test_sifre_ayarla_olusturur_ve_degistirir(self):
        r = self.sifre()
        self.assertIn('Yönetici oluşturuldu', r.stdout, r.stderr)
        r = self.sifre(s='baskasifre')
        self.assertIn('Şifre değişti', r.stdout)
        self.assertNotEqual(self.sifre(s='abc').returncode, 0)          # kısa şifre reddedilir

    def test_yedek_al_dogrula_ve_geri_yukle(self):
        self.sifre()
        r = self.calistir(os.path.join(S, 'yedek.py'))
        self.assertEqual(r.returncode, 0, r.stderr)
        kl = os.path.join(self.d.name, 'yedekler')
        dosyalar = [f for f in os.listdir(kl) if f.startswith('envanter_')]
        self.assertEqual(len(dosyalar), 1)
        sys.path.insert(0, S)
        import importlib
        os.environ['ENVANTER_DATA'] = self.d.name
        import yedek
        importlib.reload(yedek)
        self.assertTrue(yedek.gecerli(os.path.join(kl, dosyalar[0])))

    def test_yedek_klasoru_ve_geri_yukleme(self):
        self.sifre()
        hedef = os.path.join(self.d.name, 'dis')
        env = dict(self.env, YEDEK_KLASORU=hedef)
        r = self.calistir(os.path.join(S, 'yedek.py'), env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        dosyalar = [f for f in os.listdir(hedef) if f.startswith('envanter_')]
        self.assertEqual(len(dosyalar), 1)
        yol = os.path.join(hedef, dosyalar[0])
        # canlı veriyi boz, sonra yedekten dön
        db = os.path.join(self.d.name, 'envanter.db')
        c = sqlite3.connect(db)
        c.execute("DELETE FROM users")
        c.commit()
        c.close()
        r = self.calistir(os.path.join(S, 'geri_yukle.py'), yol)
        self.assertIn('Geri yüklendi', r.stdout, r.stderr)
        c = sqlite3.connect(db)
        self.assertEqual(c.execute('SELECT COUNT(*) FROM users').fetchone()[0], 1)
        c.close()
        self.assertTrue(any(f.startswith('geri_yuklemeden_once_') for f in os.listdir(os.path.join(self.d.name, 'yedekler'))))

    def test_bozuk_yedek_yuklenmez(self):
        self.sifre()
        bozuk = os.path.join(self.d.name, 'bozuk.db')
        open(bozuk, 'wb').write(b'bu bir veritabani degil' * 50)
        r = self.calistir(os.path.join(S, 'geri_yukle.py'), bozuk)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('geçerli', r.stderr + r.stdout)
        c = sqlite3.connect(os.path.join(self.d.name, 'envanter.db'))
        self.assertEqual(c.execute('SELECT COUNT(*) FROM users').fetchone()[0], 1)

    def test_sunucu_baslar_ve_saglik_yanitlar(self):
        s = socket.socket()
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
        s.close()
        p = subprocess.Popen([sys.executable, os.path.join(S, 'calistir.py')], cwd=KOK, env=dict(
            self.env, DINLE_PORT=str(port), DINLE_ADRES='127.0.0.1'), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            ok = False
            for _ in range(40):
                try:
                    ok = urllib.request.urlopen('http://127.0.0.1:%d/saglik' % port, timeout=1).read() == b'ok'
                    break
                except Exception:
                    time.sleep(0.25)
            self.assertTrue(ok)
        finally:
            p.terminate()
            p.wait(10)

    def test_gecersiz_port_cikis_kodu_78(self):
        r = self.calistir(os.path.join(S, 'calistir.py'), env=dict(self.env, DINLE_PORT='abc'))
        self.assertEqual(r.returncode, 78)

    def test_etiket_deneme_aygita_yazar(self):
        self.sifre()
        aygit = os.path.join(self.d.name, 'lp0')
        open(aygit, 'wb').close()
        r = self.calistir(os.path.join(S, 'etiket_deneme.py'), env=dict(self.env, ETIKET_AYGIT=aygit))
        self.assertIn('gönderildi', r.stdout, r.stderr)
        v = open(aygit, 'rb').read()
        self.assertIn(b'QRCODE', v)
        self.assertIn(b'GAP 2.5 mm,0 mm', v)
        r = self.calistir(os.path.join(S, 'etiket_deneme.py'))               # yazıcı seçilmemiş
        self.assertEqual(r.returncode, 2)

    def test_env_yaz_ve_oku(self):
        sys.path.insert(0, os.path.join(KOK, 'app'))
        import ortam
        k = self.d.name
        ortam.env_yaz('ETIKET_USB_ID', '2d37:82c5', k)
        ortam.env_yaz('DINLE_PORT', '8000', k)
        ortam.env_yaz('ETIKET_USB_ID', 'aaaa:bbbb', k)
        self.assertEqual(ortam.env_oku('ETIKET_USB_ID', k), 'aaaa:bbbb')
        self.assertEqual(open(os.path.join(k, '.env')).read().count('ETIKET_USB_ID'), 1)


if __name__ == '__main__':
    unittest.main()


class Drive(unittest.TestCase):
    def test_rclone_ile_yukleme_ve_yeniden_deneme(self):
        d = tempfile.mkdtemp()
        sys.path.insert(0, S)
        sys.path.insert(0, os.path.join(KOK, 'app'))
        os.environ['ENVANTER_DATA'] = d
        os.makedirs(os.path.join(d, 'rclone'))
        gunluk = os.path.join(d, 'rclone.log')
        exe = os.path.join(d, 'rclone', 'rclone')
        open(exe, 'w').write('#!/bin/sh\necho "$@" >> %s\nexit ${RCLONE_KOD:-0}\n' % gunluk)
        os.chmod(exe, 0o755)
        import importlib
        import yedek
        importlib.reload(yedek)
        self.assertIsNone(yedek.bulut_gonder(KOK))                      # [envanterdrive] yok → kurulu değil
        open(os.path.join(d, 'rclone', 'rclone.conf'), 'w').write('[envanterdrive]\ntype = drive\n')
        import stok
        c = stok.baglan(os.path.join(d, 'envanter.db'))
        stok.kur(c)
        c.close()
        y = yedek.al(KOK)
        self.assertTrue(os.path.exists(y))
        satirlar = open(gunluk).read().splitlines()
        self.assertTrue(satirlar[0].startswith('copy ') and 'envanterdrive:EnvanterYedek' in satirlar[0], satirlar)
        self.assertTrue(satirlar[1].startswith('delete '))
        self.assertTrue(os.path.exists(os.path.join(d, 'bulut_son.txt')))
        self.assertFalse(yedek._bulut_gerekli(KOK))
        time.sleep(1.1)
        yedek.al(KOK, harici=False)                                      # yeni yedek, Drive'a gitmedi
        self.assertTrue(yedek._bulut_gerekli(KOK))
        os.environ['RCLONE_KOD'] = '1'                                   # internet yok: başarısız, işaret güncellenmez
        self.assertFalse(yedek.bulut_gonder(KOK))
        os.environ.pop('RCLONE_KOD')
        self.assertTrue(yedek._bulut_gerekli(KOK))
        os.environ.pop('ENVANTER_DATA')


class Domain(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, S)
        sys.path.insert(0, os.path.join(KOK, 'app'))
        import domain_bagla
        self.d = domain_bagla

    def test_alan_temizle(self):
        self.assertEqual(self.d.alan_temizle(' HTTPS://Ornek.com/yol?x=1 '), 'ornek.com')
        for kotu in ('', 'ornek', 'a b.com', 'http://', '.com'):
            with self.assertRaises(ValueError):
                self.d.alan_temizle(kotu)

    def test_token_ayikla_ve_gizle(self):
        t = 'eyJ' + 'a' * 80
        self.assertEqual(self.d.token_ayikla('cloudflared.exe service install ' + t), t)
        self.assertIsNone(self.d.token_ayikla('token yok'))
        self.assertNotIn(t, self.d.gizle('hata ' + t, t))

    def test_acik_mi(self):
        import io

        class Y(io.BytesIO):
            status = 200
            def __enter__(s): return s
            def __exit__(s, *a): pass
        self.assertEqual(self.d.acik_mi('x.com', lambda i, timeout: Y(b'ok'))[0], True)
        self.assertEqual(self.d.acik_mi('x.com', lambda i, timeout: Y(b'<html>'))[0], False)

    def test_tunel_kur_imza_dogrulanmazsa_kurmaz(self):
        cagrilar = []
        self.d.cloudflared_yolu = lambda: None
        ok, m = self.d.tunel_kur('eyJ' + 'a' * 80, calistir=lambda *a, **k: cagrilar.append(a), indir=lambda u, f: None,
                                 imza=lambda f: False, yaz=lambda *_: None)
        self.assertFalse(ok)
        self.assertEqual(cagrilar, [])


class Sozlesme(unittest.TestCase):
    """Windows/Linux dosyalarının bozulmaması için biçim denetimi (Windows'ta çalıştırılamadığı için kritik)."""
    def oku(self, *yol, ikili=False):
        return open(os.path.join(KOK, *yol), 'rb' if ikili else 'r', encoding=None if ikili else 'utf-8').read()

    def test_bat_crlf_ascii_ve_parantezli_blok_yok(self):
        b = self.oku('ENVANTER.bat', ikili=True)
        self.assertNotIn(b'\n', b.replace(b'\r\n', b''))                   # her satır sonu CRLF
        b.decode('ascii')                                                  # Türkçe karakter yok (cmd kod sayfası tuzağı)
        for no, s in enumerate(b.decode().splitlines(), 1):
            ust = s.strip().lower()
            if ust.startswith('rem') or ust.startswith('echo'):
                continue
            self.assertFalse(ust.endswith('('), 'parantezli blok satir %d' % no)
            self.assertFalse(ust.startswith(')'), 'parantezli blok satir %d' % no)

    def test_kopru_bat_crlf_ascii(self):
        b = self.oku('KOPRU.bat', ikili=True)
        self.assertNotIn(b'\n', b.replace(b'\r\n', b''))
        b.decode('ascii')

    def test_bat_etiketleri_tanimli(self):
        b = self.oku('ENVANTER.bat')
        import re
        tanimli = set(re.findall(r'(?m)^:(\w+)', b))
        kullanilan = set(re.findall(r'goto :(\w+)|call :(\w+)', b))
        for g, c in kullanilan:
            self.assertIn(g or c, tanimli)

    def test_ps1_ascii(self):
        self.oku('install', 'kur.ps1', ikili=True).decode('ascii')

    def test_ps1_parantez_ve_suslu_parantez_dengeli(self):
        s = self.oku('install', 'kur.ps1')
        s = __import__('re').sub(r"'[^'\n]*'", "''", s)                  # tırnaklı metinleri at
        s = __import__('re').sub(r'"[^"\n]*"', '""', s)
        s = __import__('re').sub(r'#[^\n]*', '', s)
        self.assertEqual(s.count('{'), s.count('}'))
        self.assertEqual(s.count('('), s.count(')'))

    def test_sh_sozdizimi(self):
        for f in ('install/kurulum.sh', 'envanter'):
            r = subprocess.run(['bash', '-n', os.path.join(KOK, f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_udev_ve_servis_sablonlari(self):
        for f in ('install/99-etiket.rules', 'install/99-envanter-usb-yedek.rules'):
            for s in self.oku(*f.split('/')).splitlines():
                if s.strip() and not s.startswith('#'):
                    self.assertTrue(s.count('"') % 2 == 0 and '==' in s or '+=' in s, s)
        for f in ('envanter.service', 'envanter-yedek.service', 'envanter-usb.service'):
            t = self.oku('install', f + '.example')
            self.assertIn('[Service]', t)
            self.assertIn('DIZIN', t)


class Https(unittest.TestCase):
    def setUp(self):
        if S not in sys.path:
            sys.path.insert(0, S)

    def test_sertifika_ayari_ve_dosya_denetimi(self):
        import calistir
        d = tempfile.mkdtemp()
        os.environ['DINLE_ADRES'] = '127.0.0.1'
        try:
            for k in ('SERTIFIKA_DOSYASI', 'SERTIFIKA_ANAHTARI'):
                os.environ.pop(k, None)
            self.assertIsNone(calistir.https_dosyalari())                       # ayar yok -> http, uyarı yok
            os.environ['SERTIFIKA_DOSYASI'] = os.path.join(d, 'yok.pem')
            os.environ['SERTIFIKA_ANAHTARI'] = os.path.join(d, 'yok.key')
            self.assertIsNone(calistir.https_dosyalari())                       # dosya yok -> http'ye düş
            for k in ('SERTIFIKA_DOSYASI', 'SERTIFIKA_ANAHTARI'):
                open(os.environ[k], 'w').write('x')
            self.assertEqual(len(calistir.https_dosyalari()), 2)
        finally:
            for k in ('SERTIFIKA_DOSYASI', 'SERTIFIKA_ANAHTARI'):
                os.environ.pop(k, None)

    def test_lego_komutu(self):
        import sertifika_al
        k = sertifika_al.komut('lego', 'a.com', 'e@x.com', False)
        self.assertEqual(k[-1], 'run'); self.assertIn('cloudflare', k)
        self.assertEqual(sertifika_al.komut('lego', 'a.com', 'e@x.com', True)[-3:], ['renew', '--days', '30'])

    def test_yenileme_izleyici(self):
        import calistir
        d = tempfile.mkdtemp(); sert = os.path.join(d, 'a.crt'); open(sert, 'w').write('x')
        olay = []
        def yenile():
            open(sert, 'w').write('yeni'); os.utime(sert, (time.time() + 5, time.time() + 5))
        calistir.yenileme_izle(sert, lambda: olay.append('dur'), yenile=yenile, bekle=lambda s: None)
        self.assertEqual(olay, ['dur'])                       # dosya değişti -> sunucu durdurulur
        sayi = []
        def bozuk():
            sayi.append(1)
            if len(sayi) >= 2: raise KeyboardInterrupt
            raise RuntimeError('ag yok')
        with self.assertRaises(KeyboardInterrupt):
            calistir.yenileme_izle(sert, lambda: olay.append('x'), yenile=bozuk, bekle=lambda s: None)
        self.assertEqual(olay, ['dur'])                       # hata olunca sunucu durdurulmaz, döngü sürer
