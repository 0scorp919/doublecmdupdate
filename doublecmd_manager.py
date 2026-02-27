# -*- coding: utf-8 -*-
"""
Double Commander Portable Manager (v1.5)
Author: Oleksii Rovnianskyi / Autonomous Capsule

CHANGELOG:
    v1.5 — cleanup_old_backups(): замінено нестандартну логіку на ISO-week алгоритм
           7+4 тижні (стандарт капсули). Версія оновлена до 1.5.
    v1.4 — Підготовка до публікації на GitHub:
           - CAPSULE_ROOT auto-detect від SCRIPT_DIR (замінено хардкод USER_ROOT)
           - __version__ = "1.4" + get_manager_hash() (SHA256 self-check)
           - _rotate_log_if_needed() — якщо активний лог > 50 MB → part-файл
           - cleanup_old_logs() — захист поточного дня (today_str перевірка)
           - max_size_mb змінено з 10.0 на 50.0 (стандарт капсули)
           - USER_ROOT збережено як str(CAPSULE_ROOT) для зворотної сумісності
    v1.3 — Vaultwarden-стек приведено до стандарту chromeupdate v9.4.11:
           - bw status (JSON) як єдина точка прийняття рішення
             (unauthenticated → login, locked → unlock, unlocked → unlock --raw)
           - _bw_do_unlock() з retry (до 3 спроб) + детекція crypto-помилок
           - _bw_do_login() з retry (до 3 спроб), TOTP через input()
           - _bw_clear_data() — видалення data.json перед login (фікс RC=1)
           - _read_clipboard() — PowerShell Get-Clipboard як основний метод (UAC-safe)
           - bw sync --session після login/unlock (фікс "Not found" при lastSync: null)
           - Пароль через --passwordenv BW_MASTER_PASS (безпечно, спецсимволи)
           - Запис у Vaultwarden: CAPSULE_DC_BACKUP_PASSWORD
    v1.2 — Додано підтримку Vaultwarden для паролів резервних копій:
           - Режим 1: Прямий пароль через DC_BACKUP_PASSWORD
           - Режим 2: Безпечний через Vaultwarden (BW_HOST, BW_EMAIL, BW_METHOD, BW_ITEM_NAME)
           - Інтерактивний ввід майстер-пароля через getpass
           - Автоматичний bw lock після використання
    v1.1 — Стандартизація: draw_progress(), прогрес-бар при завантаженні
           уніфіковано з іншими менеджерами капсули.
    v1.0 — Початкова версія.
"""
import os, sys, subprocess, time, datetime, logging, glob, shutil, re, zipfile, getpass, hashlib
import xml.etree.ElementTree as ET
import msvcrt
import ctypes
import json

__version__ = "1.5"

# --- КОНФІГУРАЦІЯ (портативна: auto-detect від SCRIPT_DIR) ---
SCRIPT_DIR   = os.path.dirname(os.path.abspath(__file__))
CAPSULE_ROOT = os.path.dirname(os.path.dirname(SCRIPT_DIR))  # doublecmdupdate/ → devops/ → CAPSULE_ROOT
USER_ROOT    = str(CAPSULE_ROOT)  # зворотна сумісність з Vaultwarden-стеком
DC_DIR       = os.path.join(CAPSULE_ROOT, "apps", "doublecmd")
DC_EXE       = os.path.join(DC_DIR, "doublecmd.exe")
DC_SETTINGS  = os.path.join(DC_DIR, "settings")
LOG_DIR      = os.path.join(CAPSULE_ROOT, "logs", "doublecmdlog")
BACKUP_DIR   = os.path.join(CAPSULE_ROOT, "backups", "doublecmd")
DOWNLOADS_DIR= os.path.join(CAPSULE_ROOT, "downloads")
PWSH_EXE     = os.path.join(CAPSULE_ROOT, "apps", "pwsh", "pwsh.exe")
VSCODE_EXE   = os.path.join(CAPSULE_ROOT, "apps", "vscode", "Code.exe")
ZIP_EXE      = os.path.join(CAPSULE_ROOT, "apps", "7zip", "7za.exe")
BW_EXE       = os.path.join(CAPSULE_ROOT, "apps", "bin", "bw.exe")
ENV_FILE     = os.path.join(SCRIPT_DIR, ".env")
GITHUB_REPO  = "doublecmd/doublecmd"
ASSET_PATTERN= r"doublecmd-[\d\.]+\.x86_64-win64\.zip"
START_TIME   = time.time()

os.system('')
class Colors:
    HEADER = '\033[95m'; BLUE = '\033[94m'; CYAN = '\033[96m'
    GREEN  = '\033[92m'; YELLOW= '\033[93m'; RED  = '\033[91m'
    RESET  = '\033[0m';  BOLD  = '\033[1m'

def cprint(msg, color=Colors.RESET, end="\n"):
    sys.stdout.write(color + msg + Colors.RESET + end)
    sys.stdout.flush()

def get_manager_hash() -> str:
    """Return first 12 chars of SHA256 of this script file. UA: SHA256 self-check цілісності."""
    try:
        with open(os.path.abspath(__file__), "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()[:12]
    except Exception:
        return "????????????"

def ensure_dependencies() -> None:
    """Self-healing: auto-install missing pip packages. UA: Авто-встановлення залежностей."""
    required = {"requests": "requests", "packaging": "packaging"}
    missing = []
    for imp, pkg in required.items():
        try:
            __import__(imp)
        except ImportError:
            missing.append(pkg)
    if missing:
        cprint(f"[SETUP] Встановлення залежностей: {', '.join(missing)}...", Colors.YELLOW)
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install"] + missing,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )

ensure_dependencies()

from packaging import version  # type: ignore
import requests                # type: ignore

if not os.path.exists(LOG_DIR): os.makedirs(LOG_DIR)
LOG_FILE = os.path.join(LOG_DIR, f"doublecmd_log_{datetime.date.today()}.log")
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[logging.FileHandler(LOG_FILE, encoding='utf-8')]
)

def log(msg, color=Colors.RESET, console=True):
    logging.info(msg)
    if console: cprint(msg, color)

def draw_progress(label: str, percent: int, width: int = 20) -> None:
    """Draw ASCII progress bar. UA: Малює прогрес-бар."""
    bars = int(percent / (100 / width))
    bar = '=' * bars + '.' * (width - bars)
    sys.stdout.write(f"\r{Colors.YELLOW}{label}: [{bar}] {percent}%{Colors.RESET}")
    sys.stdout.flush()

