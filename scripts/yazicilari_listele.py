#!/usr/bin/env python3
"""Etiket yazıcısını listeler / seçtirir. Seçim .env'e yazılır.
  python scripts/yazicilari_listele.py           yalnız listeler
  python scripts/yazicilari_listele.py --sec     numara sorar ve .env'e yazar
  python scripts/yazicilari_listele.py --satirlar   makine çıktısı: kimlik<TAB>ad (kurulum betikleri için)
Windows: sürücülü yazıcı adı (ETIKET_YAZICI_ADI). Linux: USB kimliği (ETIKET_USB_ID, lsusb'deki xxxx:yyyy).
Çıkış kodu: 10 = yeni seçim yapıldı (uygulama yeniden başlatılmalı)."""
import re
import sys

import _yol
from _yol import ortam
import yazici

ANAHTAR = ('xp-dt', 'xp-470', 'xprinter', 'etiket', 'label', 'barkod', 'barcode')


def liste():
    if sys.platform == 'win32':
        return [(p, p, any(a in p.lower() for a in ANAHTAR)) for p in yazici.win_yazicilar()
                if not re.match(r'(?i)^(Microsoft|OneNote|Fax|Root Print|Send To|Adobe PDF)', p)], 'ETIKET_YAZICI_ADI'
    return [(k, ad, any(a in ad.lower() for a in ANAHTAR) or s) for k, ad, s in yazici.usb_yazicilar()], 'ETIKET_USB_ID'


def main():
    ogeler, anahtar = liste()
    if '--satirlar' in sys.argv:
        for k, ad, _ in ogeler:
            print('%s\t%s' % (k, ad))
        return 0
    simdi = ortam.env_oku(anahtar)
    if not ogeler:
        print('Yazıcı bulunamadı. Yazıcıyı USB ile takıp açın%s.' % (
            '; sürücüsünü kurun (Windows)' if sys.platform == 'win32' else '; pyusb/libusb kurulu olmalı: pip install pyusb'))
        return 0
    print('Bulunan yazıcılar:')
    for i, (k, ad, ipucu) in enumerate(ogeler, 1):
        print('  %s %2d) %s%s%s' % ('>>' if simdi and simdi == k else '  ', i, ad, '' if k == ad else '  (USB %s)' % k,
                                   '   [etiket yazıcısı olabilir]' if ipucu else ''))
    if '--sec' not in sys.argv:
        return 0
    oner = next((i for i, o in enumerate(ogeler, 1) if o[2]), 0)
    try:
        c = input('Etiket yazıcısının numarası [Enter = %s]: ' % (oner or 'değiştirme')).strip() or str(oner or '')
    except EOFError:
        return 0
    if not c.isdigit() or not 1 <= int(c) <= len(ogeler):
        print('Seçim yapılmadı; hiçbir şey değişmedi.')
        return 0
    k, ad, _ = ogeler[int(c) - 1]
    ortam.env_yaz(anahtar, k)
    print('Etiket yazıcısı kaydedildi: %s' % ad)
    return 10


if __name__ == '__main__':
    sys.exit(main())
