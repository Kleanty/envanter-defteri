#!/usr/bin/env bash
# Envanter - Linux kurulum (Debian / Ubuntu / Raspberry Pi OS). Kendi kullanıcınla çalıştır, sudo ile DEĞİL:
#   bash install/kurulum.sh
# Tekrar çalıştırmak güvenlidir: veri (data/), .env ve şifreler korunur.
# Seçenekler: --sistem-yok  (yalnız uygulamayı kurar; servis/udev/sudo adımlarını atlar)
# NOT: Bu betik Raspberry Pi / Ubuntu'da henüz denenmedi (geliştirme ortamında yalnız --sistem-yok yolu sınandı).
set -uo pipefail
DIZIN="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DIZIN"
SISTEM=1; [ "${1:-}" = "--sistem-yok" ] && SISTEM=0
if [ "$(id -u)" = 0 ] && [ "${ENVANTER_ROOT_IZIN:-}" != 1 ]; then echo "Bunu sudo/root ile çalıştırma; kendi kullanıcınla çalıştır (sudo şifresi gerektiğinde sorulur)."; exit 1; fi
KULLANICI="$(id -un)"

adim() { printf '\n\033[36m>> %s\033[0m\n' "$*"; }
ok()   { printf '   \033[32mOK\033[0m  %s\n' "$*"; }
uy()   { printf '   \033[33m!!\033[0m  %s\n' "$*"; }
dur()  { printf '\n\033[31mKURULUM DURDU: %s\033[0m\nBu ekranın metnini gönder; tekrar çalıştırabilirsin (veri korunur).\n' "$*"; exit 1; }
sor()  { local c; printf '   %s: ' "$1" >&2; read -r c </dev/tty 2>/dev/null || c=""; printf '%s' "$c"; }
env_yaz() { venv/bin/python -I -c 'import sys;sys.path.insert(0,"app");import ortam;ortam.env_yaz(sys.argv[1],sys.argv[2])' "$1" "$2"; }
env_oku() { venv/bin/python -I -c 'import sys;sys.path.insert(0,"app");import ortam;print(ortam.env_oku(sys.argv[1]))' "$1"; }

adim "1/6  Gerekli paketler (python3-venv, libusb)"
if [ "$SISTEM" = 1 ]; then
  EKSIK=()
  python3 -c 'import venv, ensurepip' 2>/dev/null || EKSIK+=(python3-venv)
  ldconfig -p 2>/dev/null | grep -q 'libusb-1.0' || EKSIK+=(libusb-1.0-0)
  command -v pip3 >/dev/null 2>&1 || EKSIK+=(python3-pip)
  if [ "${#EKSIK[@]}" -gt 0 ]; then
    echo "   Kurulacak: ${EKSIK[*]}  (sudo şifresi sorulabilir)"
    sudo apt-get update -qq && sudo apt-get install -y "${EKSIK[@]}" || dur "Paketler kurulamadı (internet var mı?)"
  fi
fi
python3 -c 'import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,13) else 1)' || uy "Python 3.10-3.13 önerilir; sürümün: $(python3 -V)"
ok "Paketler hazır"

adim "2/6  Sanal ortam ve Python paketleri"
[ -x venv/bin/python ] || python3 -m venv venv || dur "Sanal ortam kurulamadı"
venv/bin/pip install --disable-pip-version-check -q -r requirements.txt || dur "Python paketleri kurulamadı (internet var mı?)"
ok "Python paketleri hazır"

adim "3/6  Ayar dosyası (.env), eski yedek ve yönetici şifresi"
[ -f .env ] || { cp .env.example .env && chmod 600 .env && ok ".env oluşturuldu"; }
if [ ! -f data/envanter.db ]; then
  mapfile -t YD < <(venv/bin/python scripts/yedek_bul.py 2>/dev/null || true)
  if [ "${#YD[@]}" -gt 0 ]; then
    echo "   Eski yedek bulundu (veritabanı yok):"
    for i in "${!YD[@]}"; do IFS=$'\t' read -r y t mb <<< "${YD[$i]}"; echo "     $((i+1))) $t  ${mb} MB  ($y)"; done
    V="$(sor 'Geri yüklensin mi? Numara yaz [Enter = hayır, sıfırdan kur]')"
    if [[ "$V" =~ ^[0-9]+$ ]] && [ "$V" -ge 1 ] && [ "$V" -le "${#YD[@]}" ]; then
      IFS=$'\t' read -r y _ <<< "${YD[$((V-1))]}"
      venv/bin/python scripts/geri_yukle.py "$y" && ok "Eski veri geri yüklendi" || uy "Geri yükleme olmadı; sıfırdan devam."
    fi
  fi
fi
VAR=0
if [ -f data/envanter.db ]; then
  [ "$(venv/bin/python -I -c 'import sqlite3;print(sqlite3.connect("data/envanter.db").execute("select count(*) from users").fetchone()[0])' 2>/dev/null || echo 0)" -ge 1 ] && VAR=1
fi
if [ "$VAR" = 1 ]; then ok "Kullanıcılar mevcut (şifrelere dokunulmadı)"
else
  AD="$(sor 'Yönetici kullanıcı adı [yonetici]')"; AD="${AD:-yonetici}"
  while true; do
    read -r -s -p "   Şifre (en az 6 karakter): " S1 </dev/tty; echo; read -r -s -p "   Şifre (tekrar): " S2 </dev/tty; echo
    [ "${#S1}" -ge 6 ] && [ "$S1" = "$S2" ] && break; uy "Şifreler uyuşmadı veya 6 karakterden kısa; tekrar dene."
  done
  ENVANTER_YENI_SIFRE="$S1" venv/bin/python scripts/sifre_ayarla.py "$AD" || dur "Şifre ayarlanamadı"
  ok "Yönetici hazır: $AD"