# --- УТИЛІТИ ---

def _read_clipboard() -> str:
    """Read text from Windows clipboard. Three fallback methods (UAC-safe order):
    1. PowerShell Get-Clipboard — PRIMARY. Uses WinRT/COM API, bypasses UIPI.
       Works correctly in elevated (UAC) context reading non-elevated clipboard.
    2. Win32 GlobalSize + string_at + UTF-16LE — fallback if PowerShell unavailable.
    3. Win32 wstring_at — last resort fallback.
    UA: Читає текст з буфера обміну Windows. Три методи з fallback (UAC-безпечний порядок).
        Метод 1 (PowerShell) — основний: WinRT/COM API обходить UIPI між elevated/non-elevated.
        Повертає рядок без trailing null/CR/LF."""

    # Метод 1: PowerShell Get-Clipboard (ОСНОВНИЙ — обходить UIPI в UAC-контексті)
    try:
        pwsh = PWSH_EXE if os.path.exists(PWSH_EXE) else "powershell"
        ps_result = subprocess.run(
            [pwsh, "-NoProfile", "-NonInteractive", "-Command",
             "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; Get-Clipboard"],
            capture_output=True, timeout=5
        )
        if ps_result.returncode == 0 and ps_result.stdout:
            text = ps_result.stdout.decode('utf-8', errors='replace').rstrip('\r\n')
            if text:
                return text
    except Exception:
        pass

    # Метод 2: Win32 GlobalSize + string_at + UTF-16LE (fallback)
    try:
        if ctypes.windll.user32.OpenClipboard(0):  # type: ignore[attr-defined]
            try:
                h = ctypes.windll.user32.GetClipboardData(13)  # CF_UNICODETEXT
                if h:
                    ptr = ctypes.windll.kernel32.GlobalLock(h)  # type: ignore[attr-defined]
                    if ptr:
                        try:
                            size = ctypes.windll.kernel32.GlobalSize(h)  # type: ignore[attr-defined]
                            if size and size >= 2:
                                raw = ctypes.string_at(ptr, size)
                                text = raw.decode('utf-16-le', errors='ignore').rstrip('\x00\r\n')
                                if text:
                                    return text
                            # Метод 3: wstring_at як останній fallback
                            text = ctypes.wstring_at(ptr).rstrip('\r\n')
                            if text:
                                return text
                        finally:
                            ctypes.windll.kernel32.GlobalUnlock(h)  # type: ignore[attr-defined]
            finally:
                ctypes.windll.user32.CloseClipboard()  # type: ignore[attr-defined]
    except Exception:
        pass

    return ""


def _getpass_win(prompt: str = "Password: ") -> str:
    """Secure password input with Ctrl+V (paste) support on Windows CMD.
    Shows '*' for each character. Supports Backspace and Ctrl+V.
    UA: Захищений ввід пароля з підтримкою Ctrl+V (вставка) у Windows CMD.
        Показує '*' для кожного символу. Підтримує Backspace та Ctrl+V."""
    sys.stdout.write(prompt)
    sys.stdout.flush()

    chars: list[str] = []
    while True:
        ch = msvcrt.getwch()

        if ch in ('\r', '\n'):
            sys.stdout.write('\n')
            sys.stdout.flush()
            break

        if ch == '\x08':
            if chars:
                chars.pop()
                sys.stdout.write('\b \b')
                sys.stdout.flush()
            continue

        # Ctrl+V (0x16) — вставка через _read_clipboard() (UAC-safe, PowerShell-first)
        if ch == '\x16':
            pasted = _read_clipboard()
            if pasted:
                for pc in pasted:
                    if pc.isprintable():
                        chars.append(pc)
                        sys.stdout.write('*')
                sys.stdout.flush()
            continue

        if ch == '\x03':
            sys.stdout.write('\n')
            sys.stdout.flush()
            return ''

        if ch.isprintable():
            chars.append(ch)
            sys.stdout.write('*')
            sys.stdout.flush()

    return ''.join(chars)

