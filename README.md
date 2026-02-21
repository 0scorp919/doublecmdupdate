# doublecmdupdate — Double Commander Manager

**Версія:** 1.4
**Менеджер:** `devops/doublecmdupdate/doublecmd_manager.py`
**Лаунчер (системний):** `tags/doublecmd.bat` (Win+R → `doublecmd`)
**Лаунчер (GitHub-ready):** `devops/doublecmdupdate/doublecmd_launcher.bat`

---

## Призначення

Автоматизований менеджер Double Commander Portable:

- Резервна копія `settings/` (AES-256, 7-Zip) перед будь-якими змінами
- Перевірка та встановлення оновлень з GitHub Releases
- Застосування "hacker"-конфігурації (GitHub Dark тема, pwsh термінал, VS Code редактор)
- Ротація резервних копій та логів
- Реєстрація в системному PATH
- Запуск Double Commander після обслуговування

---

## Структура

```
devops/doublecmdupdate/
├── doublecmd_manager.py    — головний менеджер
├── doublecmd_launcher.bat  — портативний лаунчер (GitHub-ready)
├── .env                    — пароль резервної копії (НЕ в Git)
├── .env.example            — шаблон змінних середовища
├── .gitignore              — виключення для Git
└── README.md               — цей файл

tags/doublecmd.bat          — системний лаунчер (Win+R → doublecmd)
apps/doublecmd/             — Double Commander Portable
apps/doublecmd/settings/    — налаштування (резервується)
backups/doublecmd/          — архіви .7z (ротація)
logs/doublecmdlog/          — логи (ротація 7 днів)
```

---

## Портативність

`doublecmd_manager.py` використовує `CAPSULE_ROOT` auto-detect від `SCRIPT_DIR`:

```python
SCRIPT_DIR   = os.path.dirname(os.path.abspath(__file__))
CAPSULE_ROOT = os.path.dirname(os.path.dirname(SCRIPT_DIR))
# doublecmdupdate/ → devops/ → CAPSULE_ROOT/
```

Хардкодованих шляхів немає — проект працює з будь-якого розташування капсули.

---

## Портативний лаунчер (GitHub-ready)

`doublecmd_launcher.bat` — лаунчер для публікації проекту на GitHub:

