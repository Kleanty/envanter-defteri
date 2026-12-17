#!/usr/bin/env python3
"""Destek için tek dosyalık hata raporu üretir (zip). İçine KİŞİSEL VERİ ve ŞİFRE girmez:
sürüm/sistem bilgisi, .env (şifre/anahtar/token değerleri gizli), kayıt dosyalarının son satırları, veritabanı SAYILARI
(ürün adı, fiyat, müşteri verisi YOK), yedek listesi, yazıcı seçimi. Çıktı: masaüstü (yoksa data/) → envanter-rapor-TARIH.zip"""
import io
import os
import platform
import re
import sqlite3
import sys
import time
import zipfile

import _yol
from _yol import KOK, ortam

GIZLI = re.compile(r'(?i)(sifre|password|secret|token|key|anahtar|pass)')


def maskele_env(metin):
    cikti = []
    for s in metin.splitlines():
        if '=' in s and not s.lstrip().startswith('#'):
            k, v = s.split('=', 1)
            if GIZLI.search(k) and v.strip():
                s = k + '=****'
        cikti.append(s)
    return '\n'.join(cikti)


def son_satirlar(yol, n=300):
    try:
        with open(yol, encoding='utf-8', errors='replace') as f:
            return ''.join(f.readlines()[-n:])
    except OSError:
        return '(yok)'


def db_ozeti():
    yol = ortam.db_yolu()
    if not os.path.exists(yol):
        return 'Veritabanı yok.'
    c = sqlite3.connect('file:%s?mode=ro' % yol.replace('\\', '/'), uri=True)
    sat = []
    try:
        sat.append('integrity_check: ' + c.execute('PRAGMA integrity_check').fetchone()[0])
        for t in ('users', 'products', 'locations', 'stock', 'stock_movements'):
            try:
                sat.append('%s: %d kayıt' % (t, c.execute('SELECT COUNT(*) FROM ' + t).fetchone()[0]))
            except sqlite3.Error:
                sat.append(t + ': okunamadı')
        sat.append('negatif stok kayıtları: %d' % c.execute('SELECT COUNT(*) FROM stock WHERE qty_milli<0').fetchone()[0])
    except sqlite3.Error as e:
        sat.append('Hata: %r' % e)
    finally:
        c.close()
    return '\n'.join(sat)


def main():
    simdi = time.strftime('%Y%m%d-%H%M%S')
    masaustu = os.path.join(os.path.expanduser('~'), 'Desktop')
    hedef_kl = masaustu if os.path.isdir(masaustu) else os.path.join(KOK, 'data')
    os.makedirs(hedef_kl, exist_ok=True)
    yol = os.path.join(hedef_kl, 'envanter-rapor-%s.zip' % simdi)
    veri = ortam.veri_klasoru()
    try:
        env = maskele_env(open(os.path.join(KOK, '.env'), encoding='utf-8-sig').read())
    except OSError:
        env = '(.env yok)'
    yedekler = ''
    kl = os.path.join(veri, 'yedekler')
    if os.path.isdir(kl):
        for f in sorted(os.listdir(kl))[-15:]:
            yedekler += '%s  %.1f MB\n' % (f, os.path.getsize(os.path.join(kl, f)) / 1e6)
    sistem = 'Envanter hata raporu %s\nPython %s\n%s\nKOK=%s\n' % (simdi, sys.version.split()[0], platform.platform(), KOK)
    try:
        import yazici
        sistem += 'Yazıcı seçimi: %s\nUSB yazıcılar: %s\n' % (yazici.ortamdan(), yazici.usb_yazicilar())
    except Exception as e:
        sistem += 'Yazıcı bilgisi alınamadı: %r\n' % e
    with zipfile.ZipFile(yol, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('sistem.txt', sistem)
        z.writestr('env-gizli.txt', env)
        z.writestr('veritabani-ozet.txt', db_ozeti())
        z.writestr('yedekler.txt', yedekler or '(yok)')
        for ad in ('hatalar.log', 'sunucu.log', 'yedek.log'):
            z.writestr(ad, son_satirlar(os.path.join(veri, ad)))
    print('Rapor hazır:', yol)
    print('Bu dosyayı gönderebilirsin; şifre ve ürün/müşteri verisi içermez.')


if __name__ == '__main__':
    main()
