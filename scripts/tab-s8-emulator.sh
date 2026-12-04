#!/usr/bin/env bash
# Gerencia o AVD ARM64 do Samsung Galaxy Tab S8+ (2800x1752) e executa o app Flutter.
# Uso: ./scripts/tab-s8-emulator.sh <create|launch|run|local|all>
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AVD_NAME="AITrader_Tab_S8_Plus"
SYSTEM_IMAGE="system-images;android-36-ext18;google_apis;arm64-v8a"
DEFAULT_API_BASE_URL="https://ai-trader-129-80-126-10.sslip.io"
AVD_DIR="${HOME}/.android/avd/${AVD_NAME}.avd"
CONFIG_INI="${AVD_DIR}/config.ini"

SDK_ROOT="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-${HOME}/Library/Android/sdk}}"

resolve_sdk_bin() {
  local tool="$1"
  local candidate
  for candidate in \
    "${SDK_ROOT}/cmdline-tools/latest/bin/${tool}" \
    "${SDK_ROOT}/platform-tools/${tool}" \
    "${SDK_ROOT}/emulator/${tool}" \
    "${SDK_ROOT}"/cmdline-tools/*/bin/"${tool}"; do
    if [[ -x "$candidate" ]]; then
      echo "$candidate"
      return 0
    fi
  done
  if command -v "$tool" >/dev/null 2>&1; then
    command -v "$tool"
    return 0
  fi
  echo "Erro: ferramenta Android SDK '${tool}' não encontrada em ${SDK_ROOT}." >&2
  return 1
}

require_cmd() {
  local cmd="$1"
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Erro: comando '${cmd}' não encontrado no PATH." >&2
    exit 1
  fi
}

upsert_ini_key() {
  local file="$1"
  local key="$2"
  local value="$3"
  local tmp_file
  tmp_file="$(mktemp)"
  awk -v k="$key" -v v="$value" '
    BEGIN { found = 0 }
    index($0, k "=") == 1 {
      if (!found) {
        print k "=" v
        found = 1
      }
      next
    }
    { print }
    END {
      if (!found) {
        print k "=" v
      }
    }
  ' "$file" > "$tmp_file"
  mv "$tmp_file" "$file"
}

find_tablet_device() {
  local avdmanager_bin="$1"
  local devices_output
  devices_output="$("$avdmanager_bin" list device)"

  local candidate
  for candidate in "pixel_tablet" "medium_tablet" "small_tablet"; do
    if grep -q "\"${candidate}\"" <<<"$devices_output"; then
      echo "$candidate"
      return 0
    fi
  done

  echo "Erro: nenhum perfil de tablet conhecido encontrado em 'avdmanager list device'." >&2
  return 1
}

detect_booted_emulator() {
  local adb_bin="$1"
  local serial avd_found
  while IFS= read -r serial; do
    [[ -z "$serial" ]] && continue
    avd_found="$("$adb_bin" -s "$serial" emu avd name 2>/dev/null | head -n 1 | tr -d '\r' || true)"
    if [[ "$avd_found" == "$AVD_NAME" ]]; then
      echo "$serial"
      return 0
    fi
  done < <("$adb_bin" devices | awk '/^emulator-[0-9]+[[:space:]]+device$/ { print $1 }')

  # Fallback: retorna o primeiro emulador ativo caso emu avd name não responda
  "$adb_bin" devices | awk '/^emulator-[0-9]+[[:space:]]+device$/ { print $1; exit }'
}

resolve_api_base_url() {
  if [[ -n "${API_BASE_URL:-}" ]]; then
    echo "$API_BASE_URL"
    return 0
  fi

  local oci_file="${ROOT_DIR}/.oci-connection.local"
  if [[ -f "$oci_file" ]]; then
    local line val
    line="$(grep -E '^API_BASE_URL=' "$oci_file" | tail -n 1 || true)"
    if [[ -n "$line" ]]; then
      val="${line#API_BASE_URL=}"
      val="${val%\"}"
      val="${val#\"}"
      val="${val%\'}"
      val="${val#\'}"
      if [[ -n "$val" ]]; then
        echo "$val"
        return 0
      fi
    fi
  fi

  echo "$DEFAULT_API_BASE_URL"
}

cmd_create() {
  local avdmanager_bin sdkmanager_bin tablet_device system_img_dir
  avdmanager_bin="$(resolve_sdk_bin avdmanager)"
  sdkmanager_bin="$(resolve_sdk_bin sdkmanager)"

  system_img_dir="${SDK_ROOT}/system-images/android-36-ext18/google_apis/arm64-v8a"
  if [[ ! -d "$system_img_dir" ]]; then
    echo "==> Baixando imagem de sistema ${SYSTEM_IMAGE}..."
    yes | "$sdkmanager_bin" "$SYSTEM_IMAGE" >/dev/null
  else
    echo "==> Imagem de sistema já instalada: ${SYSTEM_IMAGE}"
  fi

  tablet_device="$(find_tablet_device "$avdmanager_bin")"
  echo "==> Criando/atualizando AVD ${AVD_NAME} (perfil base: ${tablet_device})..."
  printf 'no\n' | "$avdmanager_bin" create avd \
    -n "$AVD_NAME" \
    -k "$SYSTEM_IMAGE" \
    -d "$tablet_device" \
    --force >/dev/null

  if [[ ! -f "$CONFIG_INI" ]]; then
    echo "Erro: config.ini não encontrado em ${CONFIG_INI}." >&2
    exit 1
  fi

  upsert_ini_key "$CONFIG_INI" "hw.lcd.width" "2800"
  upsert_ini_key "$CONFIG_INI" "hw.lcd.height" "1752"
  upsert_ini_key "$CONFIG_INI" "hw.lcd.density" "340"
  upsert_ini_key "$CONFIG_INI" "hw.initialOrientation" "landscape"
  upsert_ini_key "$CONFIG_INI" "hw.ramSize" "4096"
  upsert_ini_key "$CONFIG_INI" "hw.keyboard" "yes"
  upsert_ini_key "$CONFIG_INI" "hw.gpu.enabled" "yes"
  upsert_ini_key "$CONFIG_INI" "hw.gpu.mode" "host"
  upsert_ini_key "$CONFIG_INI" "avd.ini.displayname" "AI Trader Tab S8+"

  echo "==> AVD ${AVD_NAME} configurado em ${CONFIG_INI} (2800x1752 @ 340dpi, landscape, 4096MB RAM)."
}

cmd_launch() {
  require_cmd flutter
  local adb_bin serial boot_completed elapsed
  adb_bin="$(resolve_sdk_bin adb)"

  serial="$(detect_booted_emulator "$adb_bin" || true)"
  if [[ -z "$serial" ]]; then
    echo "==> Iniciando emulador ${AVD_NAME}..."
    flutter emulators --launch "$AVD_NAME"
  else
    echo "==> Emulador ${AVD_NAME} já ativo em ${serial}."
  fi

  echo "==> Aguardando dispositivo ADB..."
  "$adb_bin" wait-for-device

  elapsed=0
  while [[ -z "$serial" ]] && [[ "$elapsed" -lt 120 ]]; do
    serial="$(detect_booted_emulator "$adb_bin" || true)"
    if [[ -n "$serial" ]]; then
      break
    fi
    sleep 2
    elapsed=$((elapsed + 2))
  done

  if [[ -z "$serial" ]]; then
    echo "Erro: nenhum serial emulator-55xx detectado após wait-for-device." >&2
    exit 1
  fi

  echo "==> Aguardando boot completo do Android em ${serial}..."
  elapsed=0
  while [[ "$elapsed" -lt 180 ]]; do
    boot_completed="$("$adb_bin" -s "$serial" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r' || true)"
    if [[ "$boot_completed" == "1" ]] && "$adb_bin" -s "$serial" shell pm path android >/dev/null 2>&1; then
      echo "==> Emulador pronto: ${serial}"
      echo "${serial}"
      return 0
    fi
    sleep 2
    elapsed=$((elapsed + 2))
  done

  echo "Erro: tempo esgotado aguardando sys.boot_completed=1 em ${serial}." >&2
  exit 1
}

cmd_run() {
  require_cmd flutter
  local adb_bin serial api_url
  adb_bin="$(resolve_sdk_bin adb)"
  serial="$(detect_booted_emulator "$adb_bin" || true)"
  if [[ -z "$serial" ]]; then
    echo "Erro: nenhum emulador ativo encontrado. Execute './scripts/tab-s8-emulator.sh launch' antes." >&2
    exit 1
  fi

  api_url="$(resolve_api_base_url)"
  echo "==> Executando app Flutter em ${serial} (API_BASE_URL=${api_url})..."
  cd "${ROOT_DIR}/android_app"
  flutter run -d "$serial" --dart-define="API_BASE_URL=${api_url}"
}

cmd_local() {
  require_cmd flutter
  local adb_bin serial
  adb_bin="$(resolve_sdk_bin adb)"
  serial="$(detect_booted_emulator "$adb_bin" || true)"
  if [[ -z "$serial" ]]; then
    echo "Erro: nenhum emulador ativo encontrado. Execute './scripts/tab-s8-emulator.sh launch' antes." >&2
    exit 1
  fi

  echo "==> Configurando adb reverse tcp:8000 tcp:8000 em ${serial}..."
  "$adb_bin" -s "$serial" reverse tcp:8000 tcp:8000
  echo "==> Executando app Flutter em ${serial} (API_BASE_URL=http://127.0.0.1:8000)..."
  cd "${ROOT_DIR}/android_app"
  flutter run -d "$serial" --dart-define="API_BASE_URL=http://127.0.0.1:8000"
}

usage() {
  cat <<'EOF'
Uso: ./scripts/tab-s8-emulator.sh <subcomando>

Subcomandos:
  create   Cria/atualiza o AVD AITrader_Tab_S8_Plus (2800x1752, 340dpi, landscape)
  launch   Inicia o emulador, aguarda boot completo e imprime o serial (emulator-55xx)
  run      Executa o app Flutter no emulador usando API_BASE_URL (env/.oci-connection.local/OCI padrão)
  local    Configura adb reverse tcp:8000 tcp:8000 e executa o app apontando para http://127.0.0.1:8000
  all      Executa create + launch + run em sequência
EOF
}

main() {
  local subcommand="${1:-}"
  case "$subcommand" in
    create)
      cmd_create
      ;;
    launch)
      cmd_launch
      ;;
    run)
      cmd_run
      ;;
    local)
      cmd_local
      ;;
    all)
      cmd_create
      cmd_launch
      cmd_run
      ;;
    *)
      usage
      exit 1
      ;;
  esac
}

main "$@"
