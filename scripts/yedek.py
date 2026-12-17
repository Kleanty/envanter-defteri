#!/usr/bin/env python3
"""SQLite yedeği (Windows ve Linux). Elle:  python scripts/yedek.py
Her yedek şu yerlere gider (hangisi varsa):
  1) data/yedekler/envanter_YYYYMMDD_HHMMSS.db   (her zaman)
  2) USB bellek: birim adı 'envanteryedek' olan bellek takılıysa <bellek>/EnvanterYedek/  (başka belleğe yazılmaz; ad: USB_YEDEK_ADI)
  3) .env'de YEDEK_KLASORU verilmişse o klasör
  4) Google Drive: ENVANTER.bat > Google Drive yedeği kur (Linux: ./envanter drive) yapıldıysa Drive > EnvanterYedek
     (rclone; yalnız yeni dosyalar yüklenir, 30 günden eskiler Drive'dan silinir; internet yoksa sonraki turda denenir)
Yedek uygulama çalışırken de güvenle alınır (SQLite yedekleme arayüzü) ve bütünlüğü doğrulanır.
Saklama: 30 günden eski yedekler silinir; en yeni 10 yedek her durumda kalır.
Seçenek: --duzenli  (günlük görev: son yedek 12 saatten eskiyse yeni alır, takılı USB'ye en yenisini kopyalar)"""
import glob
import os
import shutil
import sqlite3
import subprocess
import sys
import time

import _yol
from _yol import KOK, ortam

SAKLAMA_GUN = 30
EN_AZ = 10
ONEK = 'envanter_'
BULUT_UZAK = 'envanterdrive:EnvanterYedek'


def klasor(kok=None):
    return os.path.join(os.environ.get('ENVANTER_DATA') or os.path.join(kok or KOK, 'data'), 'yedekler')


def _log(mesaj):
    print(mesaj, flush=True)
    ortam.hata_kaydet('yedek', mesaj)


def gecerli(yol):
    """Dosya geçerli bir Envanter veritabanı mı (bütünlük + products tablosu)."""
    try:
        c = sqlite3.connect('file:%s?mode=ro' % yol.replace('\\', '/'), uri=True)
        try:
            ok = c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            return ok and bool(c.execute("SELECT 1 FROM sqlite_master WHERE name='stock_movements'").fetchone())
        finally:
            c.close()
    except sqlite3.Error:
        return False


def _kopya_al(kaynak, hedef):
    s = sqlite3.connect(kaynak, timeout=30)
    d = sqlite3.connect(hedef)
    try:
        s.backup(d)
        d.execute('PRAGMA journal_mode=DELETE')      # yedek tek dosya olsun (-wal/-shm artığı kalmasın)
    finally:
        d.close()
        s.close()


def eskileri_sil(kl, simdi=None):
    simdi = simdi or time.time()
    dos = sorted(((os.path.getmtime(f), f) for f in glob.glob(os.path.join(kl, ONEK + '*.db'))), reverse=True)
    silinen = []
    for sira, (mt, f) in enumerate(dos):
        if sira >= EN_AZ and simdi - mt > SAKLAMA_GUN * 86400:
            try:
                os.remove(f)
                silinen.append(f)
            except OSError:
                pass
    return silinen


# ---------------------------------------------------------------- USB bellek (birim adıyla)
def _norm(s):
    return ''.join(c for c in str(s).lower() if c.isalnum())


def usb_bul(ad=None):
    """Birim adı eşleşen takılı bellek kök yolu; yoksa None. Başka hiçbir belleğe yazılmaz."""
    ad = _norm(ad or os.environ.get('USB_YEDEK_ADI', 'envanteryedek'))
    if sys.platform == 'win32':
        import ctypes
        for h in 'DEFGHIJKLMNOPQRSTUVWXYZ':
            kok = h + ':\\'
            if not os.path.exists(kok):
                continue
            tampon = ctypes.create_unicode_buffer(261)
            try:
                if ctypes.windll.kernel32.GetVolumeInformationW(kok, tampon, 261, None, None, None, None, 0) \
                        and _norm(tampon.value) == ad:
                    return kok
            except Exception:
                pass
        return None
    try:
        import json
        j = json.loads(subprocess.run(['lsblk', '-J', '-o', 'LABEL,MOUNTPOINT'], capture_output=True, text=True,
                                      timeout=10).stdout or '{}')
    except Exception:
        return None

    def gez(dugumler):
        for d in dugumler:
            if d.get('LABEL') and d.get('MOUNTPOINT') and _norm(d['LABEL']) == ad:
                return d['MOUNTPOINT']
            r = gez(d.get('children') or [])
            if r:
                return r
    return gez(j.get('blockdevices') or [])


