#!/usr/bin/env python3
"""Deneme etiketi basar (kurulumdaki yazıcı ayarıyla). Etiket boyutu/boşluğu/kaydırma uygulamadaki Ayarlar'dan okunur."""
import sys

import _yol
from _yol import ortam
import etiket
import stok
import yazici


def main():
    tur, ad = yazici.ortamdan()
    if not tur:
        print('Yazıcı seçilmemiş. Önce: yazıcı seç (kurulum menüsü).')
        return 2
    c = stok.baglan(ortam.db_yolu()) if __import__('os').path.exists(ortam.db_yolu()) else None
    g = lambda k: (c.execute('SELECT value FROM settings WHERE key=?', (k,)).fetchone() or [None])[0] if c else None
    d = lambda k: g(k) or etiket.VARSAYILAN[k]
    adres = etiket.qr_adresi(d('taban_adres') or 'http://BILGISAYAR-IP:8000', 'P0000001')
    veri = etiket.tspl_yerel('P0000001', 'DENEME ETIKETI 58x40', 'P0000001', adres, d('etiket_en'), d('etiket_boy'),
                             d('etiket_bosluk'), d('etiket_dpi'), 1, int(d('etiket_x')), int(d('etiket_y')),
                             int(d('etiket_yogunluk')))
    ok, mesaj = yazici.gonder(veri, tur, ad)
    print(mesaj)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
