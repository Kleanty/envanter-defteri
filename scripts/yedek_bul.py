#!/usr/bin/env python3
"""Kurulum sırasında: veritabanı YOKSA eski yedek var mı bakar. Satır satır yazar: yol<TAB>tarih<TAB>MB.
Aranan yerler: bu klasörün data/yedekler'i, C:\\Envanter (Windows), ~/Envanter, 'envanteryedek' USB belleği, YEDEK_KLASORU."""
import glob
import os
import sys
import time

import _yol
from _yol import KOK
import yedek


def yerler():
    y = [yedek.klasor(), os.path.join(os.path.expanduser('~'), 'Envanter', 'data', 'yedekler')]
    if sys.platform == 'win32':
        y.append(r'C:\Envanter\data\yedekler')
    usb = yedek.usb_bul()
    if usb:
        y.append(os.path.join(usb, 'EnvanterYedek'))
    if os.environ.get('YEDEK_KLASORU', '').strip():
        y.append(os.environ['YEDEK_KLASORU'].strip())
    return y


def main():
    bulunan = {}
    for kl in yerler():
        for f in glob.glob(os.path.join(kl, 'envanter_*.db')):
            if yedek.gecerli(f):
                bulunan[os.path.realpath(f)] = os.path.getmtime(f)
    for f, mt in sorted(bulunan.items(), key=lambda x: -x[1])[:5]:
        print('%s\t%s\t%.1f' % (f, time.strftime('%d.%m.%Y %H:%M', time.localtime(mt)), os.path.getsize(f) / 1e6))


if __name__ == '__main__':
    main()
