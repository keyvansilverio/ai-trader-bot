#!/usr/bin/env bash
# Rotina consolidada de segurança contínua (AppSec, OWASP API/MASVS, SAST, SCA e IaC)
# Uso: ./scripts/security-audit.sh [--strict]
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STRICT_MODE="${1:-}"

PASS_COUNT=0
FAIL_COUNT=0
SKIP_COUNT=0
SUMMARY_LINES=()

record_pass() {
  local name="$1"
  local detail="${2:-}"
  PASS_COUNT=$((PASS_COUNT + 1))
  SUMMARY_LINES+=("$(printf '[PASS] %-48s %s' "$name" "$detail")")
}

record_fail() {
  local name="$1"
  local detail="${2:-}"
  FAIL_COUNT=$((FAIL_COUNT + 1))
  SUMMARY_LINES+=("$(printf '[FAIL] %-48s %s' "$name" "$detail")")
}

record_skip() {
  local name="$1"
  local reason="${2:-ferramenta não instalada}"
  if [[ "$STRICT_MODE" == "--strict" ]]; then
    FAIL_COUNT=$((FAIL_COUNT + 1))
    SUMMARY_LINES+=("$(printf '[FAIL] %-48s (strict: %s)' "$name" "$reason")")
  else
    SKIP_COUNT=$((SKIP_COUNT + 1))
    SUMMARY_LINES+=("$(printf '[SKIP] %-48s (%s)' "$name" "$reason")")
  fi
}

run_step() {
  local name="$1"
  local workdir="$2"
  shift 2
  echo ""
  echo "========================================================================"
  echo "==> ${name}"
  echo "========================================================================"
  if (cd "$workdir" && "$@"); then
    record_pass "$name"
  else
    record_fail "$name"
  fi
}

resolve_backend_bin() {
  local tool="$1"
  if [[ -x "${ROOT_DIR}/backend/.venv/bin/${tool}" ]]; then
    echo "${ROOT_DIR}/backend/.venv/bin/${tool}"
    return 0
  elif command -v "$tool" >/dev/null 2>&1; then
    command -v "$tool"
    return 0
  fi
  return 1
}

echo "AI Trader Bot — Security Audit & Continuous Verification"
echo "Workspace: ${ROOT_DIR}"

# 1. Backend Lint (ruff)
if RUFF_BIN="$(resolve_backend_bin ruff)"; then
  run_step "Backend Lint (ruff)" "${ROOT_DIR}/backend" \
    "$RUFF_BIN" check app tests
else
  record_skip "Backend Lint (ruff)" "ruff não encontrado"
fi

# 2. Backend SAST (bandit)
if BANDIT_BIN="$(resolve_backend_bin bandit)"; then
  run_step "Backend SAST (bandit -ll)" "${ROOT_DIR}/backend" \
    "$BANDIT_BIN" -r app -ll
else
  record_skip "Backend SAST (bandit -ll)" "instale com backend/.venv/bin/pip install bandit"
fi

# 3. Backend SCA (pip-audit)
if PIP_AUDIT_BIN="$(resolve_backend_bin pip-audit)"; then
  run_step "Backend SCA (pip-audit)" "${ROOT_DIR}/backend" \
    "$PIP_AUDIT_BIN"
else
  record_skip "Backend SCA (pip-audit)" "instale com backend/.venv/bin/pip install pip-audit"
fi

# 4. Backend Security + Full Tests (pytest)
if PYTEST_BIN="$(resolve_backend_bin pytest)"; then
  if [[ -f "${ROOT_DIR}/backend/tests/test_security.py" ]]; then
    run_step "Backend Security Tests (pytest)" "${ROOT_DIR}/backend" \
      "$PYTEST_BIN" -v tests/test_security.py
  else
    record_fail "Backend Security Tests (pytest)" "tests/test_security.py ausente"
  fi
  run_step "Backend Full Test Suite (pytest)" "${ROOT_DIR}/backend" \
    "$PYTEST_BIN" -v
else
  record_skip "Backend Tests (pytest)" "pytest não encontrado"
fi

# 5. Mobile Static Analysis & Tests (Flutter)
if command -v flutter >/dev/null 2>&1; then
  run_step "Mobile Static Analysis (flutter analyze)" "${ROOT_DIR}/android_app" \
    flutter analyze
  run_step "Mobile Unit & Widget Tests (flutter test)" "${ROOT_DIR}/android_app" \
    flutter test
else
  record_skip "Mobile Analysis & Tests (flutter)" "flutter não encontrado"
fi

# 6. Checks Estáticos OWASP MASVS (Android / Dart)
echo ""
echo "========================================================================"
echo "==> OWASP MASVS Static Mobile Checks"
echo "========================================================================"
MANIFEST_MAIN="${ROOT_DIR}/android_app/android/app/src/main/AndroidManifest.xml"
SECURE_STORAGE_FILE="${ROOT_DIR}/android_app/lib/services/secure_storage.dart"
URL_VALIDATOR_FILE="${ROOT_DIR}/android_app/lib/services/url_validator.dart"

if [[ -f "$SECURE_STORAGE_FILE" ]] && grep -q 'FlutterSecureStorage' "$SECURE_STORAGE_FILE"; then
  echo "[OK] MASVS-STORAGE-1: tokens persistidos via FlutterSecureStorage (Android Keystore)"
  record_pass "MASVS-STORAGE-1 (FlutterSecureStorage)"