fi

adim "4/6  Etiket yazıcısı (USB kimliği seçilir)"
if [ -n "$(env_oku ETIKET_USB_ID)" ]; then ok "Seçili yazıcı (.env): $(env_oku ETIKET_USB_ID)"
else
  mapfile -t YZ < <(venv/bin/python scripts/yazicilari_listele.py --satirlar 2>/dev/null || true)
  if [ "${#YZ[@]}" -gt 0 ]; then
    echo "   Takılı USB yazıcılar:"; ONER=""
    for i in "${!YZ[@]}"; do
      echo "     $((i+1))) ${YZ[$i]#*$'\t'}  (USB ${YZ[$i]%%$'\t'*})"
      [ -z "$ONER" ] && echo "${YZ[$i]}" | grep -qiE 'xprinter|xp-|label|etiket|barcode|barkod' && ONER=$((i+1))
    done
    V="$(sor "Etiket yazıcısının numarası [Enter = ${ONER:-şimdilik geç}]")"; V="${V:-$ONER}"
    if [[ "$V" =~ ^[0-9]+$ ]] && [ "$V" -ge 1 ] && [ "$V" -le "${#YZ[@]}" ]; then
      env_yaz ETIKET_USB_ID "${YZ[$((V-1))]%%$'\t'*}"; ok "Etiket yazıcısı seçildi: ${YZ[$((V-1))]#*$'\t'}"
    else uy "Yazıcı seçilmedi (etiket çıkmaz). Sonra: ./envanter yazici"; fi
  else uy "USB yazıcı görünmüyor. Takıp açın, sonra: ./envanter yazici"; fi
fi

adim "5/6  Servis, otomatik başlatma, yedek ve yazıcı izni"
if [ "$SISTEM" = 0 ]; then uy "--sistem-yok: atlandı. Elle çalıştırmak için: venv/bin/python scripts/calistir.py"
else
  PORT="$(env_oku DINLE_PORT)"; PORT="${PORT:-8000}"
  TMP="$(mktemp -d)"
  sed -e "s|KULLANICI|$KULLANICI|g" -e "s|DIZIN|$DIZIN|g" install/envanter.service.example > "$TMP/envanter.service"
  sed -e "s|KULLANICI|$KULLANICI|g" -e "s|DIZIN|$DIZIN|g" install/envanter-yedek.service.example > "$TMP/envanter-yedek.service"
  cp install/envanter-yedek.timer.example "$TMP/envanter-yedek.timer"
  sed -e "s|KULLANICI|$KULLANICI|g" -e "s|DIZIN|$DIZIN|g" install/envanter-usb.service.example > "$TMP/envanter-usb.service"
  EID="$(env_oku ETIKET_USB_ID | tr 'A-F' 'a-f')"
  : > "$TMP/99-envanter-etiket.rules"
  cat install/99-etiket.rules >> "$TMP/99-envanter-etiket.rules"
  if [[ "$EID" =~ ^[0-9a-f]{4}:[0-9a-f]{4}$ ]]; then
    printf 'SUBSYSTEM=="usb", ATTR{idVendor}=="%s", ATTR{idProduct}=="%s", GROUP="lp", MODE="0660"\n' "${EID%%:*}" "${EID##*:}" >> "$TMP/99-envanter-etiket.rules"
  fi
  echo "   Yönetici izni gerekir (sudo şifresi bir kez sorulur)."
  if sudo bash -c "
      set -e
      cp '$TMP/envanter.service' '$TMP/envanter-yedek.service' '$TMP/envanter-yedek.timer' '$TMP/envanter-usb.service' /etc/systemd/system/
      cp '$DIZIN/install/99-envanter-usb-yedek.rules' /etc/udev/rules.d/
      cp '$TMP/99-envanter-etiket.rules' /etc/udev/rules.d/
      usermod -aG lp '$KULLANICI' || true
      udevadm control --reload-rules; udevadm trigger
      systemctl daemon-reload
      systemctl enable --now envanter.service envanter-yedek.timer
      systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target >/dev/null 2>&1 || true
      (command -v ufw >/dev/null 2>&1 && ufw status | grep -q 'Status: active' && ufw allow $PORT/tcp >/dev/null) || true
      timedatectl set-ntp true >/dev/null 2>&1 || true
    "; then ok "Servis kuruldu: bilgisayar açılınca Envanter kendiliğinden başlar; her gece 02:00 yedek; uyku kapalı"
  else uy "Sistem adımı tamamlanamadı. Elle: sudo cp $TMP/envanter*.service $TMP/envanter-yedek.timer /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now envanter.service envanter-yedek.timer"; fi
fi

adim "6/6  Kontrol"
if [ "$SISTEM" = 1 ]; then
  PORT="$(env_oku DINLE_PORT)"; PORT="${PORT:-8000}"; OK=0
  for _ in $(seq 1 30); do
    [ "$(curl -s -m 2 "http://127.0.0.1:$PORT/saglik" 2>/dev/null)" = "ok" ] && { OK=1; break; }; sleep 0.5
  done
  [ "$OK" = 1 ] && ok "Çalışıyor: http://127.0.0.1:$PORT" || uy "Uygulama henüz açılmadı. Kayıt: ./envanter log"
  IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
  [ -n "$IP" ] && echo "   Telefondan: http://$IP:$PORT  (aynı Wi-Fi). QR için bu adresi uygulamada Ayarlar sayfasına da yaz (sabit IP öner)."
fi
chmod +x envanter 2>/dev/null || true
printf '\n\033[32mKURULUM TAMAM.\033[0m Günlük kullanım: ./envanter\n'
