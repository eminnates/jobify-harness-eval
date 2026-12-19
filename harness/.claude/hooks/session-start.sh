#!/usr/bin/env bash
# Claude Code SessionStart hook'u (yeni session'da bir kez).
# Hızlı ve salt okunur kontroller; çıktı Claude'un bağlamına eklenir. Asla engellemez (her zaman exit 0).
# Secret DEĞERİ yazdırılmaz; yalnız dosya adı ve sayı.
set -u

EXPECTED_ACC="123456789012"
export AWS_PROFILE="${AWS_PROFILE:-jobify}"
export AWS_REGION="${AWS_REGION:-eu-north-1}"
cd "${CLAUDE_PROJECT_DIR:-$(pwd)}" 2>/dev/null || exit 0

issues=0
out=()
add()  { out+=("$1"); }
flag() { out+=("$1"); issues=$((issues+1)); }

# --- git
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  br=$(git branch --show-current 2>/dev/null); br=${br:-"(detached)"}
  dirty=$(git status --porcelain 2>/dev/null | wc -l | tr -d ' ')
  line="git: $br"
  [ "$dirty" != "0" ] && line+=" · $dirty değişmiş/izlenmeyen dosya"
  case "$br" in
    main|master) flag "$line · UYARI: korumalı branch, iş develop'ta yapılmalı" ;;
    *)           add "$line" ;;
  esac
else
  add "git: repo değil"
fi

# --- AWS kimliği (5 sn)
if command -v aws >/dev/null 2>&1; then
  if acc=$(timeout 5 aws sts get-caller-identity --query Account --output text 2>/tmp/.jobify-sts.$$); then
    if [ "$acc" = "$EXPECTED_ACC" ]; then add "aws: OK · hesap $acc (profil $AWS_PROFILE, $AWS_REGION)"
    else flag "aws: FAIL · beklenmeyen hesap $acc (beklenen $EXPECTED_ACC)"; fi
  else
    rc=$?
    err=$(cat /tmp/.jobify-sts.$$ 2>/dev/null)
    if [ "$rc" = "124" ]; then why="zaman aşımı (ağ?)"
    elif echo "$err" | grep -qiE 'expired|ExpiredToken'; then why="kimlik süresi dolmuş"
    elif echo "$err" | grep -qiE 'could not be found|Unable to locate credentials|profile'; then why="kimlik/profil bulunamadı"
    else why="erişilemedi"; fi
    flag "aws: FAIL · $why; AWS'ye dokunan işlerden önce kullanıcıya sor"
  fi
  rm -f /tmp/.jobify-sts.$$
else
  add "aws: CLI kurulu değil"
fi

# --- repoda takip edilen secret (yalnız git'in izlediği dosyalar)
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  bad_names=$(git ls-files 2>/dev/null | grep -E '(^|/)\.env($|\.)|\.pem$|\.key$|(^|/)id_(rsa|ed25519)$|(^|/)credentials$|\.tfstate(\.|$)' \
              | grep -vE '\.env\.example$' | head -3 | paste -sd ', ' -)
  bad_content=$(git grep -lIE 'AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|-----BEGIN ([A-Z]+ )?PRIVATE KEY-----|aws_secret_access_key *=' \
                -- . ':!.claude/hooks/session-start.sh' 2>/dev/null | head -3 | paste -sd ', ' -)
  if [ -z "$bad_names$bad_content" ]; then add "secret: izlenen dosyalarda bulunmadı"
  else
    [ -n "$bad_names" ]   && flag "secret: UYARI · izlenen hassas dosya: $bad_names"
    [ -n "$bad_content" ] && flag "secret: UYARI · anahtara benzeyen içerik: $bad_content (değeri okuma/yazdırma)"
  fi
fi

# --- Docker (yalnız build/push için gerekli)
if command -v docker >/dev/null 2>&1; then
  if timeout 2 docker info >/dev/null 2>&1; then add "docker: çalışıyor"
  else add "docker: çalışmıyor (image build/push gerekirse: sudo systemctl start docker)"; fi
fi

# --- çıktı (en fazla 8 satır)
echo "[jobify oturum başı kontrolü]"
printf '%s\n' "${out[@]:0:6}"
if [ "$issues" -gt 0 ]; then
  echo "Yukarıda FAIL/UYARI var: işe başlamadan kullanıcıya kısaca bildir."
fi
exit 0