def _parse_env_file() -> dict[str, str]:
    """Parse .env file into dict, skip comments/empty. UA: Парсить .env у словник, пропускає коментарі."""
    if not os.path.exists(ENV_FILE):
        return {}
    env_vars = {}
    try:
        with open(ENV_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    if "=" in line:
                        key, value = line.split("=", 1)
                        env_vars[key.strip()] = value.strip()
    except Exception as e:
        log(f"⚠️ Помилка читання .env: {e}", Colors.YELLOW)
    return env_vars

# Ключові слова crypto-помилки bw unlock (пошкоджений стан після bw lock)
_BW_CRYPTO_ERROR_KEYWORDS = ("key is not", "expected type", "decrypt", "mac failed", "invalid key")


def _is_crypto_error(err_text: str) -> bool:
    """Detect bw unlock crypto errors (corrupted state after bw lock).
    UA: Детектує crypto-помилки bw unlock — ознака пошкодженого стану після bw lock."""
    low = err_text.lower()
    return any(kw in low for kw in _BW_CRYPTO_ERROR_KEYWORDS)


def _bw_get_status(bw_exe: str, env: dict) -> str:
    """Return bw vault status: 'unauthenticated' | 'locked' | 'unlocked'.
    UA: Повертає статус сховища через bw status (JSON). Fallback: 'unauthenticated'."""
    try:
        result = subprocess.run(
            [bw_exe, "status"],
            capture_output=True, text=True, env=env, timeout=10
        )
        data = json.loads(result.stdout.strip())
        return data.get("status", "unauthenticated")
    except Exception:
        return "unauthenticated"


def _bw_clear_data(env: dict, bw_exe: str, bw_host: str) -> None:
    """Delete .bw_data/data.json to fully reset corrupted bw state, then re-configure server.
    UA: Видаляє .bw_data/data.json для повного скидання пошкодженого стану bw."""
    bw_data_dir = env.get("BITWARDENCLI_APPDATA_DIR", "")
    if bw_data_dir:
        data_json = os.path.join(bw_data_dir, "data.json")
        if os.path.exists(data_json):
            try:
                os.remove(data_json)
                log("   🗑️ .bw_data/data.json видалено (скидання пошкодженого стану)", Colors.YELLOW)
            except Exception as e:
                log(f"   ⚠️ Не вдалося видалити data.json: {e}", Colors.YELLOW)
    subprocess.run(
        [bw_exe, "config", "server", bw_host],
        capture_output=True, env=env, timeout=15
    )


def _bw_do_unlock(
    bw_exe: str, env: dict, master_password: str, max_attempts: int = 3
) -> tuple[str | None, bool]:
    """Unlock locked vault with master password. Up to max_attempts retries on wrong password.
    Returns: (session_token | None, needs_relogin: bool)
      needs_relogin=True  → crypto error detected, caller must do logout → login with 2FA
      needs_relogin=False → wrong password (retries exhausted) or success
    UA: Розблоковує заблокований vault майстер-паролем. До max_attempts спроб при помилці."""
    for attempt in range(1, max_attempts + 1):
        if attempt > 1:
            cprint(f"   ⚠️ Невірний пароль. Спроба {attempt}/{max_attempts}:", Colors.YELLOW)
            master_password = _getpass_win("   Майстер-пароль Vaultwarden (Ctrl+V): ")
            if not master_password:
                log("⚠️ Майстер-пароль не введено. Пропускаємо Vaultwarden.", Colors.YELLOW)
                return None, False

        unlock_env = env.copy()
        unlock_env["BW_MASTER_PASS"] = master_password
        unlock_result = subprocess.run(
            [bw_exe, "unlock", "--passwordenv", "BW_MASTER_PASS", "--raw"],
            capture_output=True, text=True, env=unlock_env, timeout=15
        )
        if unlock_result.returncode == 0:
            token = unlock_result.stdout.strip()
            if token:
                log("   ✅ Vault розблоковано", Colors.GREEN)
                return token, False

        err = (unlock_result.stderr.strip() or unlock_result.stdout.strip())

        if _is_crypto_error(err):
            log(f"   ⚠️ Crypto-помилка unlock: {err}", Colors.YELLOW)
            log("   🔄 Стан vault пошкоджено після bw lock. Виконую logout → login...", Colors.CYAN)
            return None, True  # needs_relogin

        log(f"   ❌ Помилка unlock (спроба {attempt}): {err}", Colors.RED)

    log(f"❌ Vaultwarden: вичерпано {max_attempts} спроби unlock.", Colors.RED)
    return None, False


def _bw_do_login(
    bw_exe: str, env: dict,
    bw_email: str, master_password: str, bw_method: str,
    max_attempts: int = 3
) -> str | None:
    """Full login with email + master password + 2FA. Up to max_attempts retries.
    TOTP is requested immediately before bw login to avoid expiry (30s window).
    UA: Повний логін: email + майстер-пароль + 2FA. До max_attempts спроб при помилці."""
    method_name = "Authenticator App (TOTP)" if bw_method == "0" else "Email"
    cprint(f"   🔑 Автентифікація (2FA метод: {method_name})...", Colors.CYAN)

    for attempt in range(1, max_attempts + 1):
        if attempt > 1:
            cprint(f"   ⚠️ Невірний пароль або TOTP. Спроба {attempt}/{max_attempts}:", Colors.YELLOW)

        if not master_password or attempt > 1:
            master_password = _getpass_win("   Майстер-пароль Vaultwarden (Ctrl+V): ")
            if not master_password:
                log("⚠️ Майстер-пароль не введено. Пропускаємо Vaultwarden.", Colors.YELLOW)
                return None

        login_env = env.copy()
        login_env["BW_MASTER_PASS"] = master_password

        if bw_method == "1":
            cprint("   📧 Надсилання 2FA коду на email...", Colors.CYAN)
            subprocess.run(
                [bw_exe, "login", bw_email,
                 "--passwordenv", "BW_MASTER_PASS",
                 "--method", "1", "--code", "000000", "--raw"],
                capture_output=True, text=True, env=login_env, timeout=15
            )
            sys.stdout.write("   2FA код з email: ")
            sys.stdout.flush()
            totp_code = input().strip()
        else:
            sys.stdout.write("   TOTP код (Authenticator App): ")
            sys.stdout.flush()
            totp_code = input().strip()

        if not totp_code:
            log("⚠️ 2FA код не введено. Пропускаємо Vaultwarden.", Colors.YELLOW)
            return None

        login_result = subprocess.run(
            [bw_exe, "login", bw_email,
             "--passwordenv", "BW_MASTER_PASS",
             "--method", bw_method, "--code", totp_code, "--raw"],
            capture_output=True, text=True, env=login_env, timeout=30
        )

        if login_result.returncode == 0:
            token = login_result.stdout.strip()
            if token:
                log("   ✅ Успішний вхід", Colors.GREEN)
                return token
            else:
                log("   ⚠️ RC=0 але токен порожній!", Colors.YELLOW)

        err = (login_result.stderr.strip() or login_result.stdout.strip())
        log(f"   ❌ Помилка login (спроба {attempt}): {err}", Colors.RED)

    log(f"❌ Vaultwarden: вичерпано {max_attempts} спроби login.", Colors.RED)
    return None


def _get_password_from_vaultwarden(
    bw_host: str, bw_email: str, bw_method: str, item_name: str
) -> str | None:
    """Fetch backup password from Vaultwarden via bw.exe.
    Flow (via bw status):
      unauthenticated → login (email + password + 2FA, 3 attempts)
      locked          → unlock (master password only, 3 attempts, NO 2FA)
      unlocked        → unlock --raw (get fresh session token)
    UA: Отримує пароль резервної копії з Vaultwarden через bw.exe.
        Рішення приймається на основі bw status (JSON)."""

    if not os.path.exists(BW_EXE):
        log(f"❌ bw.exe не знайдено: {BW_EXE}", Colors.RED)
        log("   Запусти Win+R → bin для встановлення Bitwarden CLI.", Colors.YELLOW)
        return None

    try:
        env = os.environ.copy()
        env["BITWARDENCLI_APPDATA_DIR"] = os.path.join(USER_ROOT, r"apps\bin\.bw_data")

        # 1. Налаштування сервера (ідемпотентно)
        log(f"🔧 Налаштування Vaultwarden: {bw_host}", Colors.CYAN)
        subprocess.run(
            [BW_EXE, "config", "server", bw_host],
            capture_output=True, env=env, timeout=15
        )

        # 2. Визначаємо поточний стан vault
        vault_status = _bw_get_status(BW_EXE, env)
        log(f"   ℹ️  Статус vault: {vault_status}", Colors.CYAN)

        session_token: str | None = None

        if vault_status == "unlocked":
            cprint("   🔓 Vault розблоковано. Отримую session token...", Colors.CYAN)
            unlock_result = subprocess.run(
                [BW_EXE, "unlock", "--raw"],
                capture_output=True, text=True, env=env, timeout=15
            )
            if unlock_result.returncode == 0:
                session_token = unlock_result.stdout.strip() or None
            if not session_token:
                cprint(f"   Email: {bw_email}", Colors.CYAN)
                cprint("   ⚠️  ВСТАВКА: тільки Ctrl+V ! Права кнопка миші обрізає пароль.", Colors.YELLOW)
                master_password = _getpass_win("   Майстер-пароль Vaultwarden (Ctrl+V): ")
                if master_password:
                    session_token, needs_relogin = _bw_do_unlock(BW_EXE, env, master_password)
                    if needs_relogin:
                        subprocess.run([BW_EXE, "logout"], capture_output=True, env=env, timeout=10)
                        _bw_clear_data(env, BW_EXE, bw_host)
                        session_token = _bw_do_login(BW_EXE, env, bw_email, master_password, bw_method)

        elif vault_status == "locked":
            cprint("   🔒 Vault заблоковано. Розблокування майстер-паролем...", Colors.CYAN)
            cprint(f"   Email: {bw_email}", Colors.CYAN)
            cprint("   ⚠️  ВСТАВКА: тільки Ctrl+V ! Права кнопка миші обрізає пароль.", Colors.YELLOW)
            master_password = _getpass_win("   Майстер-пароль Vaultwarden (Ctrl+V): ")
            if not master_password:
                log("⚠️ Майстер-пароль не введено. Пропускаємо Vaultwarden.", Colors.YELLOW)
                return None
            session_token, needs_relogin = _bw_do_unlock(BW_EXE, env, master_password)
            if needs_relogin:
                subprocess.run([BW_EXE, "logout"], capture_output=True, env=env, timeout=10)
                _bw_clear_data(env, BW_EXE, bw_host)
                session_token = _bw_do_login(BW_EXE, env, bw_email, "", bw_method)

        else:
            # unauthenticated — повний логін з 2FA
            subprocess.run([BW_EXE, "logout"], capture_output=True, env=env, timeout=10)
            _bw_clear_data(env, BW_EXE, bw_host)
            cprint(f"   Email: {bw_email}", Colors.CYAN)
            cprint("   ⚠️  ВСТАВКА: тільки Ctrl+V ! Права кнопка миші обрізає пароль.", Colors.YELLOW)
            master_password = _getpass_win("   Майстер-пароль Vaultwarden (Ctrl+V): ")
            if not master_password:
                log("⚠️ Майстер-пароль не введено. Пропускаємо Vaultwarden.", Colors.YELLOW)
                return None
            session_token = _bw_do_login(BW_EXE, env, bw_email, master_password, bw_method)

        if not session_token:
            log("❌ Vaultwarden: не отримано session token.", Colors.RED)
            return None

        # 3. Синхронізація сховища — обов'язково після login/unlock
        #    без sync локальний кеш може бути порожнім (lastSync: null)
        #    → bw get item повертає "Not found" навіть якщо запис існує
        cprint("   🔄 Синхронізація сховища (bw sync)...", Colors.CYAN)
        sync_result = subprocess.run(
            [BW_EXE, "sync", "--session", session_token],
            capture_output=True, text=True, env=env, timeout=30
        )
        if sync_result.returncode != 0:
            log(f"   ⚠️ bw sync попередження: {sync_result.stderr.strip()}", Colors.YELLOW)
        else:
            log("   ✅ Синхронізацію завершено", Colors.GREEN)

        # 4. Отримуємо запис за назвою
        cprint(f"   🔍 Пошук запису: {item_name}", Colors.CYAN)
        get_result = subprocess.run(
            [BW_EXE, "get", "item", item_name, "--session", session_token],
            capture_output=True, text=True, env=env, timeout=15
        )

        if get_result.returncode != 0:
            log(f"❌ Vaultwarden: запис '{item_name}' не знайдено.", Colors.RED)
            log(f"   {get_result.stderr.strip()}", Colors.YELLOW)
            _bw_logout(BW_EXE, env)
            return None

        item_data = json.loads(get_result.stdout)
        backup_password: str | None = item_data.get("login", {}).get("password")

        if not backup_password:
            log(f"❌ Vaultwarden: поле 'password' порожнє у записі '{item_name}'.", Colors.RED)
            _bw_logout(BW_EXE, env)
            return None

        log(f"✅ Пароль отримано з Vaultwarden (запис: {item_name})", Colors.GREEN)
        _bw_logout(BW_EXE, env)
        return backup_password

    except subprocess.TimeoutExpired:
        log("❌ Vaultwarden: timeout. Перевір доступність сервера.", Colors.RED)
        return None
    except json.JSONDecodeError as e:
        log(f"❌ Vaultwarden: помилка парсингу відповіді: {e}", Colors.RED)
        return None
    except Exception as e:
        log(f"❌ Vaultwarden: непередбачена помилка: {e}", Colors.RED)
        return None


def _bw_logout(bw_exe: str, env: dict) -> None:
    """Lock Bitwarden vault after use (does not log out, just locks session).
    UA: Блокує сховище після використання (не виходить, лише блокує сесію)."""
    try:
        subprocess.run([bw_exe, "lock"], capture_output=True, env=env, timeout=10)
    except Exception:
        pass

def load_password() -> str | None:
    """Determine password source from .env and return the backup password.
    Mode 1: DC_BACKUP_PASSWORD present → use directly.
    Mode 2: BW_HOST + BW_EMAIL + BW_ITEM_NAME present → fetch from Vaultwarden.
    UA: Визначає джерело пароля з .env і повертає пароль резервної копії.
        Режим 1: DC_BACKUP_PASSWORD є → використовує напряму.
        Режим 2: BW_HOST + BW_EMAIL + BW_ITEM_NAME є → отримує з Vaultwarden."""
    env_vars = _parse_env_file()

    # --- Режим 1: прямий пароль ---
    direct_pass = env_vars.get("DC_BACKUP_PASSWORD", "").strip()
    if direct_pass:
        log("🔑 Режим пароля: прямий (.env → DC_BACKUP_PASSWORD)", Colors.CYAN)
        return direct_pass

    # --- Режим 2: Vaultwarden (інтерактивний вхід + 2FA) ---
    bw_host = env_vars.get("BW_HOST", "").strip()
    bw_email = env_vars.get("BW_EMAIL", "").strip()
    bw_method = env_vars.get("BW_METHOD", "1").strip()
    bw_item = env_vars.get("BW_ITEM_NAME", "").strip()

    if bw_host and bw_email and bw_item:
        log("🔑 Режим пароля: Vaultwarden (bw.exe, інтерактивний вхід)", Colors.CYAN)
        return _get_password_from_vaultwarden(bw_host, bw_email, bw_method, bw_item)

    # --- Жоден режим не налаштовано ---
    if not os.path.exists(ENV_FILE):
        log("⚠️ .env не знайдено. Резервна копія буде БЕЗ шифрування!", Colors.RED)
    else:
        log("⚠️ .env: жоден режим пароля не налаштовано. Резервна копія БЕЗ шифрування!", Colors.RED)
        log("   Додай DC_BACKUP_PASSWORD або BW_HOST+BW_EMAIL+BW_METHOD+BW_ITEM_NAME у .env", Colors.YELLOW)
    return None


def _rotate_log_if_needed(max_size_mb: float = 50.0) -> None:
    """If active log > max_size_mb → rename to _part2, _part3... (never delete current day).
    UA: Якщо активний лог > max_size_mb → перейменовує у _part2, _part3... (поточний день не видаляється)."""
    if not os.path.exists(LOG_FILE):
        return
    size_mb = os.path.getsize(LOG_FILE) / (1024 * 1024)
    if size_mb <= max_size_mb:
        return
    base = LOG_FILE.replace(".log", "")
    part = 2
    while True:
        candidate = f"{base}_part{part}.log"
        if not os.path.exists(candidate):
            try:
                os.rename(LOG_FILE, candidate)
                log(f"🔄 Лог ротовано: {os.path.basename(candidate)} ({size_mb:.1f} MB)", Colors.YELLOW)
            except Exception as e:
                log(f"⚠️ Не вдалося ротувати лог: {e}", Colors.YELLOW)
            break
        part += 1


def cleanup_old_logs(days: int = 7, max_size_mb: float = 50.0) -> None:
    """Remove log files older than N days (protect today). Rotate if active log > max_size_mb.
    UA: Видаляє логи старші за N днів (захист поточного дня). Ротує якщо > max_size_mb."""
    _rotate_log_if_needed(max_size_mb)
    log("🧹 Перевірка старих логів...", Colors.CYAN)
    today_str = datetime.date.today().strftime("%Y-%m-%d")
    cutoff = time.time() - days * 86400
    deleted = 0
    for f in glob.glob(os.path.join(LOG_DIR, "*.log")):
        try:
            if today_str in os.path.basename(f):
                continue  # захист поточного дня
            if os.stat(f).st_mtime < cutoff:
                os.remove(f)
                deleted += 1
        except Exception:
            pass
    if deleted:
        log(f"✅ Видалено старих логів: {deleted}", Colors.GREEN)
    else:
        log("✨ Старих логів немає.", Colors.GREEN)


def cleanup_old_backups() -> None:
    """Rotate backups: 7 daily + 4 weekly (ISO-week), delete older than 28 days.
    UA: Ротація резервних копій (7 щоденних + 4 тижневих ISO-week).
        - Останні 7 днів: зберігається найкращий (останній) бекап за кожен день.
        - Дні 8-28: зберігається найкращий бекап за кожен ISO-тиждень.
        - Старше 28 днів: видаляється повністю. Сьогодні — ніколи не видаляється.
    """
    log("🧹 Ротація резервних копій (7 щоденних + 4 тижневих)...", Colors.CYAN)
    files = sorted(glob.glob(os.path.join(BACKUP_DIR, "dc_settings_*.7z")))
    today = datetime.date.today()

    # Крок 1: найкращий (останній) за кожен день
    backups_by_date: dict[datetime.date, str] = {}
    for f in files:
        m = re.search(r"(\d{4}-\d{2}-\d{2})", os.path.basename(f))
        if m:
            d = datetime.datetime.strptime(m.group(1), "%Y-%m-%d").date()
            if d not in backups_by_date or f > backups_by_date[d]:
                backups_by_date[d] = f

    deleted = 0
    kept_best = set(backups_by_date.values())
    for f in set(files) - kept_best:
        try:
            os.remove(f); deleted += 1
            log(f"   🗑️ {os.path.basename(f)}", Colors.YELLOW)
        except Exception:
            pass

    daily_cutoff  = today - datetime.timedelta(days=7)
    weekly_cutoff = today - datetime.timedelta(days=28)

    # Крок 2: ISO-week best для зони 8-28 днів
    week_best: dict[tuple[int, int], tuple[datetime.date, str]] = {}
    for date_obj, fpath in backups_by_date.items():
        if weekly_cutoff <= date_obj < daily_cutoff:
            iso_year, iso_week, _ = date_obj.isocalendar()
            key = (iso_year, iso_week)
            if key not in week_best or date_obj > week_best[key][0]:
                week_best[key] = (date_obj, fpath)

    weekly_keep: set[str] = {fpath for _, (_, fpath) in week_best.items()}

    # Крок 3: видаляємо все поза зонами
    for date_obj, fpath in backups_by_date.items():
        if date_obj == today:
            continue
        if date_obj >= daily_cutoff:
            continue
        if fpath in weekly_keep:
            continue
        try:
            os.remove(fpath); deleted += 1
            log(f"   🗑️ {os.path.basename(fpath)}", Colors.YELLOW)
        except Exception:
            pass

    if deleted:
        log(f"✅ Видалено застарілих резервних копій: {deleted}", Colors.GREEN)
    else:
        log("✨ Зайвих резервних копій немає.", Colors.GREEN)


def get_installed_version() -> str:
    """Read DC version via PowerShell VersionInfo. UA: Зчитує версію DC через PowerShell."""
    if not os.path.exists(DC_EXE):
        return "0.0.0"
    try:
        result = subprocess.run(
            [PWSH_EXE, "-NoProfile", "-Command",
             f"(Get-Item '{DC_EXE}').VersionInfo.FileVersion"],
            capture_output=True, text=True, timeout=10
        )
        ver = result.stdout.strip()
        # Strip trailing .0 → "1.1.32.0" → "1.1.32"
        ver = re.sub(r"\.0$", "", ver)
        if re.match(r"^\d+\.\d+", ver):
            return ver
    except Exception:
        pass
    return "0.0.0"

def get_latest_version_github() -> tuple[str, str]:
    """Fetch latest release from GitHub API. Returns (version, download_url).
    UA: Отримує останній реліз з GitHub API. Повертає (версія, url_завантаження)."""
    api_url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "DC-Manager/1.0"}
    resp = requests.get(api_url, headers=headers, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    tag = data.get("tag_name", "0.0.0").lstrip("v")
    for asset in data.get("assets", []):
        if re.match(ASSET_PATTERN, asset["name"]):
            return tag, asset["browser_download_url"]
    raise RuntimeError(f"Не знайдено asset за патерном '{ASSET_PATTERN}' у релізі {tag}")


def backup_settings() -> None:
    """Backup settings/ with 7-Zip AES-256. UA: Резервна копія settings/ через 7-Zip AES-256."""
    cprint("-" * 50, Colors.BLUE)
    log("💾 РЕЗЕРВНА КОПІЯ НАЛАШТУВАНЬ", Colors.HEADER)
    if not os.path.exists(DC_SETTINGS):
        log("   ⚠️ Папка settings/ не знайдена, пропускаємо.", Colors.YELLOW)
        return
    if not os.path.exists(ZIP_EXE):
        log(f"   ❌ 7za.exe не знайдено: {ZIP_EXE}", Colors.RED)
        return
    os.makedirs(BACKUP_DIR, exist_ok=True)
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    backup_name = f"dc_settings_{timestamp}.7z"
    backup_path = os.path.join(BACKUP_DIR, backup_name)
    password = load_password()
    cmd = [ZIP_EXE, "a", backup_path, DC_SETTINGS, "-mx5", "-mmt=on"]
    if password:
        cmd.extend([f"-p{password}", "-mhe=on"])
        log("   🔒 Шифрування AES-256 увімкнено.", Colors.CYAN)
    else:
        log("   ⚠️ Пароль не задано — резервна копія БЕЗ шифрування!", Colors.YELLOW)
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode == 0:
        size_kb = os.path.getsize(backup_path) / 1024
        log(f"   ✅ Резервна копія: {backup_name} ({size_kb:.1f} KB)", Colors.GREEN)
    else:
        log(f"   ❌ Помилка резервного копіювання:\n{result.stderr}", Colors.RED)
    cleanup_old_backups()


def update_doublecmd(download_url: str, new_ver: str) -> bool:
    """Download zip, extract preserving settings/, replace binaries.
    UA: Завантажує zip, розпаковує зберігаючи settings/, замінює бінарники."""
    log(f"⬇️  Завантаження Double Commander {new_ver}...", Colors.BLUE)
    zip_name = f"doublecmd-{new_ver}.x86_64-win64.zip"
    zip_path = os.path.join(DOWNLOADS_DIR, zip_name)
    headers = {"User-Agent": "DC-Manager/1.0"}
    try:
        with requests.get(download_url, stream=True, headers=headers, timeout=60) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length", 0))
            downloaded = 0
            with open(zip_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=65536):
                    f.write(chunk)
                    downloaded += len(chunk)
                    if total:
                        pct = int(downloaded * 100 / total)
                        draw_progress("Завантаження", pct)
        print()
        # Validate zip
        if not zipfile.is_zipfile(zip_path):
            log("   ❌ Завантажений файл не є валідним ZIP!", Colors.RED)
            return False
    except Exception as e:
        log(f"   ❌ Помилка завантаження: {e}", Colors.RED)
        return False

    log("📦 Розпакування...", Colors.CYAN)
    tmp_dir = os.path.join(DOWNLOADS_DIR, f"dc_tmp_{new_ver}")
    try:
        if os.path.exists(tmp_dir):
            shutil.rmtree(tmp_dir)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(tmp_dir)

        # Find extracted root (may be doublecmd/ subfolder inside zip)
        extracted_root = tmp_dir
        subdirs = [d for d in os.listdir(tmp_dir)
                   if os.path.isdir(os.path.join(tmp_dir, d))]
        if len(subdirs) == 1:
            extracted_root = os.path.join(tmp_dir, subdirs[0])

        # Copy all files EXCEPT settings/
        log("🔄 Копіювання файлів (settings/ збережено)...", Colors.CYAN)
        for item in os.listdir(extracted_root):
            if item.lower() == "settings":
                continue  # Preserve existing settings!
            src = os.path.join(extracted_root, item)
            dst = os.path.join(DC_DIR, item)
            if os.path.isdir(src):
                if os.path.exists(dst):
                    shutil.rmtree(dst)
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)

        log(f"✅ Double Commander оновлено до {new_ver}!", Colors.GREEN)
    except Exception as e:
        log(f"   ❌ Помилка розпакування: {e}", Colors.RED)
        return False
    finally:
        # Cleanup temp
        try:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            os.remove(zip_path)
        except Exception:
            pass
    return True

