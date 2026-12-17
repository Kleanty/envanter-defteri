#!/usr/bin/env python3
"""Linux: birim adı 'envanteryedek' olan USB bellek takılınca (udev) yedeği belleğe kopyalar ve güvenle çıkarır.
ROOT olarak çalışır (systemd başlatır); başka etiketli belleklere dokunmaz. Yeni yedeği KULLANICI olarak alır
(veri dosyaları root'a ait olmasın).  Elle:  sudo python scripts/usb_yedek.py --kullanici ad"""
import argparse
import json
import os
import pwd
import shutil
import subprocess
import sys

import _yol
from _yol import KOK
import yedek

NOKTA = '/run/envanter-usb'


def bul():
    j = json.loads(subprocess.run(['lsblk', '-J', '-o', 'PATH,LABEL,MOUNTPOINT,FSTYPE'], capture_output=True, text=True,
                                  timeout=15).stdout or '{}')
    ad = yedek._norm(os.environ.get('USB_YEDEK_ADI', 'envanteryedek'))

    def gez(dl):
        for d in dl:
            if d.get('LABEL') and yedek._norm(d['LABEL']) == ad:
                return d
            r = gez(d.get('children') or [])
            if r:
                return r
    return gez(j.get('blockdevices') or [])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--kullanici', required=True)
    a = ap.parse_args()
    d = bul()
    if not d:
        print("'%s' etiketli bellek yok; atlandı." % os.environ.get('USB_YEDEK_ADI', 'envanteryedek'))
        return 0
    biz_bagladik = False
    hedef = d.get('MOUNTPOINT')
    if not hedef:
        os.makedirs(NOKTA, exist_ok=True)
        u = pwd.getpwnam(a.kullanici)
        sec = 'uid=%d,gid=%d' % (u.pw_uid, u.pw_gid) if d.get('FSTYPE') in ('vfat', 'exfat', 'ntfs', 'ntfs3') else 'rw'
        if subprocess.run(['mount', '-o', sec, d['PATH'], NOKTA], capture_output=True).returncode != 0:
            yedek._log('USB bellek bağlanamadı: ' + d['PATH'])
            return 1
        hedef, biz_bagladik = NOKTA, True
    try:
        subprocess.run(['runuser', '-u', a.kullanici, '--', sys.executable, os.path.join(KOK, 'scripts', 'yedek.py')],
                       capture_output=True, timeout=600)                         # yeni yedek (kullanıcı olarak)
        kl = yedek.klasor()
        son = max((os.path.join(kl, f) for f in os.listdir(kl) if f.startswith('envanter_') and f.endswith('.db')),
                  key=os.path.getmtime, default=None)
        if not son:
            print('Kopyalanacak yedek yok.')
            return 0
        os.makedirs(os.path.join(hedef, 'EnvanterYedek'), exist_ok=True)
        shutil.copy2(son, os.path.join(hedef, 'EnvanterYedek', os.path.basename(son)))
        yedek.eskileri_sil(os.path.join(hedef, 'EnvanterYedek'))
        subprocess.run(['sync'])
        print('USB belleğe yedeklendi:', os.path.basename(son))
    except Exception as e:
        yedek._log('USB yedeği başarısız: %r' % e)
        return 1
    finally:
        if biz_bagladik:
            subprocess.run(['umount', NOKTA], capture_output=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
