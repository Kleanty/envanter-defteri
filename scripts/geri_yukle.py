#!/usr/bin/env python3
"""Yedekten geri yükleme. ÖNCE uygulamayı durdur (ENVANTER.bat > Durdur / ./envanter durdur).
  python scripts/geri_yukle.py            listeden numara seç
  python scripts/geri_yukle.py DOSYA.db   belirli yedeği yükle
Mevcut veritabanı silinmez: yüklemeden önce data/yedekler/geri_yuklemeden_once_*.db olarak saklanır."""
import glob
import os
import sqlite3
import sys
import time

import _yol
from _yol import KOK
import yedek


def adaylar():
    yerler = [yedek.klasor()]
    usb = yedek.usb_bul()
    if usb:
        yerler.append(os.path.join(usb, 'EnvanterYedek'))
    ek = os.environ.get('YEDEK_KLASORU', '').strip()
    if ek:
        yerler.append(ek)
    bulunan = {}
    for y in yerler:
        for f in glob.glob(os.path.join(y, 'envanter_*.db')) + glob.glob(os.path.join(y, 'geri_yuklemeden_once_*.db')):
            bulunan[f] = os.path.getmtime(f)
    return sorted(bulunan.items(), key=lambda x: -x[1])


def yukle(kaynak):
    if not yedek.gecerli(kaynak):
        raise SystemExit('Bu dosya geçerli bir Envanter yedeği değil (bozuk olabilir). Hiçbir şey değişmedi.')
    db = os.path.join(os.environ.get('ENVANTER_DATA') or os.path.join(KOK, 'data'), 'envanter.db')
    os.makedirs(os.path.dirname(db), exist_ok=True)
    if os.path.exists(db):
        once = os.path.join(yedek.klasor(), 'geri_yuklemeden_once_' + time.strftime('%Y%m%d_%H%M%S') + '.db')
        os.makedirs(yedek.klasor(), exist_ok=True)
        yedek._kopya_al(db, once)
        print('Mevcut veri saklandı:', once)
    s = sqlite3.connect('file:%s?mode=ro' % kaynak.replace('\\', '/'), uri=True)
    d = sqlite3.connect(db, timeout=30)
    try:
        s.backup(d)                                  # WAL dosyaları dahil tutarlı yazım
    finally:
        d.close()
        s.close()
    print('Geri yüklendi:', kaynak)


def main():
    if len(sys.argv) > 1:
        return yukle(sys.argv[1])
    ad = adaylar()
    if not ad:
        raise SystemExit('Yedek bulunamadı.')
    print('Yedekler (en yeni üstte):')
    for i, (f, mt) in enumerate(ad[:20], 1):
        print('  %2d) %s   %s   %.1f MB' % (i, time.strftime('%d.%m.%Y %H:%M', time.localtime(mt)), f, os.path.getsize(f) / 1e6))
    c = input('Geri yüklenecek yedeğin numarası (Enter = vazgeç): ').strip()
    if not c.isdigit() or not 1 <= int(c) <= min(20, len(ad)):
        raise SystemExit('Vazgeçildi; hiçbir şey değişmedi.')
    if input('Şu anki veri bu yedekle DEĞİŞTİRİLECEK (eskisi saklanır). Onaylıyor musun? [e/H]: ').strip().lower() != 'e':
        raise SystemExit('Vazgeçildi.')
    yukle(ad[int(c) - 1][0])


if __name__ == '__main__':
    main()