def apply_hacker_config() -> None:
    """Apply GitHub Dark theme + pwsh terminal + VS Code editor + capsule bookmarks (idempotent).
    UA: Застосовує тему GitHub Dark + термінал pwsh + редактор VS Code + закладки капсули (ідемпотентно)."""
    cprint("-" * 50, Colors.BLUE)
    log("🎨 ЗАСТОСУВАННЯ HACKER-КОНФІГУРАЦІЇ", Colors.HEADER)
    _patch_doublecmd_xml()
    _patch_colors_json()
    log("✅ Hacker-конфігурацію застосовано.", Colors.GREEN)


def _patch_doublecmd_xml() -> None:
    """Patch doublecmd.xml: terminal=pwsh, editor=vscode, show hidden, bookmarks.
    UA: Патч doublecmd.xml: термінал=pwsh, редактор=vscode, показ прихованих, закладки."""
    xml_path = os.path.join(DC_SETTINGS, "doublecmd.xml")
    if not os.path.exists(xml_path):
        log(f"   ⚠️ doublecmd.xml не знайдено: {xml_path}", Colors.YELLOW)
        return

    ET.register_namespace("", "")
    tree = ET.parse(xml_path)
    root = tree.getroot()

    def set_text(xpath: str, value: str) -> None:
        el = root.find(xpath)
        if el is not None:
            el.text = value

    # --- Terminal: cmd.exe → pwsh ---
    set_text(".//Behaviours/RunInTerminalStayOpenCmd",    PWSH_EXE)
    set_text(".//Behaviours/RunInTerminalStayOpenParams", "-NoExit -Command {command}")
    set_text(".//Behaviours/RunInTerminalCloseCmd",       PWSH_EXE)
    set_text(".//Behaviours/RunInTerminalCloseParams",    "-Command {command}")
    set_text(".//Behaviours/JustRunTerminal",             PWSH_EXE)

    # --- Show hidden/system files ---
    set_text(".//Behaviours/ShowSystemFiles", "True")

    # --- Editor / Viewer / Differ → VS Code ---
    tools = root.find(".//Tools")
    if tools is not None:
        for tool_tag in ("Editor", "Viewer", "Differ"):
            tool_el = tools.find(tool_tag)
            if tool_el is not None:
                tool_el.set("Enabled", "True")
                path_el = tool_el.find("Path")
                if path_el is None:
                    path_el = ET.SubElement(tool_el, "Path")
                path_el.text = VSCODE_EXE
                params_el = tool_el.find("Parameters")
                if params_el is None:
                    params_el = ET.SubElement(tool_el, "Parameters")
                params_el.text = "%f"

    # --- DirectoryHotList: capsule bookmarks (idempotent) ---
    hotlist = root.find(".//DirectoryHotList")
    if hotlist is None:
        # Create if missing
        hotlist = ET.SubElement(root, "DirectoryHotList")

    CAPSULE_BOOKMARKS = [
        ("🏠 Root",       USER_ROOT),
        ("📦 Apps",       os.path.join(USER_ROOT, "apps")),
        ("⚙️ DevOps",     os.path.join(USER_ROOT, "devops")),
        ("🧠 Second Brain", os.path.join(USER_ROOT, "second-brain")),
        ("📥 Downloads",  os.path.join(USER_ROOT, "downloads")),
        ("💾 Backups",    os.path.join(USER_ROOT, "backups")),
        ("📋 Logs",       os.path.join(USER_ROOT, "logs")),
        ("🏷️ Tags",       os.path.join(USER_ROOT, "tags")),
    ]

    # Collect existing paths to avoid duplicates
    existing_paths = set()
    for entry in hotlist.findall("Entry"):
        p = entry.find("Path")
        if p is not None and p.text:
            existing_paths.add(p.text.rstrip("\\").lower())

    added = 0
    for name, path in CAPSULE_BOOKMARKS:
        norm = path.rstrip("\\").lower()
        if norm not in existing_paths:
            entry = ET.SubElement(hotlist, "Entry")
            entry.set("Type", "0")
            name_el = ET.SubElement(entry, "Name")
            name_el.text = name
            path_el = ET.SubElement(entry, "Path")
            path_el.text = path + "\\"
            existing_paths.add(norm)
            added += 1

    # Write back with XML declaration, preserve encoding
    tree.write(xml_path, encoding="utf-8", xml_declaration=True)
    log(f"   ✅ doublecmd.xml оновлено (закладок додано: {added})", Colors.GREEN)


