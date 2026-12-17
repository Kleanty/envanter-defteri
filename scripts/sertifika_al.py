#!/usr/bin/env python3
"""Alan adi icin https sertifikasi alir/yeniler (Let's Encrypt, DNS dogrulamasi: Cloudflare). Sertifika icin siteyi internete
acmak GEREKMEZ; yalnizca Cloudflare API anahtari ve alan adinin Cloudflare'de olmasi yeter. Aracin adi: lego (acik kaynak, MIT).
Kullanim:  python scripts/sertifika_al.py alanadiniz.com [--eposta ben@ornek.com]     (ilk kez)
           python scripts/sertifika_al.py --yenile                                   (zamanlanmis gorev: gunde bir)
Cloudflare API anahtari (Zone:DNS:Edit + Zone:Zone:Read) sorulur ve .env icine CF_DNS_API_TOKEN olarak yazilir.
Sonunda .env'e SERTIFIKA_DOSYASI / SERTIFIKA_ANAHTARI yazilir; uygulama yeniden baslayinca https acilir.
NOT: gercek alan adiyla henuz denenmedi; lego komut bicimi belgelerden yazildi."""
import glob
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile

import _yol
from _yol import KOK, ortam

KLASOR = os.path.join(KOK, 'data', 'sertifika')


def lego_yolu():
    ad = 'lego.exe' if os.name == 'nt' else 'lego'
    yerel = os.path.join(KLASOR, 'arac', ad)
    if os.path.isfile(yerel):
        return yerel
    return shutil.which('lego')


def lego_indir():
    """GitHub'dan lego'nun son surumunu data/sertifika/arac icine indirir."""
    sistem = 'windows' if os.name == 'nt' else 'linux'
    mimari = {'x86_64': 'amd64', 'amd64': 'amd64', 'aarch64': 'arm64', 'arm64': 'arm64'}.get(platform.machine().lower())
    if not mimari:
        raise RuntimeError('Bu islemci icin lego bulunamadi: %s' % platform.machine())
    with urllib.request.urlopen('https://api.github.com/repos/go-acme/lego/releases/latest', timeout=30) as r:
        surum = json.load(r)['tag_name']
    uzanti = 'zip' if os.name == 'nt' else 'tar.gz'
    url = 'https://github.com/go-acme/lego/releases/download/%s/lego_%s_%s_%s.%s' % (surum, surum, sistem, mimari, uzanti)
    print('   lego indiriliyor:', url)
    with urllib.request.urlopen(url, timeout=120) as r:
        veri = r.read()
    hedef = os.path.join(KLASOR, 'arac'); os.makedirs(hedef, exist_ok=True)
    ad = 'lego.exe' if os.name == 'nt' else 'lego'
    if uzanti == 'zip':
        with zipfile.ZipFile(io.BytesIO(veri)) as z:
            open(os.path.join(hedef, ad), 'wb').write(z.read(ad))
    else:
        with tarfile.open(fileobj=io.BytesIO(veri), mode='r:gz') as t:
            open(os.path.join(hedef, ad), 'wb').write(t.extractfile(ad).read())
        os.chmod(os.path.join(hedef, ad), 0o755)
    return os.path.join(hedef, ad)


def komut(lego, alan, eposta, yenile):
    taban = [lego, '--accept-tos', '--email', eposta, '--dns', 'cloudflare', '--domains', alan, '--path', KLASOR]
    return taban + (['renew', '--days', '30'] if yenile else ['run'])


def dosyalar(alan):
    d = os.path.join(KLASOR, 'certificates')
    return os.path.join(d, alan + '.crt'), os.path.join(d, alan + '.key')


def calistir(alan, eposta, yenile):
    lego = lego_yolu() or lego_indir()
    env = dict(os.environ, CF_DNS_API_TOKEN=ortam.env_oku('CF_DNS_API_TOKEN') or os.environ.get('CF_DNS_API_TOKEN', ''))
    if not env['CF_DNS_API_TOKEN']:
        raise RuntimeError('CF_DNS_API_TOKEN yok.')
    r = subprocess.run(komut(lego, alan, eposta, yenile), env=env, cwd=KOK)
    return r.returncode == 0


def main(argv):
    yenile = '--yenile' in argv
    eposta = None
    if '--eposta' in argv:
        eposta = argv[argv.index('--eposta') + 1]
    alan = next((a for a in argv if not a.startswith('--') and a != eposta), None)
    alan = alan or (ortam.env_oku('SERTIFIKA_ALANI') or '')
    if not alan:
        print('Alan adi gerekli: python scripts/sertifika_al.py alanadiniz.com'); return 1
    import domain_bagla
    try:
        alan = domain_bagla.alan_temizle(alan)
    except ValueError as e:
        print(e); return 1
    os.makedirs(KLASOR, exist_ok=True)
    eposta = eposta or ortam.env_oku('SERTIFIKA_EPOSTA') or ''
    if not yenile:
        if not eposta:
            eposta = input('E-posta (Let\'s Encrypt sure bitimi uyarisi icin): ').strip()
        if not ortam.env_oku('CF_DNS_API_TOKEN'):
            t = input('Cloudflare API anahtari (Zone:DNS:Edit + Zone:Zone:Read): ').strip()
            if not t:
                print('Iptal.'); return 1
            ortam.env_yaz('CF_DNS_API_TOKEN', t)
    elif not eposta:
        eposta = 'yok@example.com'
    try:
        tamam = calistir(alan, eposta, yenile)
    except Exception as e:
        print('HATA:', e); ortam.hata_kaydet('sertifika', repr(e)); return 1
    sert, anahtar = dosyalar(alan)
    if not (tamam and os.path.isfile(sert) and os.path.isfile(anahtar)):
        print('Sertifika alinamadi. Cloudflare anahtarini, alan adinin Cloudflare\'de "Active" olmasini ve internet baglantisini kontrol et.')
        ortam.hata_kaydet('sertifika', 'Sertifika alinamadi: ' + alan); return 1
    for k, v in (('SERTIFIKA_ALANI', alan), ('SERTIFIKA_EPOSTA', eposta if eposta != 'yok@example.com' else ''),
                 ('SERTIFIKA_DOSYASI', sert), ('SERTIFIKA_ANAHTARI', anahtar)):
        if v:
            ortam.env_yaz(k, v)
    print('OK  Sertifika hazir: %s\nUygulamayi yeniden baslat; https acilir.' % sert)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