else
  echo "[ERRO] MASVS-STORAGE-1: FlutterSecureStorage ausente em android_app/lib/services/secure_storage.dart"
  record_fail "MASVS-STORAGE-1 (FlutterSecureStorage)"
fi

if [[ -f "$MANIFEST_MAIN" ]] && grep -q 'android:allowBackup="false"' "$MANIFEST_MAIN"; then
  echo "[OK] MASVS-STORAGE-2: android:allowBackup=\"false\" configurado"
  record_pass "MASVS-STORAGE-2 (Android allowBackup=false)"
else
  echo "[ERRO] MASVS-STORAGE-2: android:allowBackup=\"false\" ausente em src/main/AndroidManifest.xml"
  record_fail "MASVS-STORAGE-2 (Android allowBackup=false)"
fi

if [[ -f "$MANIFEST_MAIN" ]] && ! grep -q 'usesCleartextTraffic="true"' "$MANIFEST_MAIN"; then
  echo "[OK] MASVS-NETWORK-1: cleartext ausente de src/main/AndroidManifest.xml"
  record_pass "MASVS-NETWORK-1 (Android cleartext release)"
else
  echo "[ERRO] MASVS-NETWORK-1: usesCleartextTraffic=\"true\" presente no src/main/AndroidManifest.xml"
  record_fail "MASVS-NETWORK-1 (Android cleartext release)"
fi

if [[ -f "$URL_VALIDATOR_FILE" ]] && grep -q 'validateServerBaseUrl' "$URL_VALIDATOR_FILE" && grep -q 'isReleaseMode' "$URL_VALIDATOR_FILE" && grep -q "scheme != 'https'" "$URL_VALIDATOR_FILE"; then
  echo "[OK] MASVS-NETWORK-1: validateServerBaseUrl exige HTTPS para hosts remotos em release"
  record_pass "MASVS-NETWORK-1 (HTTPS release validator)"
else
  echo "[ERRO] MASVS-NETWORK-1: validateServerBaseUrl não impõe HTTPS em release"
  record_fail "MASVS-NETWORK-1 (HTTPS release validator)"
fi

if grep -rnE '(print|debugPrint)\([^)]*(token|api_token|secret|password|authorization|bearer|api_key)' -i "${ROOT_DIR}/android_app/lib" >/dev/null 2>&1; then
  echo "[ERRO] MASVS-CODE-2: possível vazamento de token/segredo via print/debugPrint em android_app/lib/"
  record_fail "MASVS-CODE-2 (No secret logs in Dart)"
else
  echo "[OK] MASVS-CODE-2: nenhum print/debugPrint com tokens ou segredos em android_app/lib/"
  record_pass "MASVS-CODE-2 (No secret logs in Dart)"
fi

# 7. Git Hygiene Check (Arquivos sensíveis não rastreados)
echo ""
echo "========================================================================"
echo "==> Git Secrets & Sensitive Files Hygiene"
echo "========================================================================"
TRACKED_SENSITIVE="$(git -C "${ROOT_DIR}" ls-files | grep -E '(^|/)\.env$|\.(pem|key|jks|keystore|tfstate|tfstate\.backup)$|terraform\.tfvars$' || true)"
if [[ -z "$TRACKED_SENSITIVE" ]]; then
  echo "[OK] Nenhum arquivo de segredo, chave ou tfstate rastreado pelo Git"
  record_pass "Git Hygiene (No tracked secrets/tfstate)"
else
  echo "[ERRO] Arquivos sensíveis rastreados no Git:"
  echo "$TRACKED_SENSITIVE"
  record_fail "Git Hygiene (No tracked secrets/tfstate)"
fi

# 8. IaC SAST (Checkov)
if command -v checkov >/dev/null 2>&1; then
  run_step "IaC SAST (checkov infra)" "${ROOT_DIR}" \
    checkov -d infra --skip-path terraform.tfvars --compact --quiet
  run_step "CI/CD SAST (checkov .github/workflows)" "${ROOT_DIR}" \
    checkov -d .github/workflows --compact --quiet
else
  record_skip "IaC SAST (checkov)" "checkov não instalado"
fi

# 9. IaC & Misconfig / Vuln / Secret Scan (Trivy)
if command -v trivy >/dev/null 2>&1; then
  run_step "IaC Scan (trivy config infra)" "${ROOT_DIR}" \
    trivy config infra --exit-code 1 --severity HIGH,CRITICAL
  run_step "FS Vuln/Misconfig/Secret Scan (trivy fs)" "${ROOT_DIR}" \
    trivy fs --scanners vuln,misconfig,secret \
      --skip-dirs backend/.venv \
      --skip-dirs android_app/.dart_tool \
      --skip-dirs android_app/build \
      --exit-code 1 --severity HIGH,CRITICAL .
else
  record_skip "IaC & FS Scan (trivy)" "trivy não instalado"
fi

echo ""
echo "========================================================================"
echo "RESUMO DA AUDITORIA DE SEGURANÇA"
echo "========================================================================"
for line in "${SUMMARY_LINES[@]}"; do
  echo "$line"
done
echo "------------------------------------------------------------------------"
echo "PASS: ${PASS_COUNT} | FAIL: ${FAIL_COUNT} | SKIP: ${SKIP_COUNT}"
echo "========================================================================"

if [[ "$FAIL_COUNT" -gt 0 ]]; then
  exit 1
fi
exit 0