def _patch_colors_json() -> None:
    """Add/replace 'GitHub Dark' style in colors.json (non-standard JSON, no key quotes).
    UA: Додає/замінює стиль 'GitHub Dark' у colors.json (нестандартний JSON без лапок ключів)."""
    colors_path = os.path.join(DC_SETTINGS, "colors.json")
    if not os.path.exists(colors_path):
        log(f"   ⚠️ colors.json не знайдено: {colors_path}", Colors.YELLOW)
        return

    with open(colors_path, "r", encoding="utf-8") as f:
        content = f.read()

    # GitHub Dark palette (DC BGR integers)
    # #0d1117 → R=13,G=17,B=23  → BGR = 23*65536+17*256+13 = 1511693
    # #c9d1d9 → R=201,G=209,B=217 → BGR = 217*65536+209*256+201 = 14274505
    # #388bfd → R=56,G=139,B=253 → BGR = 253*65536+139*256+56 = 16616248
    # #f78166 → R=247,G=129,B=102 → BGR = 102*65536+129*256+247 = 6717943
    # #21262d → R=33,G=38,B=45   → BGR = 45*65536+38*256+33 = 2958881
    # #161b22 → R=22,G=27,B=34   → BGR = 34*65536+27*256+22 = 2234134
    GITHUB_DARK_STYLE = '''{
      Name: "GitHub Dark",
      FilePanel: {
        BackColor: 1511693,
        BackColor2: 1511693,
        ForeColor: 14274505,
        MarkColor: 6717943,
        CursorColor: 16616248,
        CursorText: 14274505,
        InactiveCursorColor: 2234134,
        InactiveCursorText: 14274505
      },
      Header: {
        BackColor: 2958881,
        ForeColor: 14274505
      },
      Footer: {
        BackColor: 2958881,
        ForeColor: 14274505
      },
      FreeSpace: {
        BackColor: 2958881,
        ForeColor: 14274505
      },
      PathEdit: {
        BackColor: 2958881,
        ForeColor: 14274505
      },
      ToolTips: {
        BackColor: 2958881,
        ForeColor: 14274505
      },
      Log: {
        BackColor: 1511693,
        ForeColor: 14274505,
        ErrColor: 255,
        SuccessColor: 32768
      },
      GridLine: 2958881,
      UseInvertedSelection: false,
      UseFrameCursor: false
    }'''

    # Remove existing "GitHub Dark" style if present
    # Pattern: find { ... } block with Name: "GitHub Dark"
    pattern = r'\{[^{}]*Name\s*:\s*"GitHub Dark"[^{}]*(?:\{[^{}]*\}[^{}]*)?\}'
    content_clean = re.sub(pattern, "", content, flags=re.DOTALL)

    # Find the Styles array closing bracket and insert before it
    # The file structure: { Styles: [ {...}, {...} ] }
    # Insert new style as last element before closing ]
    insert_match = re.search(r'(\]\s*\})\s*$', content_clean.rstrip())
    if insert_match:
        insert_pos = insert_match.start()
        # Check if there's a trailing comma needed
        before = content_clean[:insert_pos].rstrip()
        if before.endswith("}"):
            separator = ",\n    "
        else:
            separator = "\n    "
        new_content = (
            content_clean[:insert_pos].rstrip()
            + separator
            + GITHUB_DARK_STYLE
            + "\n  "
            + content_clean[insert_pos:]
        )
    else:
        # Fallback: append to end
        new_content = content_clean.rstrip().rstrip("}").rstrip() + \
                      f',\n    {GITHUB_DARK_STYLE}\n  ]}}\n'

    with open(colors_path, "w", encoding="utf-8") as f:
        f.write(new_content)
    log("   ✅ colors.json: стиль 'GitHub Dark' додано.", Colors.GREEN)