- Auto-detect `CAPSULE_ROOT` від `%~dp0` (два рівні вгору: `doublecmdupdate\` → `devops\` → `CAPSULE_ROOT\`)
- Без хардкодованих шляхів — працює з будь-якого розташування капсули
- UAC elevation, перевірки безпеки (Python + скрипт), передача `%*` аргументів
- Виводить `Capsule: %CAPSULE_ROOT%` для підтвердження auto-detect

**Відмінність від `tags/doublecmd.bat`:**
- `tags/doublecmd.bat` — системний лаунчер, auto-detect від `tags\` (один рівень вгору). Не публікується окремо.
- `doublecmd_launcher.bat` — GitHub-ready, лежить поруч з менеджером, включається в репозиторій.

---

## Налаштування

1. Скопіюй `.env.example` → `.env`
2. Обери режим зберігання пароля та налаштуй відповідні змінні
3. Запусти `tags/doublecmd.bat`

**Режим 1 — Прямий пароль:**
```env
DC_BACKUP_PASSWORD=ТвійСкладнийПарольТут
```

**Режим 2 — Vaultwarden (рекомендовано):**
```env
BW_HOST=https://pass.example.com
BW_EMAIL=your-email@example.com
BW_METHOD=0
BW_ITEM_NAME=CAPSULE_DC_BACKUP_PASSWORD
```

Логіка автентифікації (на основі `bw status`):
- `unauthenticated` → повний login (email + пароль + 2FA, до 3 спроб)
- `locked` → unlock (тільки майстер-пароль, БЕЗ 2FA, до 3 спроб)
- `unlocked` → отримує свіжий session token без пароля

Після login/unlock виконується `bw sync` (заповнює локальний кеш) → `bw get item` → `bw lock`.

**Примітки:**
- Режим 2 вимагає `bw.exe` у `apps/bin/` (встановлюється через `Win+R → bin`)
- ВСТАВКА пароля: тільки Ctrl+V! Права кнопка миші обрізає пароль у UAC-контексті.

---

## Алгоритм роботи

```
tags/doublecmd.bat  (або doublecmd_launcher.bat)
  └── doublecmd_manager.py
        ├── 1. cleanup_old_logs(7, 50.0)    — ротація логів (7 днів + >50 MB → part-файл)
        ├── 2. backup_settings()            — 7z AES-256 → backups/doublecmd/
        │       └── cleanup_old_backups()   — ротація резервних копій
        ├── 3. get_latest_version_github()  — GitHub API перевірка
        │       └── update_doublecmd()      — якщо є нова версія
        │             ├── завантаження zip з прогрес-баром
        │             ├── розпакування (settings/ збережено)
        │             └── копіювання файлів у apps/doublecmd/
        ├── 4. apply_hacker_config()        — тільки після оновлення
        │       ├── _patch_doublecmd_xml()  — термінал/редактор/закладки
        │       └── _patch_colors_json()    — GitHub Dark тема
        ├── 5. ensure_in_system_path()      — PATH реєстрація (UAC)
        └── 6. launch_doublecmd()           — DETACHED_PROCESS
```

---

## Резервні копії

**Шлях:** `backups/doublecmd/dc_settings_YYYY-MM-DD_HH-MM-SS.7z`

**Параметри архівації:**
- Метод: LZMA2, рівень `-mx5`
- Шифрування: AES-256 + шифрування заголовків (`-mhe=on`)
- Що архівується: тільки `apps/doublecmd/settings/`

**Ротація:**
- Останні 7 днів: зберігається тільки остання резервна копія за кожен день
- Останні 4 тижні: зберігається 1 резервна копія на тиждень
- Старше 4 тижнів: видаляється повністю

---

## Логи

- **Шлях:** `logs/doublecmdlog/doublecmd_log_YYYY-MM-DD.log`
- **Ротація за датою:** 7 днів (старіші видаляються автоматично)
- **Ротація за розміром:** якщо активний лог > 50 MB → перейменовується у `_part2`, `_part3`...
- **Захист поточного дня:** файл поточного дня ніколи не видаляється
- **Формат:** `YYYY-MM-DD HH:MM:SS [INFO] повідомлення`
- **Дублювання:** файл + stdout (ANSI кольори в консолі)

---

## Hacker-конфігурація

Застосовується лише після реального оновлення бінарників (ідемпотентно).

**Термінал (`doublecmd.xml`):**
- `cmd.exe` → `apps/pwsh/pwsh.exe`
- Stay open: `-NoExit -Command {command}`
- Close: `-Command {command}`

**Редактор / Viewer / Differ:**
- `apps/vscode/Code.exe %f`

**Показ прихованих файлів:**
- `ShowSystemFiles = True`

**GitHub Dark тема (`colors.json`) — BGR integers:**
- Background `#0d1117` → `1511693`
- Text `#c9d1d9` → `14274505`
- Cursor `#388bfd` → `16616248`
- Mark/Selected `#f78166` → `6717943`
- Grid/Header `#21262d` → `2958881`
- Inactive cursor `#161b22` → `2234134`

**Закладки (DirectoryHotList):**
- `🏠 Root` → `<CAPSULE_ROOT>\`
- `📦 Apps` → `<CAPSULE_ROOT>\apps\`
- `⚙️ DevOps` → `<CAPSULE_ROOT>\devops\`
- `🧠 Second Brain` → `<CAPSULE_ROOT>\second-brain\`
- `📥 Downloads` → `<CAPSULE_ROOT>\downloads\`
- `💾 Backups` → `<CAPSULE_ROOT>\backups\`
- `📋 Logs` → `<CAPSULE_ROOT>\logs\`
- `🏷️ Tags` → `<CAPSULE_ROOT>\tags\`

---

## Визначення версії

**Встановлена версія** — PowerShell VersionInfo:

```powershell
(Get-Item 'apps/doublecmd/doublecmd.exe').VersionInfo.FileVersion
# → "1.1.32.0" → "1.1.32"
```

**Остання версія** — GitHub Releases API:

```
GET https://api.github.com/repos/doublecmd/doublecmd/releases/latest
→ tag_name: "v1.1.32"
→ assets[].name: "doublecmd-1.1.32.x86_64-win64.zip"
```

---

## Залежності

Self-healing pip install при першому запуску:

- `requests` — GitHub API та завантаження zip
- `packaging` — коректне порівняння версій

Системні залежності:
- `apps/7zip/7za.exe` — архівація резервних копій
- `apps/pwsh/pwsh.exe` — читання версії через VersionInfo

---

## Troubleshooting

**Версія показує `0.0.0`:**
`doublecmd.exe` не знайдено або `pwsh.exe` недоступний. Перевір `apps/doublecmd/` та `apps/pwsh/`.

**Резервна копія без шифрування:**
- Режим 1: Відсутній `.env` або порожній `DC_BACKUP_PASSWORD`
- Режим 2: Помилка автентифікації Vaultwarden або запис не знайдено

**Hacker-конфігурація не застосовується:**
`settings/doublecmd.xml` або `settings/colors.json` не знайдено. Запусти DC вручну один раз для генерації файлів. Або конфіг не застосовується бо оновлення не відбулось (це нормально).

**Double Commander не запускається:**
Перевір наявність `apps/doublecmd/doublecmd.exe`.

**`CAPSULE_ROOT` визначається неправильно:**
Переконайся що структура папок збережена: `<CAPSULE_ROOT>/devops/doublecmdupdate/doublecmd_manager.py`.

---

## CHANGELOG

- **v1.4** (2026-02-22) — Підготовка до публікації на GitHub:
  - `CAPSULE_ROOT` auto-detect від `SCRIPT_DIR` (замінено хардкод `USER_ROOT`)
  - `__version__ = "1.4"` + `get_manager_hash()` (SHA256 self-check)
  - `_rotate_log_if_needed()` — якщо активний лог > 50 MB → part-файл
  - `cleanup_old_logs()` — захист поточного дня (`today_str` перевірка), `max_size_mb=50.0`
  - Додано `doublecmd_launcher.bat` (GitHub-ready, auto-detect від `%~dp0`)
  - Додано `.gitignore` (мінімальний стандарт капсули)
  - Оновлено `tags/doublecmd.bat` → portable auto-detect (стандарт `chrome.bat`)
- **v1.3** (2026-02-20) — Vaultwarden-стек приведено до стандарту chromeupdate v9.4.11
- **v1.2** (2026-02-20) — Додано підтримку Vaultwarden для паролів резервних копій
- **v1.1** (2026-02-19) — Стандартизація: `draw_progress()`, прогрес-бар при завантаженні
- **v1.0** (2026-02-19) — Початкова версія
