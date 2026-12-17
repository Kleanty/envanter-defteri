#!/usr/bin/env python3
"""Bulut sunucusunda TÜM dükkânların yedeğini alır (gece çalıştırın). Her dükkân için tutarlı SQLite kopyası + bütünlük denetimi;
eski yedekler silinir. Dükkân başına geri yükleme: yedek dosyasını ilgili klasöre envanter.db olarak kopyalamak yeter (dükkân kapalıyken).
  python scripts/bulut_yedek.py [--sakla 30]
Yedekler: <BULUT_VERI>/yedek/<adres>/envanter-YYYYMMDD-HHMM.db   (Drive/uzak kopya için: scripts/drive_kur.py veya rclone ile bu klasörü eşitleyin)"""
import glob
import os
import sqlite3
import sys
import time

import _yol
from _yol import KOK
import bulut


def yedekle(kok, sakla=30, simdi=None):
    kayit = bulut.Kayit(kok)
    damga = time.strftime('%Y%m%d-%H%M', time.localtime(simdi or time.time()))
    sonuc = []
    for r in kayit.liste():
        kaynak = os.path.join(kayit.klasor(r['slug']), 'envanter.db')
        if not os.path.exists(kaynak):
            sonuc.append((r['slug'], False, 'veritabanı yok')); continue
        hedef_klasor = os.path.join(kok, 'yedek', r['slug']); os.makedirs(hedef_klasor, exist_ok=True)
        hedef = os.path.join(hedef_klasor, 'envanter-%s.db' % damga)
        try:
            a = sqlite3.connect(kaynak, timeout=30); b = sqlite3.connect(hedef + '.gecici')
            a.backup(b); b.execute('PRAGMA journal_mode=DELETE'); ok = b.execute('PRAGMA integrity_check').fetchone()[0]
            a.close(); b.close()
            if ok != 'ok':
                os.remove(hedef + '.gecici'); sonuc.append((r['slug'], False, 'bütünlük denetimi başarısız: %s' % ok)); continue
            os.replace(hedef + '.gecici', hedef)
            eskiler = sorted(glob.glob(os.path.join(hedef_klasor, 'envanter-*.db')))
            for e in eskiler[:-sakla]:
                os.remove(e)
            sonuc.append((r['slug'], True, os.path.basename(hedef)))
        except Exception as e:
            sonuc.append((r['slug'], False, repr(e)))
    return sonuc


def main(a):
    sakla = int(a[a.index('--sakla') + 1]) if '--sakla' in a else 30
    kok = os.environ.get('BULUT_VERI') or os.path.join(KOK, 'data', 'bulut')
    sonuc = yedekle(kok, sakla)
    for s, ok, m in sonuc:
        print('%-4s %-24s %s' % ('OK' if ok else 'HATA', s, m))
    return 0 if all(o for _, o, _ in sonuc) else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
