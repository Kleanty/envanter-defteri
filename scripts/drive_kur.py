#!/usr/bin/env python3
"""Google Drive yedeğini kurar (isteğe bağlı). rclone indirilir, Google hesabınla bir kez izin verirsin;
yedekler Drive > EnvanterYedek klasörüne yüklenir (yalnız uygulamanın oluşturduğu dosyalara erişim: drive.file).
  python scripts/drive_kur.py                 bilgisayarda tarayıcı açılır, Google'a giriş yapıp izin ver
  python scripts/drive_kur.py --token '{...}' tarayıcısız bilgisayar: başka bir bilgisayarda `rclone authorize "drive"` çıktısı
Kurduktan sonra bir deneme yedeği Drive'a gönderilir. Kaldırmak: data/rclone klasörünü sil."""
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

import _yol
from _yol import KOK, ortam
import yedek


def indirme_adresi(sistem=None, makine=None):
    sistem = (sistem or platform.system()).lower()
    makine = (makine or platform.machine()).lower()
    mimari = 'arm64' if makine in ('aarch64', 'arm64') else 'arm' if makine.startswith('armv') else 'amd64'
    ad = {'windows': 'windows', 'linux': 'linux', 'darwin': 'osx'}.get(sistem)
    if not ad:
        raise SystemExit('Bu sistem için rclone adresi bilinmiyor: %s' % sistem)
    return 'https://downloads.rclone.org/rclone-current-%s-%s.zip' % (ad, mimari)


def rclone_hazirla():
    kl = os.path.join(ortam.veri_klasoru(), 'rclone')
    os.makedirs(kl, exist_ok=True)
    exe = os.path.join(kl, 'rclone.exe' if os.name == 'nt' else 'rclone')
    if os.path.exists(exe):
        return exe, os.path.join(kl, 'rclone.conf')
    if shutil.which('rclone'):
        return shutil.which('rclone'), os.path.join(kl, 'rclone.conf')
    url = indirme_adresi()
    print('rclone indiriliyor:', url)
    with tempfile.TemporaryDirectory() as t:
        z = os.path.join(t, 'r.zip')
        urllib.request.urlretrieve(url, z)
        with zipfile.ZipFile(z) as zf:
            ad = next(n for n in zf.namelist() if n.endswith('/rclone.exe') or n.endswith('/rclone'))
            with zf.open(ad) as f, open(exe, 'wb') as o:
                shutil.copyfileobj(f, o)
    os.chmod(exe, 0o755)
    return exe, os.path.join(kl, 'rclone.conf')


def main():
    exe, conf = rclone_hazirla()
    kmd = [exe, 'config', 'create', 'envanterdrive', 'drive', 'scope=drive.file', '--config', conf]
    if '--token' in sys.argv:
        kmd += ['config_is_local=false', 'token=' + sys.argv[sys.argv.index('--token') + 1]]
    else:
        print('Tarayıcı açılacak: Google hesabınla giriş yap ve izin ver. (Tarayıcı açılamıyorsa: --token yöntemi, docs/KURULUM.md)')
    if subprocess.run(kmd).returncode != 0:
        raise SystemExit('Drive ayarı yapılamadı.')
    print('Drive ayarı tamam. Deneme yedeği gönderiliyor...')
    y = yedek.al()
    r = yedek.bulut_gonder()
    if r:
        print('Drive yedeği ÇALIŞIYOR. Yedekler Drive > EnvanterYedek klasöründe.')
    else:
        raise SystemExit('Deneme yüklemesi başarısız (internet var mı?). Kayıt: data/hatalar.log')


if __name__ == '__main__':
    main()
