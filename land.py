from nicegui import ui, app
import sqlite3, hashlib, secrets, os, io, csv, re
from contextlib import contextmanager
from datetime import date, datetime

try:
    import jdatetime
    HAS_JALALI = True
except ImportError:
    HAS_JALALI = False

DB = 'land.db'
STORAGE_SECRET = os.environ.get('STORAGE_SECRET', 'fin-' + secrets.token_hex(16))

# ============================================================
# DB + MIGRATION
# ============================================================
@contextmanager
def db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()

def init_db():
    with db() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP)''')

        c.execute('CREATE TABLE IF NOT EXISTS cats (name TEXT PRIMARY KEY, type TEXT NOT NULL)')

        c.execute('''CREATE TABLE IF NOT EXISTS tx (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER, title TEXT NOT NULL, amount REAL NOT NULL,
            type TEXT NOT NULL, category TEXT NOT NULL, date TEXT NOT NULL)''')
        cols = [r[1] for r in c.execute("PRAGMA table_info(tx)").fetchall()]
        if 'user_id' not in cols:
            c.execute("ALTER TABLE tx ADD COLUMN user_id INTEGER")

        cols = [r[1] for r in c.execute("PRAGMA table_info(budgets)").fetchall()]
        if not cols:
            c.execute('''CREATE TABLE budgets (
                user_id INTEGER, category TEXT, amount REAL NOT NULL,
                PRIMARY KEY(user_id, category))''')
        elif 'user_id' not in cols:
            old = c.execute("SELECT category, amount FROM budgets").fetchall()
            c.execute("DROP TABLE budgets")
            c.execute('''CREATE TABLE budgets (
                user_id INTEGER, category TEXT, amount REAL NOT NULL,
                PRIMARY KEY(user_id, category))''')
            for r in old:
                c.execute("INSERT INTO budgets VALUES (NULL,?,?)", (r[0], r[1]))

        cols = [r[1] for r in c.execute("PRAGMA table_info(settings)").fetchall()]
        if not cols:
            c.execute('''CREATE TABLE settings (
                user_id INTEGER, key TEXT, value TEXT,
                PRIMARY KEY(user_id, key))''')
        elif 'user_id' not in cols:
            old = c.execute("SELECT key, value FROM settings").fetchall()
            c.execute("DROP TABLE settings")
            c.execute('''CREATE TABLE settings (
                user_id INTEGER, key TEXT, value TEXT,
                PRIMARY KEY(user_id, key))''')
            for r in old:
                c.execute("INSERT INTO settings VALUES (NULL,?,?)", (r[0], r[1]))

        for n, t in [('خوراک','expense'),('حمل و نقل','expense'),('مسکن','expense'),
                     ('تفریح','expense'),('پوشاک','expense'),('درمان','expense'),
                     ('حقوق','income'),('سایر','expense')]:
            c.execute('INSERT OR IGNORE INTO cats VALUES (?,?)', (n, t))

init_db()

# ============================================================
# AUTH HELPERS
# ============================================================
def hash_pw(pw: str) -> str:
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac('sha256', pw.encode(), salt.encode(), 100_000)
    return f'{salt}${h.hex()}'

def verify_pw(pw: str, stored: str) -> bool:
    try:
        salt, h = stored.split('$', 1)
        test = hashlib.pbkdf2_hmac('sha256', pw.encode(), salt.encode(), 100_000).hex()
        return secrets.compare_digest(test, h)
    except Exception:
        return False

def current_uid():
    return app.storage.user.get('user_id')

def current_user():
    uid = current_uid()
    if uid is None:
        return None
    with db() as c:
        r = c.execute('SELECT id, username, email FROM users WHERE id=?', (uid,)).fetchone()
    return dict(r) if r else None

def require_login():
    if current_user() is None:
        app.storage.user.clear()
        ui.navigate.to('/login')
        return False
    return True

def adopt_orphaned_data(new_user_id):
    with db() as c:
        if c.execute('SELECT COUNT(*) FROM users').fetchone()[0] != 1:
            return
        c.execute('UPDATE tx SET user_id=? WHERE user_id IS NULL', (new_user_id,))
        c.execute('UPDATE budgets SET user_id=? WHERE user_id IS NULL', (new_user_id,))
        c.execute('UPDATE settings SET user_id=? WHERE user_id IS NULL', (new_user_id,))

# ============================================================
# DATA HELPERS
# ============================================================
def cats(t=None):
    with db() as c:
        if t:
            return [r['name'] for r in c.execute('SELECT name FROM cats WHERE type=?', (t,))]
        return [r['name'] for r in c.execute('SELECT name FROM cats')]

def fa(n):
    return f"{int(round(n or 0)):,}".translate(str.maketrans('0123456789,', '۰۱۲۳۴۵۶۷۸۹٬'))

def to_jal(iso):
    if not HAS_JALALI:
        return iso
    try:
        d = datetime.strptime(iso, '%Y-%m-%d').date()
        return jdatetime.date.fromgregorian(date=d).strftime('%Y/%m/%d')
    except Exception:
        return iso

def today_str():
    return jdatetime.date.today().strftime('%Y/%m/%d') if HAS_JALALI else date.today().isoformat()

def parse_date(s):
    s = (s or '').strip().replace('-', '/')
    if not s:
        return None
    try:
        p = s.split('/')
        if len(p) != 3:
            return None
        y, m, d = map(int, p)
        if y < 1900 and HAS_JALALI:
            return jdatetime.date(y, m, d).togregorian().isoformat()
        if y >= 1900:
            return date(y, m, d).isoformat()
        return None
    except Exception:
        return None

def month_range(offset=0):
    today = date.today()
    y, m = today.year, today.month + offset
    while m <= 0:
        m += 12; y -= 1
    while m > 12:
        m -= 12; y += 1
    first = date(y, m, 1)
    nxt = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
    return first.isoformat(), nxt.isoformat()

# ============================================================
# CSS
# ============================================================
CSS = '''
<link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/rastikerdar/vazirmatn@v33.003/Vazirmatn-font-face.css">
<style>
html { direction: rtl; }
body { font-family: 'Vazirmatn', Tahoma, system-ui, sans-serif; }
.q-icon, .material-icons, .material-icons-round, .material-icons-outlined,
.material-symbols-outlined, .material-symbols-rounded {
    font-family: 'Material Icons', 'Material Icons Round',
                 'Material Icons Outlined', 'Material Symbols Outlined' !important;
    direction: ltr !important;
}
.num { direction: ltr; unicode-bidi: isolate; display: inline-block; }
</style>
'''

LANDING_CSS = '''
<style>
.feature-card {
    background: white;
    border-radius: 16px;
    padding: 28px;
    border: 1px solid #e2e8f0;
    transition: all 0.3s ease;
}
.feature-card:hover {
    transform: translateY(-4px);
    box-shadow: 0 20px 40px rgba(0,0,0,0.08);
    border-color: #bfdbfe;
}
.feature-icon {
    width: 52px; height: 52px; border-radius: 14px;
    display: flex; align-items: center; justify-content: center;
    margin-bottom: 16px;
}
</style>
'''

def head():
    ui.add_head_html('<script>document.documentElement.setAttribute("dir","rtl");'
                     'document.documentElement.setAttribute("lang","fa");</script>')
    ui.add_head_html(CSS)

# ============================================================
# LANDING PAGE
# ============================================================
@ui.page('/')
def landing():
    head()
    ui.add_head_html(LANDING_CSS)
    user = current_user()

    # --- NAV ---
    with ui.header().classes('px-4 md:px-8').style(
            'height:64px;background:rgba(255,255,255,0.85);'
            'backdrop-filter:blur(20px);border-bottom:1px solid #f1f5f9;box-shadow:none'):
        with ui.row().classes('w-full max-w-6xl mx-auto items-center no-wrap gap-2'):
            ui.icon('account_balance_wallet').classes('text-2xl text-blue-600')
            ui.label('مدیریت مالی').classes('text-lg font-bold').style('color:black;')
            ui.space()
            if user:
                ui.label(f'👤 {user["username"]}').classes('text-sm text-gray-600')
                ui.button('داشبورد', icon='dashboard',
                          on_click=lambda: ui.navigate.to('/app')) \
                    .props('color=primary unelevated')
            else:
                ui.button('ورود', on_click=lambda: ui.navigate.to('/login')).props('flat')
                ui.button('ثبت‌نام رایگان', on_click=lambda: ui.navigate.to('/signup')) \
                    .props('color=primary unelevated')

    # --- HERO ---
    with ui.column().classes('w-full items-center text-center').style(
            'padding:80px 24px 100px;'
            'background:linear-gradient(180deg,#f0f9ff 0%,#ffffff 100%)'):
        ui.html('<div style="display:inline-flex;align-items:center;gap:8px;'
                'padding:6px 14px;background:#eff6ff;border:1px solid #bfdbfe;'
                'border-radius:999px;font-size:13px;font-weight:600;color:#1d4ed8;'
                'margin-bottom:24px;">✨ ساده • سریع • رایگان</div>')
        ui.label('پولت رو هوشمندانه\nمدیریت کن').style(
            'font-size:clamp(2.2rem,5vw,3.5rem);font-weight:800;color:#0f172a;'
            'line-height:1.25;max-width:800px;white-space:pre-line')
        ui.label(
            'ثبت آسان درآمد و هزینه، تحلیل دقیق الگوهای خرج، بودجه‌بندی هوشمند '
            'و نمودارهای تعاملی — همه در یک اپ ساده و فارسی.'
        ).style('font-size:clamp(1rem,2vw,1.15rem);color:#475569;max-width:600px;'
                'line-height:1.9;margin:20px 0 32px')
        with ui.row().classes('items-center justify-center gap-3 flex-wrap'):
            if user:
                ui.button('ورود به داشبورد', icon='arrow_back',
                          on_click=lambda: ui.navigate.to('/app')) \
                    .props('color=primary unelevated size=lg') \
                    .style('padding:12px 28px;font-size:15px')
            else:
                ui.button('شروع رایگان', icon='rocket_launch',
                          on_click=lambda: ui.navigate.to('/signup')) \
                    .props('color=primary unelevated size=lg') \
                    .style('padding:12px 28px;font-size:15px')
                ui.button('ورود', icon='login',
                          on_click=lambda: ui.navigate.to('/login')) \
                    .props('outline color=primary size=lg') \
                    .style('padding:12px 28px;font-size:15px')

    # --- FEATURES ---
    with ui.column().classes('w-full items-center').style(
            'padding:80px 24px;max-width:1100px;margin:0 auto'):
        ui.label('همه ابزارها در یک جا').style(
            'font-size:clamp(1.7rem,3.5vw,2.3rem);font-weight:700;color:#0f172a;'
            'margin-bottom:12px')
        ui.label('برای اینکه بتونی مالی شخصیت رو بهتر بشناسی و مدیریت کنی').style(
            'font-size:1rem;color:#64748b;margin-bottom:48px;max-width:560px;'
            'text-align:center;line-height:1.8')
        features = [
            ('receipt_long', 'ثبت سریع تراکنش',
             'در چند ثانیه درآمد و هزینه رو با تاریخ شمسی ثبت کن', '#3b82f6'),
            ('analytics', 'تحلیل و گزارش',
             'الگوهای خرج، پرخرج‌ترین روزها و درصد پس‌انداز رو ببین', '#10b981'),
            ('savings', 'بودجه‌بندی هوشمند',
             'سقف ماهانه تعیین کن و هشدار رد شدن از بودجه بگیر', '#f59e0b'),
            ('pie_chart', 'نمودارهای تعاملی',
             'ترکیب هزینه‌ها و روند ۶ ماه اخیر با نمودارهای زیبا', '#8b5cf6'),
            ('category', 'دسته‌بندی سفارشی',
             'دسته‌های خودت رو بساز و هزینه‌ها رو مرتب کن', '#ef4444'),
            ('download', 'خروجی CSV',
             'همه تراکنش‌ها رو یه فایل برای اکسل دانلود کن', '#06b6d4'),
        ]
        with ui.element('div').classes('grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6 w-full'):
            for icon, title, desc, color in features:
                with ui.element('div').classes('feature-card'):
                    with ui.element('div').classes('feature-icon').style(
                            f'background:{color}15;color:{color}'):
                        ui.icon(icon).style(f'color:{color};font-size:26px')
                    ui.label(title).style(
                        'font-size:1.1rem;font-weight:600;color:#0f172a;margin-bottom:8px')
                    ui.label(desc).style('font-size:0.9rem;color:#64748b;line-height:1.7')

    # --- HOW IT WORKS ---
    with ui.column().classes('w-full items-center').style(
            'padding:80px 24px;background:#f8fafc'):
        ui.label('در ۳ قدم شروع کن').style(
            'font-size:clamp(1.7rem,3.5vw,2.3rem);font-weight:700;color:#0f172a;'
            'margin-bottom:48px')
        steps = [
            ('1', 'ثبت‌نام کن', 'یک حساب کاربری رایگان بساز و وارد شو'),
            ('2', 'تراکنش‌ها رو ثبت کن', 'درآمدها و هزینه‌هات رو دسته‌بندی کن'),
            ('3', 'تحلیل کن', 'گزارش‌ها و نمودارها رو ببین و بودجه‌بندی کن'),
        ]
        with ui.element('div').classes('grid grid-cols-1 md:grid-cols-3 gap-8 max-w-4xl w-full'):
            for num, title, desc in steps:
                with ui.column().classes('items-center text-center').style('padding:16px'):
                    ui.html(
                        f'<div style="width:56px;height:56px;border-radius:50%;'
                        f'background:linear-gradient(135deg,#3b82f6,#2563eb);color:white;'
                        f'display:flex;align-items:center;justify-content:center;'
                        f'font-size:22px;font-weight:700;margin-bottom:16px;'
                        f'box-shadow:0 8px 20px rgba(59,130,246,0.3)">{num}</div>')
                    ui.label(title).style(
                        'font-size:1.1rem;font-weight:600;color:#0f172a;margin-bottom:8px')
                    ui.label(desc).style('font-size:0.9rem;color:#64748b;line-height:1.7')

    # --- CTA ---
    if not user:
        with ui.column().classes('w-full items-center text-center').style('padding:80px 24px'):
            with ui.card().classes('!p-10 md:!p-14 w-full max-w-2xl').style(
                    'background:linear-gradient(135deg,#1e40af 0%,#3b82f6 100%);'
                    'border-radius:24px;box-shadow:0 20px 50px rgba(30,64,175,0.3)'):
                ui.label('همین حالا شروع کن').style(
                    'font-size:clamp(1.6rem,3vw,2rem);font-weight:700;color:white;'
                    'margin-bottom:12px')
                ui.label('رایگان ثبت‌نام کن و اولین تراکنشت رو ثبت کن').style(
                    'font-size:1rem;color:rgba(255,255,255,0.85);'
                    'margin-bottom:24px;line-height:1.7')
                ui.button('ثبت‌نام رایگان', icon='person_add',
                          on_click=lambda: ui.navigate.to('/signup')) \
                    .props('color=white text-color=primary unelevated size=lg') \
                    .style('padding:12px 28px;font-size:15px;font-weight:600')

    # --- FOOTER ---
    with ui.element('footer').classes('w-full text-center').style(
            'padding:32px 24px;border-top:1px solid #e2e8f0;background:white'):
        ui.label('توسعه دهنده : پویا طاعتی').style(
            'font-size:13px;color:#94a3b8')

# ============================================================
# LOGIN
# ============================================================
@ui.page('/login')
def login_page():
    if current_user():
        ui.navigate.to('/app')
        return
    head()
    with ui.column().classes('w-full items-center justify-center').style(
            'min-height:100vh;padding:24px;'
            'background:linear-gradient(135deg,#f0f9ff 0%,#e0f2fe 100%)'):
        with ui.card().classes('w-full').style(
                'max-width:420px;padding:40px 32px;border-radius:20px;'
                'box-shadow:0 20px 60px rgba(0,0,0,0.1);border:1px solid #e2e8f0'):
            with ui.column().classes('w-full items-center').style(
                    'gap:8px;margin-bottom:28px'):
                ui.icon('account_balance_wallet').style('font-size:44px;color:#3b82f6')
                ui.label('خوش برگشتی 👋').style(
                    'font-size:1.5rem;font-weight:700;color:#0f172a')
                ui.label('وارد حساب کاربری‌ت شو').style(
                    'font-size:0.9rem;color:#64748b')

            username = ui.input('نام کاربری').classes('w-full').props('outlined')
            password = ui.input('رمز عبور', password=True, password_toggle_button=True) \
                .classes('w-full').props('outlined')

            def do_login():
                u = (username.value or '').strip()
                p = password.value or ''
                if not u or not p:
                    ui.notify('نام کاربری و رمز عبور رو وارد کن',
                              type='warning', position='top'); return
                with db() as c:
                    r = c.execute('SELECT id, password_hash FROM users WHERE username=?',
                                  (u,)).fetchone()
                if not r or not verify_pw(p, r['password_hash']):
                    ui.notify('نام کاربری یا رمز عبور اشتباهه',
                              type='negative', position='top'); return
                app.storage.user['user_id'] = r['id']
                ui.notify('خوش اومدی!', type='positive', position='top')
                ui.navigate.to('/app')

            username.on('keydown.enter', lambda: password.run_method('focus'))
            password.on('keydown.enter', do_login)
            ui.button('ورود', icon='login', on_click=do_login) \
                .props('color=primary unelevated').classes('w-full') \
                .style('margin-top:8px;padding:10px;font-size:15px')

            with ui.row().classes('w-full justify-center').style(
                    'margin-top:16px;gap:4px;font-size:0.9rem;color:#64748b'):
                ui.label('حساب نداری؟')
                ui.link('ثبت‌نام کن', '/signup').style(
                    'color:#3b82f6;font-weight:600;text-decoration:none')

            with ui.row().classes('w-full justify-center').style('margin-top:12px'):
                ui.link('← بازگشت به صفحه اصلی', '/').style(
                    'color:#94a3b8;font-size:0.85rem;text-decoration:none')

# ============================================================
# SIGNUP
# ============================================================
@ui.page('/signup')
def signup_page():
    if current_user():
        ui.navigate.to('/app')
        return
    head()
    with ui.column().classes('w-full items-center justify-center').style(
            'min-height:100vh;padding:24px;'
            'background:linear-gradient(135deg,#f0f9ff 0%,#e0f2fe 100%)'):
        with ui.card().classes('w-full').style(
                'max-width:460px;padding:40px 32px;border-radius:20px;'
                'box-shadow:0 20px 60px rgba(0,0,0,0.1);border:1px solid #e2e8f0'):
            with ui.column().classes('w-full items-center').style(
                    'gap:8px;margin-bottom:28px'):
                ui.icon('person_add').style('font-size:44px;color:#3b82f6')
                ui.label('حساب کاربری بساز').style(
                    'font-size:1.5rem;font-weight:700;color:#0f172a')
                ui.label('رایگان و بدون نیاز به کارت بانکی').style(
                    'font-size:0.9rem;color:#64748b')

            username = ui.input('نام کاربری').classes('w-full').props('outlined')
            email = ui.input('ایمیل').classes('w-full').props('outlined')
            password = ui.input('رمز عبور', password=True, password_toggle_button=True) \
                .classes('w-full').props('outlined')
            password2 = ui.input('تکرار رمز عبور', password=True, password_toggle_button=True) \
                .classes('w-full').props('outlined')

            def do_signup():
                u = (username.value or '').strip()
                e = (email.value or '').strip()
                p = password.value or ''
                p2 = password2.value or ''
                if not u or not e or not p:
                    ui.notify('همه فیلدها رو پر کن', type='warning', position='top'); return
                if not re.match(r'^[a-zA-Z0-9_آ-ی]{3,20}$', u):
                    ui.notify('نام کاربری ۳ تا ۲۰ کاراکتر و فقط حروف/عدد/_',
                              type='warning', position='top'); return
                if not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', e):
                    ui.notify('ایمیل معتبر نیست', type='warning', position='top'); return
                if len(p) < 8:
                    ui.notify('رمز عبور باید حداقل ۸ کاراکتر باشه',
                              type='warning', position='top'); return
                if p != p2:
                    ui.notify('رمزها با هم نمی‌خونن', type='warning', position='top'); return
                try:
                    with db() as c:
                        c.execute('INSERT INTO users (username, email, password_hash) VALUES (?,?,?)',
                                  (u, e, hash_pw(p)))
                        new_id = c.execute('SELECT last_insert_rowid()').fetchone()[0]
                except sqlite3.IntegrityError as ex:
                    msg = 'این نام کاربری قبلاً گرفته شده' if 'username' in str(ex) \
                        else ('این ایمیل قبلاً ثبت شده' if 'email' in str(ex) else 'خطا در ثبت‌نام')
                    ui.notify(msg, type='negative', position='top'); return
                adopt_orphaned_data(new_id)
                app.storage.user['user_id'] = new_id
                ui.notify('🎉 خوش اومدی!', type='positive', position='top')
                ui.navigate.to('/app')

            password2.on('keydown.enter', do_signup)
            ui.button('ثبت‌نام', icon='person_add', on_click=do_signup) \
                .props('color=primary unelevated').classes('w-full') \
                .style('margin-top:8px;padding:10px;font-size:15px')

            with ui.row().classes('w-full justify-center').style(
                    'margin-top:16px;gap:4px;font-size:0.9rem;color:#64748b'):
                ui.label('حساب داری؟')
                ui.link('وارد شو', '/login').style(
                    'color:#3b82f6;font-weight:600;text-decoration:none')
            with ui.row().classes('w-full justify-center').style('margin-top:12px'):
                ui.link('← بازگشت به صفحه اصلی', '/').style(
                    'color:#94a3b8;font-size:0.85rem;text-decoration:none')

# ============================================================
# MAIN APP (protected + multi-user)
# ============================================================
@ui.page('/app')
def app_page():
    if not require_login():
        return
    head()

    user = current_user()
    UID = user['id']

    state = {'search': '', 'type': 'all', 'cat': 'all'}

    def setting(k, d=''):
        with db() as c:
            r = c.execute('SELECT value FROM settings WHERE user_id=? AND key=?',
                          (UID, k)).fetchone()
        return r['value'] if r else d

    def set_setting(k, v):
        with db() as c:
            c.execute('INSERT OR REPLACE INTO settings VALUES (?,?,?)', (UID, k, v))

    state['currency'] = setting('currency', 'تومان')

    dark = ui.dark_mode()
    if setting('theme', 'light') == 'dark':
        dark.enable()

    # ---------- queries (همه با user_id) ----------
    def fetch():
        sql = 'SELECT * FROM tx WHERE user_id=?'
        p = [UID]
        if state['type'] != 'all':
            sql += ' AND type=?'; p.append(state['type'])
        if state['cat'] != 'all':
            sql += ' AND category=?'; p.append(state['cat'])
        if state['search']:
            sql += ' AND title LIKE ?'; p.append(f'%{state["search"]}%')
        sql += ' ORDER BY date DESC, id DESC'
        with db() as c:
            return [dict(r) for r in c.execute(sql, p).fetchall()]

    def totals(t_from=None, t_to=None):
        q_inc = "SELECT COALESCE(SUM(amount),0) FROM tx WHERE user_id=? AND type='income'"
        q_exp = "SELECT COALESCE(SUM(amount),0) FROM tx WHERE user_id=? AND type='expense'"
        p_inc, p_exp = [UID], [UID]
        if t_from:
            q_inc += ' AND date>=?'; p_inc.append(t_from)
            q_exp += ' AND date>=?'; p_exp.append(t_from)
        if t_to:
            q_inc += ' AND date<?'; p_inc.append(t_to)
            q_exp += ' AND date<?'; p_exp.append(t_to)
        with db() as c:
            inc = c.execute(q_inc, p_inc).fetchone()[0]
            exp = c.execute(q_exp, p_exp).fetchone()[0]
        return inc, exp, inc - exp

    def cat_breakdown(typ='expense', t_from=None, t_to=None):
        sql = "SELECT category, SUM(amount) t FROM tx WHERE user_id=? AND type=?"
        p = [UID, typ]
        if t_from:
            sql += ' AND date>=?'; p.append(t_from)
        if t_to:
            sql += ' AND date<?'; p.append(t_to)
        sql += ' GROUP BY category ORDER BY t DESC'
        with db() as c:
            return [(r['category'], r['t']) for r in c.execute(sql, p).fetchall()]

    def monthly_trend(months=6):
        today = date.today()
        out = []
        for i in range(months - 1, -1, -1):
            y, m = today.year, today.month - i
            while m <= 0:
                m += 12; y -= 1
            first = date(y, m, 1)
            nxt = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
            inc, exp, _ = totals(first.isoformat(), nxt.isoformat())
            label = jdatetime.date.fromgregorian(date=first).strftime('%m/%y') \
                if HAS_JALALI else first.strftime('%m/%y')
            out.append({'label': label, 'income': inc, 'expense': exp})
        return out

    def get_budgets():
        with db() as c:
            return {r['category']: r['amount'] for r in c.execute(
                'SELECT category, amount FROM budgets WHERE user_id=?', (UID,)).fetchall()}

    def set_budget(cat, amount):
        with db() as c:
            if amount and amount > 0:
                c.execute('INSERT OR REPLACE INTO budgets VALUES (?,?,?)',
                          (UID, cat, amount))
            else:
                c.execute('DELETE FROM budgets WHERE user_id=? AND category=?', (UID, cat))

    def spent_in_month(category, t_from, t_to):
        with db() as c:
            return c.execute(
                "SELECT COALESCE(SUM(amount),0) FROM tx "
                "WHERE user_id=? AND type='expense' AND category=? AND date>=? AND date<?",
                (UID, category, t_from, t_to)).fetchone()[0]

    # ---------- refreshables ----------
    @ui.refreshable
    def stats_bar():
        inc, exp, bal = totals()
        _, exp_m, _ = totals(*month_range(0))
        with ui.row().classes('w-full gap-3 flex-wrap'):
            for label, val, cls in [('درآمد کل', inc, 'text-green-600'),
                                    ('هزینه کل', exp, 'text-red-600'),
                                    ('موجودی', bal, 'text-blue-600'),
                                    ('هزینه این ماه', exp_m, 'text-orange-600')]:
                with ui.card().classes('flex-1 min-w-[140px] !p-4'):
                    ui.label(label).classes('text-xs text-gray-500')
                    ui.label(fa(val)).classes(f'num text-lg font-bold {cls}')

    @ui.refreshable
    def quick_add():
        with ui.card().classes('w-full !p-4'):
            ui.label('افزودن تراکنش').classes('text-sm font-semibold mb-3')
            type_sel = ui.toggle({'expense': 'هزینه', 'income': 'درآمد'}, value='expense') \
                .props('spread no-caps unelevated').classes('w-full mb-3')
            with ui.row().classes('w-full gap-2 flex-wrap items-end'):
                title_in = ui.input('عنوان').classes('flex-1 min-w-[150px]').props('outlined dense')
                amount_in = ui.number('مبلغ', min=0, format='%.0f').classes('w-32').props('outlined dense')
                init_cats = cats('expense')
                cat_in = ui.select(init_cats, label='دسته',
                                   value=init_cats[0] if init_cats else None) \
                    .classes('w-32').props('outlined dense options-dense')
                date_in = ui.input('تاریخ', value=today_str()).classes('w-32').props('outlined dense')

            def on_type():
                new = cats(type_sel.value)
                cat_in.set_options(new)
                cat_in.value = new[0] if new else None
            type_sel.on_value_change(on_type)

            def save():
                t = (title_in.value or '').strip()
                if not t:
                    ui.notify('عنوان الزامی است', type='warning', position='top'); return
                if not amount_in.value or amount_in.value <= 0:
                    ui.notify('مبلغ نامعتبر است', type='warning', position='top'); return
                iso = parse_date(date_in.value)
                if not iso:
                    ui.notify('تاریخ نامعتبر', type='warning', position='top'); return
                with db() as c:
                    c.execute('INSERT INTO tx (user_id,title,amount,type,category,date) '
                              'VALUES (?,?,?,?,?,?)',
                              (UID, t, amount_in.value, type_sel.value, cat_in.value, iso))
                title_in.value = ''
                amount_in.value = None
                ui.notify('ذخیره شد', type='positive', position='top')
                _warn_if_budget(type_sel.value, cat_in.value, iso)
                refresh_all()

            ui.button('ثبت', icon='check', on_click=save) \
                .props('color=primary unelevated').classes('mt-3')

    @ui.refreshable
    def charts():
        with ui.row().classes('w-full gap-3 flex-wrap'):
            with ui.card().classes('flex-1 min-w-[280px] !p-4'):
                ui.label('هزینه‌ها بر اساس دسته').classes('text-sm font-semibold mb-2')
                data = cat_breakdown('expense')
                if data:
                    ui.echart({
                        'tooltip': {'trigger': 'item',
                                    'valueFormatter': 'v => v.toLocaleString("fa-IR")'},
                        'legend': {'bottom': 0, 'textStyle': {'fontSize': 10}},
                        'series': [{'type': 'pie', 'radius': ['45%', '70%'],
                                    'label': {'show': False},
                                    'data': [{'name': c, 'value': v} for c, v in data]}],
                    }).style('height:240px;font-family:Vazirmatn')
                else:
                    ui.label('داده‌ای نیست').classes(
                        'text-xs text-gray-400 text-center py-8 w-full')
            with ui.card().classes('flex-1 min-w-[280px] !p-4'):
                ui.label('روند ۶ ماه اخیر').classes('text-sm font-semibold mb-2')
                trend = monthly_trend()
                ui.echart({
                    'tooltip': {'trigger': 'axis'},
                    'legend': {'top': 0, 'textStyle': {'fontSize': 10}},
                    'grid': {'left': 50, 'right': 20, 'bottom': 25, 'top': 35},
                    'xAxis': {'type': 'category', 'data': [t['label'] for t in trend],
                              'axisLabel': {'fontSize': 10}},
                    'yAxis': {'type': 'value', 'axisLabel': {'fontSize': 10}},
                    'series': [
                        {'name': 'درآمد', 'type': 'line', 'smooth': True,
                         'data': [t['income'] for t in trend],
                         'itemStyle': {'color': '#10b981'}},
                        {'name': 'هزینه', 'type': 'line', 'smooth': True,
                         'data': [t['expense'] for t in trend],
                         'itemStyle': {'color': '#ef4444'}},
                    ],
                }).style('height:240px;font-family:Vazirmatn')

    @ui.refreshable
    def tx_list():
        rows = fetch()
        if not rows:
            ui.label('تراکنشی ثبت نشده').classes(
                'text-gray-400 text-sm text-center w-full py-8')
            return
        with ui.column().classes('w-full gap-2'):
            for r in rows:
                with ui.card().classes('w-full !p-3'):
                    with ui.row().classes('w-full items-center no-wrap gap-2'):
                        ui.icon('arrow_upward' if r['type'] == 'income' else 'arrow_downward') \
                            .classes('text-lg ' + ('text-green-600' if r['type'] == 'income' else 'text-red-600'))
                        with ui.column().classes('flex-1 gap-0'):
                            ui.label(r['title']).classes('text-sm font-medium')
                            ui.label(f"{r['category']} · {to_jal(r['date'])}") \
                                .classes('text-xs text-gray-500')
                        ui.label(fa(r['amount'])) \
                            .classes('num text-sm font-bold ' +
                                     ('text-green-600' if r['type'] == 'income' else 'text-red-600'))
                        ui.button(icon='edit',
                                  on_click=lambda rid=r['id']: edit_dialog(rid)) \
                            .props('flat round dense size=sm color=grey-6')
                        ui.button(icon='delete',
                                  on_click=lambda rid=r['id']: delete_dialog(rid)) \
                            .props('flat round dense size=sm color=grey-6')

    @ui.refreshable
    def analysis():
        f0, t0 = month_range(0)
        f1, t1 = month_range(-1)
        inc_m, exp_m, bal_m = totals(f0, t0)
        inc_p, exp_p, _ = totals(f1, t1)
        if exp_p > 0:
            diff = (exp_m - exp_p) / exp_p * 100
            diff_str = f'{fa(int(abs(diff)))}٪ ' + ('بیشتر' if diff > 0 else 'کمتر')
            diff_cls = 'text-red-600' if diff > 0 else 'text-green-600'
            diff_icon = 'trending_up' if diff > 0 else 'trending_down'
        else:
            diff_str, diff_cls, diff_icon = 'ماه قبل داده‌ای نبود', 'text-gray-400', 'remove'
        days_passed = date.today().day
        avg_daily = exp_m / days_passed if days_passed else 0
        save_rate = ((inc_m - exp_m) / inc_m * 100) if inc_m > 0 else 0
        with db() as c:
            busy = c.execute(
                "SELECT date, SUM(amount) s FROM tx WHERE user_id=? AND type='expense' "
                "AND date>=? AND date<? GROUP BY date ORDER BY s DESC LIMIT 1",
                (UID, f0, t0)).fetchone()
        busy_day = to_jal(busy['date']) if busy else '—'
        busy_amt = busy['s'] if busy else 0

        with ui.row().classes('w-full gap-3 flex-wrap'):
            for icon, label, val, sub, cls in [
                (diff_icon, 'هزینه این ماه', fa(exp_m), diff_str, 'text-red-600'),
                ('calendar_today', 'میانگین روزانه', fa(avg_daily),
                 f'در {fa(days_passed)} روز گذشته', 'text-orange-600'),
                ('savings', 'درصد پس‌انداز', f'{fa(int(save_rate))}٪',
                 f'تراز: {fa(bal_m)}', 'text-blue-600'),
                ('event_busy', 'پرخرج‌ترین روز', fa(busy_amt), busy_day, 'text-gray-800'),
            ]:
                with ui.card().classes('flex-1 min-w-[180px] !p-4'):
                    with ui.row().classes('items-center gap-2 no-wrap'):
                        ui.icon(icon).classes('text-lg text-gray-400')
                        with ui.column().classes('gap-0 flex-1'):
                            ui.label(label).classes('text-xs text-gray-500')
                            ui.label(val).classes(f'num text-lg font-bold {cls}')
                            ui.label(sub).classes('text-xs text-gray-400')

        with ui.row().classes('w-full gap-3 flex-wrap'):
            with ui.card().classes('flex-1 min-w-[280px] !p-4'):
                ui.label('۵ هزینه بزرگ').classes('text-sm font-semibold mb-3')
                with db() as c:
                    top = c.execute(
                        "SELECT title, amount FROM tx WHERE user_id=? AND type='expense' "
                        "ORDER BY amount DESC LIMIT 5", (UID,)).fetchall()
                if top:
                    max_amt = top[0]['amount'] or 1
                    for r in top:
                        with ui.column().classes('w-full gap-1 mb-2'):
                            with ui.row().classes('w-full justify-between no-wrap items-center'):
                                ui.label(r['title']).classes('text-xs font-medium truncate flex-1')
                                ui.label(fa(r['amount'])).classes('num text-xs font-bold text-red-600')
                            ui.linear_progress(value=r['amount'] / max_amt,
                                               show_value=False, size='4px') \
                                .props('color=red-5 rounded')
                else:
                    ui.label('داده‌ای نیست').classes('text-xs text-gray-400 text-center py-4 w-full')

            with ui.card().classes('flex-1 min-w-[280px] !p-4'):
                ui.label('وضعیت بودجه این ماه').classes('text-sm font-semibold mb-3')
                budgets = get_budgets()
                if budgets:
                    for cat, limit in budgets.items():
                        spent = spent_in_month(cat, f0, t0)
                        pct = min(100, (spent / limit * 100) if limit else 0)
                        color = 'positive' if pct < 75 else ('warning' if pct < 100 else 'negative')
                        with ui.column().classes('w-full gap-1 mb-3'):
                            with ui.row().classes('w-full justify-between no-wrap items-center'):
                                ui.label(cat).classes('text-xs font-medium')
                                ui.label(f'{fa(spent)} / {fa(limit)}') \
                                    .classes('num text-xs text-gray-500')
                            ui.linear_progress(value=pct / 100, show_value=False, size='6px') \
                                .props(f'color={color} rounded')
                else:
                    ui.label('بودجه‌ای تنظیم نشده — از تنظیمات اضافه کنید') \
                        .classes('text-xs text-gray-400 text-center py-4 w-full')

        with ui.card().classes('w-full !p-4'):
            ui.label('مقایسه درآمد و هزینه به تفکیک دسته').classes('text-sm font-semibold mb-3')
            inc_data, exp_data = cat_breakdown('income'), cat_breakdown('expense')
            all_c = list({c for c, _ in inc_data + exp_data})
            if all_c:
                inc_map, exp_map = dict(inc_data), dict(exp_data)
                ui.echart({
                    'tooltip': {'trigger': 'axis'},
                    'legend': {'top': 0, 'textStyle': {'fontSize': 10}},
                    'grid': {'left': 50, 'right': 20, 'bottom': 70, 'top': 35},
                    'xAxis': {'type': 'category', 'data': all_c,
                              'axisLabel': {'fontSize': 10, 'rotate': 30}},
                    'yAxis': {'type': 'value', 'axisLabel': {'fontSize': 10}},
                    'series': [
                        {'name': 'درآمد', 'type': 'bar',
                         'data': [inc_map.get(c, 0) for c in all_c],
                         'itemStyle': {'color': '#10b981'}},
                        {'name': 'هزینه', 'type': 'bar',
                         'data': [exp_map.get(c, 0) for c in all_c],
                         'itemStyle': {'color': '#ef4444'}},
                    ],
                }).style('height:300px;font-family:Vazirmatn')
            else:
                ui.label('داده‌ای نیست').classes('text-xs text-gray-400 text-center py-8 w-full')

    @ui.refreshable
    def settings_view():
        with ui.card().classes('w-full !p-4'):
            ui.label('عمومی').classes('text-sm font-semibold mb-3')
            with ui.row().classes('w-full gap-3 items-end flex-wrap'):
                cur_sel = ui.select(['تومان', 'ریال', 'دلار'],
                                    value=state['currency'], label='واحد پول') \
                    .classes('w-32').props('outlined dense options-dense')

                def set_cur(e):
                    state['currency'] = e.value
                    set_setting('currency', e.value)
                    ui.notify('ذخیره شد', type='positive', position='top')
                    refresh_all()
                cur_sel.on_value_change(set_cur)

                def export_csv():
                    with db() as c:
                        rows = c.execute('SELECT * FROM tx WHERE user_id=? ORDER BY date DESC',
                                         (UID,)).fetchall()
                    buf = io.StringIO()
                    w = csv.writer(buf)
                    w.writerow(['عنوان', 'مبلغ', 'نوع', 'دسته', 'تاریخ'])
                    for r in rows:
                        w.writerow([r['title'], r['amount'],
                                    'درآمد' if r['type'] == 'income' else 'هزینه',
                                    r['category'], to_jal(r['date'])])
                    ui.download(buf.getvalue().encode('utf-8-sig'), 'transactions.csv')

                ui.button('دانلود CSV', icon='download', on_click=export_csv) \
                    .props('outline color=primary')

        with ui.card().classes('w-full !p-4'):
            ui.label('دسته‌بندی‌ها').classes('text-sm font-semibold mb-3')
            with db() as c:
                rows = c.execute('SELECT * FROM cats ORDER BY type, name').fetchall()
            with ui.column().classes('w-full gap-1'):
                for r in rows:
                    with ui.row().classes('w-full items-center no-wrap gap-2 py-1'):
                        ui.icon('circle').classes(
                            'text-xs ' + ('text-green-500' if r['type'] == 'income' else 'text-red-400'))
                        ui.label(r['name']).classes('text-sm flex-1')
                        ui.label('درآمد' if r['type'] == 'income' else 'هزینه') \
                            .classes('text-xs text-gray-400')

                        def make_del(name=r['name']):
                            def f():
                                with db() as c:
                                    c.execute('DELETE FROM cats WHERE name=?', (name,))
                                settings_view.refresh(); quick_add.refresh()
                                ui.notify('حذف شد', type='positive', position='top')
                            return f
                        ui.button(icon='delete', on_click=make_del()) \
                            .props('flat round dense size=sm color=grey-6')

            with ui.row().classes('w-full gap-2 items-end mt-3'):
                new_cat = ui.input('دسته جدید').classes('flex-1').props('outlined dense')
                new_typ = ui.select({'expense': 'هزینه', 'income': 'درآمد'},
                                    value='expense').classes('w-24') \
                    .props('outlined dense options-dense')

                def add_cat():
                    n = (new_cat.value or '').strip()
                    if not n:
                        return
                    with db() as c:
                        c.execute('INSERT OR IGNORE INTO cats VALUES (?,?)', (n, new_typ.value))
                    new_cat.value = ''
                    settings_view.refresh(); quick_add.refresh()
                    ui.notify('اضافه شد', type='positive', position='top')

                ui.button(icon='add', on_click=add_cat) \
                    .props('color=primary unelevated dense')

        with ui.card().classes('w-full !p-4'):
            ui.label('بودجه ماهانه').classes('text-sm font-semibold mb-3')
            budgets = get_budgets()
            if budgets:
                for cat, amt in budgets.items():
                    with ui.row().classes('w-full items-center no-wrap gap-2 py-1'):
                        ui.label(cat).classes('text-sm flex-1')
                        ui.label(fa(amt)).classes('num text-xs text-gray-500')

                        def make_bdel(c=cat):
                            def f():
                                set_budget(c, 0)
                                settings_view.refresh(); analysis.refresh()
                                ui.notify('حذف شد', type='positive', position='top')
                            return f
                        ui.button(icon='delete', on_click=make_bdel()) \
                            .props('flat round dense size=sm color=grey-6')

            with ui.row().classes('w-full gap-2 items-end mt-3'):
                b_cat = ui.select(cats('expense'), label='دسته') \
                    .classes('flex-1').props('outlined dense options-dense')
                b_amt = ui.number('سقف', min=0, format='%.0f') \
                    .classes('w-32').props('outlined dense')

                def save_budget():
                    if not b_cat.value or not b_amt.value:
                        return
                    set_budget(b_cat.value, b_amt.value)
                    b_amt.value = None
                    settings_view.refresh(); analysis.refresh()
                    ui.notify('ذخیره شد', type='positive', position='top')

                ui.button(icon='add', on_click=save_budget) \
                    .props('color=primary unelevated dense')

    # ---------- warning بودجه ----------
    def _warn_if_budget(trans_type, category, iso):
        if trans_type != 'expense':
            return
        budgets = get_budgets()
        if category not in budgets:
            return
        d = datetime.strptime(iso, '%Y-%m-%d').date()
        first = d.replace(day=1)
        nxt = date(d.year + 1, 1, 1) if d.month == 12 else date(d.year, d.month + 1, 1)
        spent = spent_in_month(category, first.isoformat(), nxt.isoformat())
        if spent > budgets[category]:
            ui.notify(f'⚠️ بودجه «{category}» رد شد', type='warning',
                      position='top', timeout=4000)

    # ---------- dialogs ----------
    def add_dialog():
        with ui.dialog() as d, ui.card().classes('w-[420px] max-w-[92vw] !p-4 gap-3'):
            ui.label('تراکنش جدید').classes('text-base font-bold')
            typ = ui.toggle({'expense': 'هزینه', 'income': 'درآمد'}, value='expense') \
                .props('spread no-caps unelevated').classes('w-full')
            title = ui.input('عنوان').classes('w-full').props('outlined dense')
            amount = ui.number('مبلغ', min=0, format='%.0f').classes('w-full').props('outlined dense')
            init_c = cats('expense')
            cat = ui.select(init_c, label='دسته', value=init_c[0] if init_c else None) \
                .classes('w-full').props('outlined dense options-dense')
            d_inp = ui.input('تاریخ', value=today_str()).classes('w-full').props('outlined dense')

            def on_type():
                new = cats(typ.value)
                cat.set_options(new)
                cat.value = new[0] if new else None
            typ.on_value_change(on_type)

            def save():
                t = (title.value or '').strip()
                if not t:
                    ui.notify('عنوان الزامی است', type='warning', position='top'); return
                if not amount.value or amount.value <= 0:
                    ui.notify('مبلغ نامعتبر', type='warning', position='top'); return
                iso = parse_date(d_inp.value)
                if not iso:
                    ui.notify('تاریخ نامعتبر', type='warning', position='top'); return
                with db() as c:
                    c.execute('INSERT INTO tx (user_id,title,amount,type,category,date) '
                              'VALUES (?,?,?,?,?,?)',
                              (UID, t, amount.value, typ.value, cat.value, iso))
                d.close()
                ui.notify('ذخیره شد', type='positive', position='top')
                _warn_if_budget(typ.value, cat.value, iso)
                refresh_all()

            with ui.row().classes('w-full justify-end gap-2'):
                ui.button('انصراف', on_click=d.close).props('flat color=grey-7')
                ui.button('ذخیره', icon='check', on_click=save).props('color=primary unelevated')
        d.open()

    def edit_dialog(tx_id):
        with db() as c:
            r = c.execute('SELECT * FROM tx WHERE id=? AND user_id=?',
                          (tx_id, UID)).fetchone()
        if not r:
            return
        r = dict(r)
        with ui.dialog() as d, ui.card().classes('w-[420px] max-w-[92vw] !p-4 gap-3'):
            ui.label('ویرایش تراکنش').classes('text-base font-bold')
            typ = ui.toggle({'expense': 'هزینه', 'income': 'درآمد'}, value=r['type']) \
                .props('spread no-caps unelevated').classes('w-full')
            title = ui.input('عنوان', value=r['title']).classes('w-full').props('outlined dense')
            amount = ui.number('مبلغ', value=r['amount'], min=0, format='%.0f') \
                .classes('w-full').props('outlined dense')
            cat = ui.select(cats(r['type']), label='دسته', value=r['category']) \
                .classes('w-full').props('outlined dense options-dense')
            d_inp = ui.input('تاریخ', value=to_jal(r['date'])).classes('w-full').props('outlined dense')

            def on_type():
                new = cats(typ.value)
                cat.set_options(new)
                if new:
                    cat.value = new[0]
            typ.on_value_change(on_type)

            def save():
                t = (title.value or '').strip()
                if not t:
                    ui.notify('عنوان الزامی است', type='warning', position='top'); return
                if not amount.value or amount.value <= 0:
                    ui.notify('مبلغ نامعتبر', type='warning', position='top'); return
                iso = parse_date(d_inp.value)
                if not iso:
                    ui.notify('تاریخ نامعتبر', type='warning', position='top'); return
                with db() as c:
                    c.execute('UPDATE tx SET title=?,amount=?,type=?,category=?,date=? '
                              'WHERE id=? AND user_id=?',
                              (t, amount.value, typ.value, cat.value, iso, tx_id, UID))
                d.close()
                ui.notify('ذخیره شد', type='positive', position='top')
                refresh_all()

            with ui.row().classes('w-full justify-end gap-2'):
                ui.button('انصراف', on_click=d.close).props('flat color=grey-7')
                ui.button('ذخیره', icon='check', on_click=save).props('color=primary unelevated')
        d.open()

    def delete_dialog(tx_id):
        with ui.dialog() as d, ui.card().classes('w-[360px] max-w-[92vw] !p-4 gap-3'):
            ui.label('حذف تراکنش؟').classes('text-base font-bold')
            ui.label('این عملیات قابل بازگشت نیست.').classes('text-sm text-gray-500')

            def do():
                with db() as c:
                    c.execute('DELETE FROM tx WHERE id=? AND user_id=?', (tx_id, UID))
                d.close()
                ui.notify('حذف شد', type='positive', position='top')
                refresh_all()

            with ui.row().classes('w-full justify-end gap-2'):
                ui.button('انصراف', on_click=d.close).props('flat color=grey-7')
                ui.button('حذف', on_click=do).props('color=negative unelevated')
        d.open()

    def refresh_all():
        stats_bar.refresh(); quick_add.refresh(); charts.refresh()
        tx_list.refresh(); analysis.refresh()

    # ---------- header ----------
    with ui.header().classes('items-center px-4 md:px-6').style('height:56px'):
        with ui.row().classes('w-full items-center no-wrap gap-2'):
            ui.icon('account_balance_wallet').classes('text-xl text-blue-600')
            ui.label('مدیریت مالی').classes('text-base font-bold')
            ui.space()
            ui.label(f'👤 {user["username"]}').classes('text-sm text-gray-600 hidden sm:block')

            def toggle_theme():
                if dark.value:
                    dark.disable(); set_setting('theme', 'light')
                else:
                    dark.enable(); set_setting('theme', 'dark')
            ui.button(icon='contrast', on_click=toggle_theme) \
                .props('flat round dense size=sm color=grey-7')

            def logout():
                app.storage.user.clear()
                ui.navigate.to('/')
            ui.button(icon='logout', on_click=logout) \
                .props('flat round dense size=sm color=grey-7').tooltip('خروج')

            ui.button(icon='add', on_click=add_dialog) \
                .props('color=primary unelevated dense').tooltip('تراکنش جدید')

    # ---------- content ----------
    with ui.column().classes('w-full max-w-5xl mx-auto p-4 gap-4'):
        with ui.tabs().props('align=right mobile-arrows outside-arrows').classes('w-full') as tabs:
            ui.tab('dash', label='داشبورد', icon='dashboard')
            ui.tab('list', label='تراکنش‌ها', icon='receipt_long')
            ui.tab('analysis', label='تحلیل', icon='analytics')
            ui.tab('settings', label='تنظیمات', icon='settings')

        with ui.tab_panels(tabs, value='dash').props('keep-alive') \
                .classes('w-full bg-transparent'):
            with ui.tab_panel('dash').classes('!p-0'):
                with ui.column().classes('w-full gap-4'):
                    stats_bar(); quick_add(); charts()

            with ui.tab_panel('list').classes('!p-0'):
                with ui.column().classes('w-full gap-3'):
                    with ui.card().classes('w-full !p-3'):
                        with ui.row().classes('w-full gap-2 items-end flex-wrap'):
                            search_in = ui.input('جستجو...', value=state['search']) \
                                .classes('flex-1 min-w-[150px]') \
                                .props('outlined dense clearable')
                            search_in.on('keydown.enter',
                                         lambda: (state.update(search=search_in.value or ''),
                                                  tx_list.refresh()))
                            t_sel = ui.select({'all': 'همه', 'income': 'درآمد', 'expense': 'هزینه'},
                                              value=state['type'], label='نوع') \
                                .classes('w-28').props('outlined dense options-dense')
                            t_sel.on_value_change(
                                lambda e: (state.update(type=e.value), tx_list.refresh()))
                            c_sel = ui.select(['all'] + cats(), value=state['cat'], label='دسته') \
                                .classes('w-36').props('outlined dense options-dense')
                            c_sel.on_value_change(
                                lambda e: (state.update(cat=e.value), tx_list.refresh()))
                    tx_list()

            with ui.tab_panel('analysis').classes('!p-0'):
                with ui.column().classes('w-full gap-4'):
                    analysis()

            with ui.tab_panel('settings').classes('!p-0'):
                with ui.column().classes('w-full gap-4'):
                    settings_view()

    ui.button(icon='add', on_click=add_dialog) \
        .props('fab color=primary unelevated') \
        .style('position:fixed;bottom:24px;left:24px;z-index:999') \
        .tooltip('افزودن سریع')

# ============================================================
# RUN
# ============================================================
# ui.run(
#     title='مدیریت مالی',
#     port=8080,
#     reload=False,
#     favicon='💰',
#     storage_secret=STORAGE_SECRET,
# )

ui.run(
    title='مدیریت مالی',
    host='0.0.0.0',
    port=int(os.environ.get('PORT', 10000)),
    reload=False,
    favicon='💰',
    storage_secret=STORAGE_SECRET,
)