def ensure_in_system_path() -> None:
    """Check if apps/doublecmd is in system PATH; run fix_path.ps1 via UAC if not.
    UA: Перевіряє наявність apps/doublecmd у системному PATH; запускає fix_path.ps1 якщо відсутній."""
    cprint("-" * 50, Colors.BLUE)
    log("🔧 ПЕРЕВІРКА СИСТЕМНОГО PATH", Colors.HEADER)
    ps_script = os.path.join(USER_ROOT, r"devops\pathupdate\fix_path.ps1")
    if not os.path.exists(ps_script):
        log("   ⚠️ fix_path.ps1 не знайдено, пропускаємо.", Colors.YELLOW)
        return
    try:
        import winreg  # type: ignore[import]
        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
            0, winreg.KEY_READ
        )
        current_path, _ = winreg.QueryValueEx(key, "Path")
        winreg.CloseKey(key)
        entries = [e.rstrip("\\").strip() for e in current_path.split(";") if e.strip()]
        dc_norm = DC_DIR.rstrip("\\")
        if dc_norm in entries:
            log("   ✅ Capsule PATH вже зареєстровано.", Colors.GREEN)
            return
    except Exception:
        pass
    log("   ℹ️  apps/doublecmd відсутній у PATH. Запускаю реєстрацію (UAC)...", Colors.YELLOW)
    pwsh = PWSH_EXE if os.path.exists(PWSH_EXE) else "pwsh"
    try:
        subprocess.run(
            [pwsh, "-NoProfile", "-Command",
             f"Start-Process '{pwsh}' -Verb RunAs -Wait "
             f"-ArgumentList '-NoProfile -ExecutionPolicy Bypass -File \"{ps_script}\" -AutoClose'"],
            timeout=60
        )
        log("   ✅ PATH оновлено. Перезапусти термінал для застосування.", Colors.GREEN)
    except Exception as e:
        log(f"   ⚠️ Не вдалося оновити PATH: {e}", Colors.YELLOW)
        log(f"   ℹ️  Запусти вручну: {ps_script}", Colors.CYAN)