def _rclone(kok=KOK):
    """(exe, conf) — rclone ve [envanterdrive] ayarı varsa; yoksa None (Drive kurulmamış)."""
    kl = os.path.join(os.environ.get('ENVANTER_DATA') or os.path.join(kok, 'data'), 'rclone')
    exe = os.path.join(kl, 'rclone.exe' if os.name == 'nt' else 'rclone')
    if not os.path.exists(exe):
        exe = shutil.which('rclone') or ''
    conf = os.path.join(kl, 'rclone.conf')
    try:
        kurulu = '[envanterdrive]' in open(conf, encoding='utf-8-sig', errors='replace').read()
    except OSError:
        kurulu = False
    return (exe, conf) if exe and kurulu else None


def bulut_gonder(kok=KOK):
    """Drive'da olmayan yerel yedekleri yükler, eskileri siler. True/False; Drive kurulu değilse None."""
    r = _rclone(kok)
    if not r:
        return None
    exe, conf = r
    yerel = klasor(kok)
    bayrak = {'creationflags': 0x08000000} if os.name == 'nt' else {}
    ortak = ['--config', conf, '--retries', '2', '--low-level-retries', '3', '--contimeout', '20s', '--timeout', '90s']
    try:
        p = subprocess.run([exe, 'copy', yerel, BULUT_UZAK, '--include', ONEK + '*.db', '--max-age', '%dd' % SAKLAMA_GUN]
                           + ortak, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=1500, **bayrak)
        if p.returncode != 0:
            _log('Drive yüklemesi BAŞARISIZ (internet yok olabilir, sonraki turda denenecek): ' + (p.stderr or p.stdout or '').strip()[-300:])
            return False
        d = subprocess.run([exe, 'delete', BULUT_UZAK, '--include', ONEK + '*.db', '--min-age', '%dd' % SAKLAMA_GUN] + ortak,
                           capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=600, **bayrak)
        if d.returncode != 0:
            _log("Drive'da eski yedekler silinemedi (yükleme başarılı): " + (d.stderr or '').strip()[-200:])
        with open(os.path.join(os.path.dirname(klasor(kok)), 'bulut_son.txt'), 'w') as f:
            f.write(time.strftime('%Y-%m-%d %H:%M:%S'))
        return True
    except Exception as e:
        _log('Drive yüklemesi hata verdi: %r' % e)
        return False


def _bulut_gerekli(kok=KOK):
    """Drive kuruluysa ve son başarılı yüklemeden beri yeni yedek varsa True."""
    if not _rclone(kok):
        return False
    d = os.path.dirname(klasor(kok))
    try:
        son_yukleme = os.path.getmtime(os.path.join(d, 'bulut_son.txt'))
    except OSError:
        return True
    return any(os.path.getmtime(f) > son_yukleme for f in glob.glob(os.path.join(klasor(kok), ONEK + '*.db')))


def _harici_hedefler():
    h = []
    usb = usb_bul()
    if usb:
        h.append(os.path.join(usb, 'EnvanterYedek'))
    ek = os.environ.get('YEDEK_KLASORU', '').strip()
    if ek:
        h.append(ek)
    return h


def al(kok=KOK, harici=True):
    """Yedek alır; yol döner (veritabanı yoksa None). Yedek bozuksa siler ve hata verir."""
    db = os.path.join(os.environ.get('ENVANTER_DATA') or os.path.join(kok, 'data'), 'envanter.db')
    if not os.path.exists(db):
        return None
    kl = klasor(kok)
    os.makedirs(kl, exist_ok=True)
    hedef = os.path.join(kl, ONEK + time.strftime('%Y%m%d_%H%M%S') + '.db')
    _kopya_al(db, hedef)
    if not gecerli(hedef):
        os.remove(hedef)
        raise RuntimeError('Yedek doğrulanamadı (bütünlük hatası); silindi.')
    eskileri_sil(kl)
    if harici:
        for h in _harici_hedefler():
            try:
                os.makedirs(h, exist_ok=True)
                shutil.copy2(hedef, os.path.join(h, os.path.basename(hedef)))
                eskileri_sil(h)
            except OSError as e:
                _log('Yedek %s konumuna kopyalanamadı: %s' % (h, e))
        bulut_gonder(kok)
    return hedef


def duzenli(kok=KOK):
    kl = klasor(kok)
    son = max(glob.glob(os.path.join(kl, ONEK + '*.db')), key=os.path.getmtime, default=None)
    if son is None or time.time() - os.path.getmtime(son) > 12 * 3600:
        return al(kok)
    if _bulut_gerekli(kok):                        # önceki yükleme başarısız olduysa (internet yoktu) yeniden dene
        bulut_gonder(kok)
    for h in _harici_hedefler():                   # USB yeni takıldıysa en yenisini ona da koy
        try:
            os.makedirs(h, exist_ok=True)
            if not os.path.exists(os.path.join(h, os.path.basename(son))):
                shutil.copy2(son, os.path.join(h, os.path.basename(son)))
        except OSError as e:
            _log('Yedek %s konumuna kopyalanamadı: %s' % (h, e))
    return son


if __name__ == '__main__':
    try:
        y = duzenli() if '--duzenli' in sys.argv else al()
    except Exception as e:
        _log('YEDEK ALINAMADI: %r' % e)
        sys.exit(1)
    print('Yedek:', y or 'veritabanı henüz yok')