def launch_doublecmd() -> None:
    """Launch Double Commander as detached process. UA: Запускає Double Commander як окремий процес."""
    cprint("-" * 50, Colors.BLUE)
    log("🚀 Запуск Double Commander...", Colors.GREEN)
    if not os.path.exists(DC_EXE):
        log(f"   ❌ doublecmd.exe не знайдено: {DC_EXE}", Colors.RED)
        return
    DETACHED_PROCESS = 0x00000008
    CREATE_NEW_PROCESS_GROUP = 0x00000200
    subprocess.Popen(
        [DC_EXE],
        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
        close_fds=True
    )


def main() -> None:
    """Main entry point. UA: Головна точка входу."""
    os.system("cls")
    print("\n")
    cprint("=" * 55, Colors.HEADER)
    cprint(f"  🖥️  DOUBLE COMMANDER MANAGER  v{__version__}", Colors.HEADER)
    cprint(f"  Autonomous Capsule | hash: {get_manager_hash()}", Colors.CYAN)
    cprint("=" * 55 + "\n", Colors.HEADER)

    # 1. Очищення старих логів
    cleanup_old_logs(7, 50.0)

    # 2. Резервна копія settings/ перед будь-якими змінами
    backup_settings()

    # 3. Перевірка оновлення з GitHub
    cprint("-" * 50, Colors.BLUE)
    log("🌍 ПЕРЕВІРКА ОНОВЛЕННЯ (GitHub)", Colors.HEADER)
    current_ver = get_installed_version()
    log(f"   Встановлена версія: {current_ver}", Colors.CYAN)
    was_updated = False
    try:
        latest_ver, download_url = get_latest_version_github()
        log(f"   Остання версія:     {latest_ver}", Colors.CYAN)
        if version.parse(latest_ver) > version.parse(current_ver):
            log(f"🚀 Знайдено нову версію! Оновлення {current_ver} → {latest_ver}", Colors.YELLOW)
            if update_doublecmd(download_url, latest_ver):
                log(f"✅ Оновлення до {latest_ver} завершено!", Colors.GREEN)
                was_updated = True
            else:
                log("⚠️ Оновлення не вдалося. Продовжуємо з поточною версією.", Colors.YELLOW)
        else:
            log("✅ Встановлена остання версія.", Colors.GREEN)
    except Exception as e:
        log(f"⚠️ Не вдалося перевірити оновлення: {e}", Colors.YELLOW)

    # 4. Застосування hacker-конфігурації — тільки після реального оновлення
    if was_updated:
        apply_hacker_config()
    else:
        cprint("-" * 50, Colors.BLUE)
        log("🎨 Hacker-конфігурація: оновлення не було, пропускаємо.", Colors.CYAN)

    # 5. Перевірка системного PATH
    ensure_in_system_path()

    # 6. Запуск Double Commander
    launch_doublecmd()

    elapsed = time.time() - START_TIME
    cprint(f"\n⏱️  Час виконання: {elapsed:.1f} сек", Colors.BLUE)
    print()
    for i in range(30, 0, -1):
        sys.stdout.write(f"\r{Colors.CYAN}Автозакриття через {i} с...{Colors.RESET}")
        sys.stdout.flush()
        time.sleep(1)
    sys.stdout.write(f"\r{Colors.CYAN}Автозакриття через 0 с...{Colors.RESET}   \n")
    sys.stdout.flush()
    sys.exit(0)

if __name__ == "__main__":
    main()
