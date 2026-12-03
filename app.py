# -*- coding: utf-8 -*-
import hmac
from io import BytesIO
import os
import re
import secrets
import sqlite3
import uuid
from functools import wraps
from pathlib import Path
from urllib.parse import urlparse

import click
from flask import (
    Flask, abort, flash, g, jsonify, redirect, render_template, request,
    send_file, session, url_for
)
from PIL import Image, UnidentifiedImageError
from werkzeug.security import check_password_hash, generate_password_hash

from database import (
    DATA_DIR, add_crop, connect, delete_crop, get_crop, get_nutrients,
    get_sources, groups, initialize, list_crops, update_crop
)

if os.environ.get('APP_ENV') == 'production' and not os.environ.get('SECRET_KEY'):
    raise RuntimeError('يجب ضبط SECRET_KEY في بيئة الإنتاج.')

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get('SECRET_KEY') or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=os.environ.get('APP_ENV') == 'production',
    SESSION_COOKIE_SAMESITE='Lax',
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,
    UPLOAD_FOLDER=str(DATA_DIR / 'uploads')
)
app.config['JSON_AS_ASCII'] = False
initialize()


def _is_api():
    return request.path.startswith('/api/')


def _error(message, status):
    return (jsonify({'error': message}), status) if _is_api() else (message, status)


@app.before_request
def load_user_and_enforce_csrf():
    user_id = session.get('user_id')
    g.user = None
    g.roles = set()
    if user_id:
        con = connect()
        try:
            row = con.execute(
                '''SELECT id, full_name, username, email, is_active FROM users
                   WHERE id = ?''', (user_id,)
            ).fetchone()
            if row and row['is_active']:
                g.user = dict(row)
                g.roles = {
                    item['name'] for item in con.execute(
                        '''SELECT r.name FROM roles r
                           JOIN user_roles ur ON ur.role_id = r.id
                           WHERE ur.user_id = ?''', (user_id,)
                    ).fetchall()
                }
            else:
                session.clear()
        finally:
            con.close()

    if 'csrf_token' not in session:
        session['csrf_token'] = secrets.token_urlsafe(32)
    if request.method in {'POST', 'PUT', 'PATCH', 'DELETE'}:
        supplied = request.headers.get('X-CSRF-Token') or request.form.get('csrf_token', '')
        if not hmac.compare_digest(str(session.get('csrf_token', '')), supplied):
            return _error('رمز حماية الطلب غير صالح. أعد تحميل الصفحة وحاول مجدداً.', 400)


@app.context_processor
def inject_session_context():
    return {
        'current_user': getattr(g, 'user', None),
        'current_roles': getattr(g, 'roles', set()),
        'csrf_token': session.get('csrf_token', '')
    }


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.user:
            if _is_api():
                return _error('يلزم تسجيل الدخول.', 401)
            return redirect(url_for('login', next=request.full_path))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if 'ADMIN' not in g.roles:
            return _error('ليس لديك صلاحية إدارة الموسوعة.', 403)
        return view(*args, **kwargs)
    return wrapped


def _json_data():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError('صيغة البيانات غير صالحة.')
    return data


def _number(value, label, required=False, minimum=None, maximum=None):
    if value in (None, ''):
        if required:
            raise ValueError(f'الحقل {label} مطلوب.')
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError(f'قيمة {label} غير صالحة.')
    if result != result or result in (float('inf'), float('-inf')):
        raise ValueError(f'قيمة {label} غير صالحة.')
    if minimum is not None and result < minimum:
        raise ValueError(f'يجب ألا تقل قيمة {label} عن {minimum}.')
    if maximum is not None and result > maximum:
        raise ValueError(f'يجب ألا تزيد قيمة {label} عن {maximum}.')
    return result


def _integer(value, label, required=False, minimum=0):
    if value in (None, ''):
        if required:
            raise ValueError(f'الحقل {label} مطلوب.')
        return None
    if isinstance(value, bool) or not re.fullmatch(r'\d{1,9}', str(value)):
        raise ValueError(f'يجب أن تكون قيمة {label} عدداً صحيحاً.')
    result = int(value)
    if result < minimum:
        raise ValueError(f'يجب ألا تقل قيمة {label} عن {minimum}.')
    return result


def _owned_field(con, field_id, user_id):
    return con.execute(
        'SELECT * FROM fields WHERE id = ? AND user_id = ?', (field_id, user_id)
    ).fetchone()


def _owned_plant(con, plant_id, user_id):
    return con.execute(
        'SELECT * FROM user_plants WHERE id = ? AND user_id = ?', (plant_id, user_id)
    ).fetchone()


def _log(con, user_id, action, entity_type='', entity_id='', details=''):
    con.execute(
        '''INSERT INTO activity_logs
           (user_id, action, entity_type, entity_id, details)
           VALUES (?, ?, ?, ?, ?)''',
        (user_id, action, entity_type, str(entity_id), str(details))
    )


def _login_user(user_id):
    session.clear()
    session['user_id'] = user_id
    session['csrf_token'] = secrets.token_urlsafe(32)


@app.get('/')
def home():
    return render_template('index.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if g.user:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        identity = request.form.get('identity', '').strip()
        password = request.form.get('password', '')
        con = connect()
        try:
            user = con.execute(
                '''SELECT * FROM users
                   WHERE (username = ? OR email = ?) AND is_active = 1''',
                (identity, identity)
            ).fetchone()
            if not user or not check_password_hash(user['password_hash'], password):
                flash('بيانات الدخول غير صحيحة أو الحساب معطل.', 'error')
            else:
                _login_user(user['id'])
                _log(con, user['id'], 'login', 'user', user['id'])
                con.commit()
                destination = request.args.get('next', '')
                if destination.startswith('/') and not destination.startswith('//'):
                    return redirect(destination)
                return redirect(url_for('dashboard'))
        finally:
            con.close()
    return render_template('account.html', mode='login')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if g.user:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        full_name = request.form.get('full_name', '').strip()
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        confirmation = request.form.get('confirm_password', '')
        if (not full_name or len(full_name) > 120 or len(username) < 3 or len(username) > 40
                or not email or len(email) > 254 or email.count('@') != 1
                or any(char.isspace() for char in email)):
            flash('أكمل الاسم واسم المستخدم وبريداً إلكترونياً صالحاً.', 'error')
        elif len(password) < 8 or len(password) > 1024:
            flash('يجب أن تتكون كلمة المرور من 8 أحرف على الأقل.', 'error')
        elif password != confirmation:
            flash('كلمتا المرور غير متطابقتين.', 'error')
        else:
            con = connect()
            try:
                with con:
                    cursor = con.execute(
                        '''INSERT INTO users (full_name, username, email, password_hash)
                           VALUES (?, ?, ?, ?)''',
                        (full_name, username, email, generate_password_hash(password))
                    )
                    user_id = cursor.lastrowid
                    role_id = con.execute(
                        "SELECT id FROM roles WHERE name = 'USER'"
                    ).fetchone()['id']
                    con.execute(
                        'INSERT INTO user_roles (user_id, role_id) VALUES (?, ?)',
                        (user_id, role_id)
                    )
                    _log(con, user_id, 'register', 'user', user_id)
                _login_user(user_id)
                return redirect(url_for('dashboard'))
            except sqlite3.IntegrityError:
                flash('اسم المستخدم أو البريد الإلكتروني مستخدم مسبقاً.', 'error')
            finally:
                con.close()
    return render_template('account.html', mode='register')


@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        flash('لم يُضبط إرسال البريد لاستعادة الحساب. تواصل مع إدارة الموقع.', 'info')
    return render_template('account.html', mode='forgot')


@app.post('/logout')
@login_required
def logout():
    con = connect()
    try:
        _log(con, g.user['id'], 'logout', 'user', g.user['id'])
        con.commit()
    finally:
        con.close()
    session.clear()
    return redirect(url_for('home'))


@app.get('/dashboard')
@login_required
def dashboard():
    return render_template('dashboard.html', is_admin='ADMIN' in g.roles)


@app.get('/admin')
@admin_required
def admin_dashboard():
    return render_template('dashboard.html', is_admin=True)


@app.get('/api/auth/me')
def api_me():
    if not g.user:
        return jsonify({'user': None, 'roles': []})
    return jsonify({'user': g.user, 'roles': sorted(g.roles)})


@app.route('/api/account', methods=['GET', 'PUT'])
@login_required
def api_account():
    if request.method == 'GET':
        return jsonify({'user': g.user})
    data = _json_data()
    full_name = str(data.get('full_name', '')).strip()
    username = str(data.get('username', '')).strip()
    email = str(data.get('email', '')).strip().lower()
    if (not full_name or len(full_name) > 120 or len(username) < 3 or len(username) > 40
            or not email or len(email) > 254 or email.count('@') != 1
            or any(char.isspace() for char in email)):
        return jsonify({'error': 'تحقق من الاسم واسم المستخدم والبريد الإلكتروني.'}), 400
    new_password = data.get('new_password', '')
    current_password = data.get('current_password', '')
    confirmation = data.get('confirm_password', '')
    if not isinstance(new_password, str) or not isinstance(current_password, str) or not isinstance(confirmation, str):
        return jsonify({'error': 'كلمة المرور غير صالحة.'}), 400
    if new_password:
        if len(new_password) < 8 or len(new_password) > 1024:
            return jsonify({'error': 'كلمة المرور الجديدة يجب أن تكون بين 8 و1024 حرفاً.'}), 400
        if new_password != confirmation:
            return jsonify({'error': 'تأكيد كلمة المرور غير مطابق.'}), 400
    con = connect()
    try:
        user = con.execute(
            'SELECT password_hash FROM users WHERE id=?', (g.user['id'],)
        ).fetchone()
        if new_password and not check_password_hash(user['password_hash'], current_password):
            return jsonify({'error': 'كلمة المرور الحالية غير صحيحة.'}), 400
        password_hash = generate_password_hash(new_password) if new_password else user['password_hash']
        con.execute(
            '''UPDATE users SET full_name=?, username=?, email=?, password_hash=?
               WHERE id=?''',
            (full_name, username, email, password_hash, g.user['id'])
        )
        _log(con, g.user['id'], 'update_account', 'user', g.user['id'])
        con.commit()
        return jsonify({'ok': True, 'user': {
            'id': g.user['id'], 'full_name': full_name, 'username': username,
            'email': email, 'is_active': g.user['is_active']
        }})
    except sqlite3.IntegrityError:
        return jsonify({'error': 'اسم المستخدم أو البريد الإلكتروني مستخدم مسبقاً.'}), 409
    finally:
        con.close()


@app.get('/api/crops')
def api_crops():
    q = request.args.get('q', '').strip()
    group = request.args.get('group', '').strip()
    season = request.args.get('season', '').strip()
    nutrient = request.args.get('nutrient', '').strip()
    ph_raw = request.args.get('ph', '').strip()
    limit_raw = request.args.get('limit', '200').strip()
    try:
        ph = float(ph_raw) if ph_raw else None
        limit = int(limit_raw)
    except ValueError:
        return jsonify({'error': 'قيمة الفلتر غير صالحة'}), 400
    crops = list_crops(q=q, group=group, season=season, nutrient=nutrient, ph=ph, limit=limit)
    return jsonify({'items': crops, 'count': len(crops)})


@app.get('/api/crops/<crop_id>')
def api_crop_detail(crop_id):
    item = get_crop(crop_id)
    if not item:
        return jsonify({'error': 'النبات غير موجود'}), 404
    return jsonify(item)


@app.get('/api/crop-images/<crop_id>')
def api_crop_image(crop_id):
    crop = get_crop(crop_id)
    if not crop or not crop.get('image_path'):
        abort(404)
    return send_file(Path(app.config['UPLOAD_FOLDER']) / crop['image_path'])


@app.post('/api/crops/<crop_id>/image')
@admin_required
def api_upload_crop_image(crop_id):
    image = request.files.get('image')
    if not image or not image.filename:
        return jsonify({'error': 'اختر صورة للرفع.'}), 400
    extension = Path(image.filename).suffix.lower()
    contents = image.read()
    if len(contents) > 5 * 1024 * 1024:
        return jsonify({'error': 'حجم الصورة يتجاوز 5 ميغابايت.'}), 413
    if not _valid_image(contents, extension):
        return jsonify({'error': 'الصيغ المدعومة: JPEG وPNG وWebP، ويجب أن تكون الصورة صالحة.'}), 400
    con = connect()
    try:
        crop = con.execute('SELECT image_path FROM crops WHERE id=?', (crop_id,)).fetchone()
        if not crop:
            return jsonify({'error': 'النبات غير موجود.'}), 404
        filename = f'{uuid.uuid4().hex}{extension}'
        upload_dir = Path(app.config['UPLOAD_FOLDER'])
        upload_dir.mkdir(parents=True, exist_ok=True)
        path = upload_dir / filename
        path.write_bytes(contents)
        try:
            con.execute('UPDATE crops SET image_path=? WHERE id=?', (filename, crop_id))
            _log(con, g.user['id'], 'upload_image', 'crop', crop_id)
            con.commit()
        except Exception:
            path.unlink(missing_ok=True)
            raise
        try:
            _remove_image_files([crop['image_path']])
        except OSError:
            return jsonify({'error': 'تم تحديث الصورة لكن تعذر حذف النسخة السابقة؛ راجع سجل الخادم.'}), 500
        return jsonify({'ok': True, 'url': url_for('api_crop_image', crop_id=crop_id)})
    finally:
        con.close()


@app.get('/api/nutrients')
def api_nutrients():
    return jsonify({'items': get_nutrients()})


def _validate_nutrient(data):
    symbol = str(data.get('symbol', '')).strip()
    values = [
        symbol, str(data.get('name', '')).strip(), str(data.get('class', '')).strip(),
        str(data.get('mobility', '')).strip(), str(data.get('visual', '')).strip(),
        str(data.get('verify', '')).strip(), str(data.get('caution', '')).strip()
    ]
    if not re.fullmatch(r'[A-Za-z0-9]{1,6}', symbol):
        raise ValueError('رمز العنصر يجب أن يتكون من 1 إلى 6 أحرف أو أرقام لاتينية.')
    if any(not value for value in values[1:]):
        raise ValueError('جميع حقول اسم العنصر والتصنيف والأعراض والتحقق والتنبيه مطلوبة.')
    return tuple(values)


@app.post('/api/nutrients')
@admin_required
def api_add_nutrient():
    try:
        values = _validate_nutrient(_json_data())
    except ValueError as error:
        return jsonify({'error': str(error)}), 400
    con = connect()
    try:
        con.execute(
            '''INSERT INTO nutrients (symbol, name, class, mobility, visual, verify, caution)
               VALUES (?, ?, ?, ?, ?, ?, ?)''', values
        )
        _log(con, g.user['id'], 'create', 'nutrient', values[0])
        con.commit()
        return jsonify({'ok': True}), 201
    except sqlite3.IntegrityError:
        return jsonify({'error': 'رمز العنصر مستخدم مسبقاً.'}), 409
    finally:
        con.close()


@app.put('/api/nutrients/<symbol>')
@admin_required
def api_update_nutrient(symbol):
    try:
        values = _validate_nutrient(_json_data())
    except ValueError as error:
        return jsonify({'error': str(error)}), 400
    con = connect()
    try:
        cursor = con.execute(
            '''UPDATE nutrients SET name=?, class=?, mobility=?, visual=?, verify=?, caution=?
               WHERE symbol=?''', (*values[1:], symbol)
        )
        if not cursor.rowcount:
            return jsonify({'error': 'العنصر الغذائي غير موجود.'}), 404
        _log(con, g.user['id'], 'update', 'nutrient', symbol)
        con.commit()
        return jsonify({'ok': True})
    finally:
        con.close()


@app.delete('/api/nutrients/<symbol>')
@admin_required
def api_delete_nutrient(symbol):
    con = connect()
    try:
        row = con.execute(
            'SELECT image_path FROM nutrients WHERE symbol=?', (symbol,)
        ).fetchone()
        if not row:
            return jsonify({'error': 'العنصر الغذائي غير موجود.'}), 404
        con.execute('DELETE FROM nutrients WHERE symbol=?', (symbol,))
        _log(con, g.user['id'], 'delete', 'nutrient', symbol)
        con.commit()
        try:
            _remove_image_files([row['image_path']])
        except OSError:
            return jsonify({'error': 'حُذف العنصر لكن تعذر حذف ملف صورته؛ راجع سجل الخادم.'}), 500
        return jsonify({'ok': True})
    finally:
        con.close()


@app.get('/api/sources')
def api_sources():
    return jsonify({'items': get_sources()})


def _validate_source(data):
    source_id = str(data.get('id', '')).strip()
    title = str(data.get('title', '')).strip()
    organization = str(data.get('organization', '')).strip()
    source_url = str(data.get('url', '')).strip()
    if not source_id or not title or not organization or not source_url:
        raise ValueError('المعرّف والعنوان والجهة والرابط حقول مطلوبة.')
    parsed = urlparse(source_url)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        raise ValueError('يجب أن يبدأ رابط المرجع بـ http:// أو https://.')
    return source_id, title, organization, source_url, str(data.get('note', '')).strip()


@app.post('/api/sources')
@admin_required
def api_add_source():
    try:
        record = _validate_source(_json_data())
    except ValueError as error:
        return jsonify({'error': str(error)}), 400
    con = connect()
    try:
        con.execute(
            'INSERT INTO sources (id, title, organization, url, note) VALUES (?, ?, ?, ?, ?)',
            record
        )
        _log(con, g.user['id'], 'create', 'source', record[0])
        con.commit()
        return jsonify({'ok': True}), 201
    except sqlite3.IntegrityError:
        return jsonify({'error': 'معرّف المرجع مستخدم مسبقاً.'}), 409
    finally:
        con.close()


@app.put('/api/sources/<source_id>')
@admin_required
def api_update_source(source_id):
    try:
        record = _validate_source(_json_data())
    except ValueError as error:
        return jsonify({'error': str(error)}), 400
    con = connect()
    try:
        cursor = con.execute(
            '''UPDATE sources SET title=?, organization=?, url=?, note=?
               WHERE id=?''',
            (record[1], record[2], record[3], record[4], source_id)
        )
        if not cursor.rowcount:
            return jsonify({'error': 'المرجع غير موجود.'}), 404
        _log(con, g.user['id'], 'update', 'source', source_id)
        con.commit()
        return jsonify({'ok': True})
    finally:
        con.close()


@app.delete('/api/sources/<source_id>')
@admin_required
def api_delete_source(source_id):
    con = connect()
    try:
        cursor = con.execute('DELETE FROM sources WHERE id=?', (source_id,))
        if not cursor.rowcount:
            return jsonify({'error': 'المرجع غير موجود.'}), 404
        _log(con, g.user['id'], 'delete', 'source', source_id)
        con.commit()
        return jsonify({'ok': True})
    finally:
        con.close()


@app.get('/api/groups')
def api_groups():
    return jsonify({'items': groups()})


@app.post('/api/crops')
@admin_required
def api_add_crop():
    try:
        data = _json_data()
        for key in ('ph_min', 'ph_max'):
            if key in data:
                data[key] = _number(data[key], key, minimum=0, maximum=14)
        if data.get('ph_min') is not None and data.get('ph_max') is not None and data['ph_min'] > data['ph_max']:
            raise ValueError('أدنى pH يجب ألا يتجاوز أعلى pH.')
        add_crop(data)
        con = connect()
        try:
            _log(con, g.user['id'], 'create', 'crop', data['id'])
            con.commit()
        finally:
            con.close()
        return jsonify({'ok': True, 'message': 'تمت إضافة النبات إلى الموسوعة.'}), 201
    except ValueError as error:
        return jsonify({'error': str(error)}), 400
    except sqlite3.IntegrityError:
        return jsonify({'error': 'تعذر حفظ السجل؛ قد يكون المعرّف مستخدماً.'}), 409


@app.put('/api/crops/<crop_id>')
@admin_required
def api_update_crop(crop_id):
    try:
        data = _json_data()
        for key in ('ph_min', 'ph_max'):
            if key in data:
                data[key] = _number(data[key], key, minimum=0, maximum=14)
        if data.get('ph_min') is not None and data.get('ph_max') is not None and data['ph_min'] > data['ph_max']:
            raise ValueError('أدنى pH يجب ألا يتجاوز أعلى pH.')
        if not update_crop(crop_id, data):
            return jsonify({'error': 'النبات غير موجود.'}), 404
        con = connect()
        try:
            _log(con, g.user['id'], 'update', 'crop', crop_id)
            con.commit()
        finally:
            con.close()
        return jsonify({'ok': True})
    except ValueError as error:
        return jsonify({'error': str(error)}), 400


@app.delete('/api/crops/<crop_id>')
@admin_required
def api_delete_crop(crop_id):
    con = connect()
    try:
        row = con.execute('SELECT image_path FROM crops WHERE id=?', (crop_id,)).fetchone()
    finally:
        con.close()
    if not row or not delete_crop(crop_id):
        return jsonify({'error': 'النبات غير موجود.'}), 404
    con = connect()
    try:
        _log(con, g.user['id'], 'delete', 'crop', crop_id)
        con.commit()
    finally:
        con.close()
    try:
        _remove_image_files([row['image_path']])
    except OSError:
        return jsonify({'error': 'تم حذف النبات لكن تعذر حذف ملف صورته؛ راجع سجل الخادم.'}), 500
    return jsonify({'ok': True})


@app.get('/api/admin/users')
@admin_required
def api_admin_users():
    con = connect()
    try:
        users = con.execute(
            '''SELECT u.id, u.full_name, u.username, u.email, u.is_active,
                      u.created_at, GROUP_CONCAT(r.name) AS roles
               FROM users u LEFT JOIN user_roles ur ON ur.user_id = u.id
               LEFT JOIN roles r ON r.id = ur.role_id
               GROUP BY u.id ORDER BY u.created_at DESC'''
        ).fetchall()
        return jsonify({'items': [dict(user) for user in users]})
    finally:
        con.close()


@app.get('/api/admin/summary')
@admin_required
def api_admin_summary():
    con = connect()
    try:
        return jsonify({
            'users': con.execute('SELECT COUNT(*) FROM users').fetchone()[0],
            'plants': con.execute('SELECT COUNT(*) FROM user_plants').fetchone()[0]
        })
    finally:
        con.close()


@app.patch('/api/admin/users/<int:user_id>/status')
@admin_required
def api_admin_user_status(user_id):
    if user_id == g.user['id']:
        return jsonify({'error': 'لا يمكن تعطيل الحساب الإداري المستخدم حالياً.'}), 400
    try:
        active = _json_data().get('is_active')
        if not isinstance(active, bool):
            raise ValueError('قيمة حالة الحساب غير صالحة.')
    except ValueError as error:
        return jsonify({'error': str(error)}), 400
    con = connect()
    try:
        target = con.execute('SELECT id FROM users WHERE id = ?', (user_id,)).fetchone()
        if not target:
            return jsonify({'error': 'المستخدم غير موجود.'}), 404
        if not active:
            admin = con.execute(
                '''SELECT 1 FROM user_roles ur JOIN roles r ON r.id = ur.role_id
                   WHERE ur.user_id = ? AND r.name = 'ADMIN' ''', (user_id,)
            ).fetchone()
            if admin:
                remaining = con.execute(
                    '''SELECT COUNT(*) FROM users u
                       JOIN user_roles ur ON ur.user_id = u.id
                       JOIN roles r ON r.id = ur.role_id
                       WHERE u.is_active = 1 AND r.name = 'ADMIN' AND u.id != ?''',
                    (user_id,)
                ).fetchone()[0]
                if not remaining:
                    return jsonify({'error': 'لا يمكن تعطيل آخر حساب إدارة نشط.'}), 400
        con.execute('UPDATE users SET is_active = ? WHERE id = ?', (int(active), user_id))
        _log(con, g.user['id'], 'set_active' if active else 'deactivate', 'user', user_id)
        con.commit()
        return jsonify({'ok': True})
    finally:
        con.close()


@app.get('/api/farm/summary')
@login_required
def api_farm_summary():
    user_id = g.user['id']
    con = connect()
    try:
        fields_count = con.execute('SELECT COUNT(*) FROM fields WHERE user_id = ?', (user_id,)).fetchone()[0]
        plants_count = con.execute('SELECT COUNT(*) FROM user_plants WHERE user_id = ?', (user_id,)).fetchone()[0]
        healthy_count = con.execute(
            "SELECT COUNT(*) FROM user_plants WHERE user_id = ? AND health_status = 'سليم'",
            (user_id,)
        ).fetchone()[0]
        watering_count = con.execute('SELECT COUNT(*) FROM watering_records WHERE user_id = ?', (user_id,)).fetchone()[0]
        fertilizing_count = con.execute('SELECT COUNT(*) FROM fertilization_records WHERE user_id = ?', (user_id,)).fetchone()[0]
        late_monitoring = con.execute(
            '''SELECT COUNT(*) FROM user_plants up
               WHERE up.user_id = ? AND (
                 (up.created_at < datetime('now', '-7 days')
                  AND NOT EXISTS (SELECT 1 FROM plant_observations po WHERE po.user_id=up.user_id AND po.plant_id=up.id))
                 OR (SELECT MAX(po.observed_at) FROM plant_observations po
                     WHERE po.user_id=up.user_id AND po.plant_id=up.id) < datetime('now', '-7 days')
               )''', (user_id,)
        ).fetchone()[0]
        follow_up = plants_count - healthy_count
        return jsonify({
            'fields': fields_count, 'plants': plants_count, 'healthy': healthy_count,
            'follow_up': follow_up, 'watering': watering_count, 'fertilization': fertilizing_count,
            'late_monitoring': late_monitoring
        })
    finally:
        con.close()


@app.route('/api/fields', methods=['GET', 'POST'])
@login_required
def api_fields():
    user_id = g.user['id']
    con = connect()
    try:
        if request.method == 'GET':
            rows = con.execute(
                'SELECT * FROM fields WHERE user_id = ? ORDER BY created_at DESC', (user_id,)
            ).fetchall()
            return jsonify({'items': [dict(row) for row in rows]})
        data = _json_data()
        name = str(data.get('name', '')).strip()
        if not name:
            return jsonify({'error': 'اسم الحقل مطلوب.'}), 400
        area = _number(data.get('area'), 'المساحة', minimum=0)
        ph = _number(data.get('ph'), 'pH', minimum=0, maximum=14)
        ec = _number(data.get('ec'), 'EC', minimum=0)
        unit = data.get('area_unit', 'm2')
        if unit not in ('m2', 'ha'):
            return jsonify({'error': 'وحدة المساحة غير صالحة.'}), 400
        cursor = con.execute(
            '''INSERT INTO fields
               (user_id, name, location, area, area_unit, soil_type, ph, ec, planting_start, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
            (user_id, name, str(data.get('location', '')).strip(), area, unit,
             str(data.get('soil_type', '')).strip(), ph, ec,
             str(data.get('planting_start') or '') or None, str(data.get('notes', '')).strip())
        )
        _log(con, user_id, 'create', 'field', cursor.lastrowid)
        con.commit()
        return jsonify({'id': cursor.lastrowid, 'ok': True}), 201
    except ValueError as error:
        return jsonify({'error': str(error)}), 400
    finally:
        con.close()


@app.route('/api/fields/<int:field_id>', methods=['PUT', 'DELETE'])
@login_required
def api_field_detail(field_id):
    con = connect()
    try:
        field = _owned_field(con, field_id, g.user['id'])
        if not field:
            return jsonify({'error': 'الحقل غير موجود.'}), 404
        if request.method == 'DELETE':
            images = con.execute(
                'SELECT image_path FROM plant_images WHERE user_id=? AND field_id=?',
                (g.user['id'], field_id)
            ).fetchall()
            con.execute('DELETE FROM fields WHERE id = ? AND user_id = ?', (field_id, g.user['id']))
            _log(con, g.user['id'], 'delete', 'field', field_id)
            con.commit()
            try:
                _remove_image_files([image['image_path'] for image in images])
            except OSError:
                return jsonify({'error': 'حُذف الحقل لكن تعذر حذف ملف صوره؛ راجع سجل الخادم.'}), 500
            return jsonify({'ok': True})
        data = _json_data()
        name = str(data.get('name', field['name'])).strip()
        if not name:
            return jsonify({'error': 'اسم الحقل مطلوب.'}), 400
        area = _number(data.get('area', field['area']), 'المساحة', minimum=0)
        ph = _number(data.get('ph', field['ph']), 'pH', minimum=0, maximum=14)
        ec = _number(data.get('ec', field['ec']), 'EC', minimum=0)
        unit = data.get('area_unit', field['area_unit'])
        if unit not in ('m2', 'ha'):
            return jsonify({'error': 'وحدة المساحة غير صالحة.'}), 400
        con.execute(
            '''UPDATE fields SET name=?, location=?, area=?, area_unit=?, soil_type=?,
               ph=?, ec=?, planting_start=?, notes=? WHERE id=? AND user_id=?''',
            (name, data.get('location', field['location']), area, unit,
             data.get('soil_type', field['soil_type']), ph, ec,
             str(data.get('planting_start', field['planting_start']) or '') or None,
             str(data.get('notes', field['notes'])),
             field_id, g.user['id'])
        )
        _log(con, g.user['id'], 'update', 'field', field_id)
        con.commit()
        return jsonify({'ok': True})
    except ValueError as error:
        return jsonify({'error': str(error)}), 400
    finally:
        con.close()


@app.route('/api/farm/plants', methods=['GET', 'POST'])
@login_required
def api_farm_plants():
    user_id = g.user['id']
    con = connect()
    try:
        if request.method == 'GET':
            rows = con.execute(
                '''SELECT up.*, c.ar AS catalog_name FROM user_plants up
                   LEFT JOIN crops c ON c.id = up.crop_id
                   WHERE up.user_id = ? ORDER BY up.created_at DESC''', (user_id,)
            ).fetchall()
            return jsonify({'items': [dict(row) for row in rows]})
        data = _json_data()
        crop_id = str(data.get('crop_id', '')).strip()
        crop = con.execute('SELECT id, ar FROM crops WHERE id = ?', (crop_id,)).fetchone()
        if not crop:
            return jsonify({'error': 'اختر نباتاً موجوداً في الموسوعة العامة.'}), 400
        field_id = data.get('field_id') or None
        if field_id is not None:
            try:
                field_id = int(field_id)
            except (TypeError, ValueError):
                return jsonify({'error': 'الحقل المحدد غير صالح.'}), 400
            if not _owned_field(con, field_id, user_id):
                return jsonify({'error': 'الحقل غير موجود.'}), 404
        try:
            count = _integer(data.get('plant_count'), 'عدد النباتات', minimum=1)
        except ValueError as error:
            return jsonify({'error': str(error)}), 400
        health_status = str(data.get('health_status', 'متابعة')).strip()
        if health_status not in ('سليم', 'متابعة', 'يحتاج فحصاً'):
            return jsonify({'error': 'حالة النبات غير صالحة.'}), 400
        cursor = con.execute(
            '''INSERT INTO user_plants
               (user_id, field_id, crop_id, name, variety, planted_at, plant_count,
                growth_stage, health_status, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
            (user_id, field_id, crop_id, crop['ar'], str(data.get('variety', '')).strip(),
             str(data.get('planted_at') or '') or None, count,
             str(data.get('growth_stage', '')).strip(),
             health_status,
             str(data.get('notes', '')).strip())
        )
        _log(con, user_id, 'add_to_farm', 'plant', cursor.lastrowid)
        con.commit()
        return jsonify({'id': cursor.lastrowid, 'ok': True}), 201
    finally:
        con.close()


@app.route('/api/farm/plants/<int:plant_id>', methods=['GET', 'PUT', 'DELETE'])
@login_required
def api_farm_plant_detail(plant_id):
    con = connect()
    try:
        plant = _owned_plant(con, plant_id, g.user['id'])
        if not plant:
            return jsonify({'error': 'النبات الشخصي غير موجود.'}), 404
        if request.method == 'GET':
            result = dict(plant)
            result['observations'] = [
                dict(row) for row in con.execute(
                    '''SELECT * FROM plant_observations WHERE user_id=? AND plant_id=?
                       ORDER BY observed_at DESC LIMIT 100''', (g.user['id'], plant_id)
                ).fetchall()
            ]
            return jsonify(result)
        if request.method == 'DELETE':
            images = con.execute(
                'SELECT image_path FROM plant_images WHERE user_id=? AND plant_id=?',
                (g.user['id'], plant_id)
            ).fetchall()
            con.execute(
                'DELETE FROM user_plants WHERE id=? AND user_id=?', (plant_id, g.user['id'])
            )
            _log(con, g.user['id'], 'delete', 'plant', plant_id)
            con.commit()
            try:
                _remove_image_files([image['image_path'] for image in images])
            except OSError:
                return jsonify({'error': 'حُذف النبات لكن تعذر حذف ملف صوره؛ راجع سجل الخادم.'}), 500
            return jsonify({'ok': True})
        data = _json_data()
        field_id = data.get('field_id', plant['field_id']) or None
        if field_id is not None:
            try:
                field_id = int(field_id)
            except (TypeError, ValueError):
                return jsonify({'error': 'الحقل المحدد غير صالح.'}), 400
            if not _owned_field(con, field_id, g.user['id']):
                return jsonify({'error': 'الحقل غير موجود.'}), 404
        count = _integer(data.get('plant_count', plant['plant_count']), 'عدد النباتات', minimum=1)
        leaf_count = _integer(data.get('leaf_count', plant['leaf_count']), 'عدد الأوراق')
        health_status = data.get('health_status', plant['health_status'])
        if health_status not in ('سليم', 'متابعة', 'يحتاج فحصاً'):
            return jsonify({'error': 'حالة النبات غير صالحة.'}), 400
        con.execute(
            '''UPDATE user_plants SET field_id=?, variety=?, planted_at=?, plant_count=?,
               growth_stage=?, height=?, leaf_count=?, health_status=?, notes=?
               WHERE id=? AND user_id=?''',
            (field_id, str(data.get('variety', plant['variety'])),
             str(data.get('planted_at', plant['planted_at']) or '') or None,
             count,
             str(data.get('growth_stage', plant['growth_stage'])),
             _number(data.get('height', plant['height']), 'الارتفاع', minimum=0),
             leaf_count,
             health_status,
             str(data.get('notes', plant['notes'])), plant_id, g.user['id'])
        )
        _log(con, g.user['id'], 'update', 'plant', plant_id)
        con.commit()
        return jsonify({'ok': True})
    except (ValueError, TypeError) as error:
        return jsonify({'error': str(error) or 'قيمة غير صالحة.'}), 400
    finally:
        con.close()


@app.route('/api/farm/plants/<int:plant_id>/observations', methods=['GET', 'POST'])
@login_required
def api_plant_observations(plant_id):
    con = connect()
    try:
        if not _owned_plant(con, plant_id, g.user['id']):
            return jsonify({'error': 'النبات الشخصي غير موجود.'}), 404
        if request.method == 'GET':
            rows = con.execute(
                '''SELECT * FROM plant_observations WHERE user_id=? AND plant_id=?
                   ORDER BY observed_at DESC''', (g.user['id'], plant_id)
            ).fetchall()
            return jsonify({'items': [dict(row) for row in rows]})
        data = _json_data()
        health_status = str(data.get('health_status', '')).strip()
        if health_status and health_status not in ('سليم', 'متابعة', 'يحتاج فحصاً'):
            return jsonify({'error': 'حالة النبات غير صالحة.'}), 400
        temperature = _number(data.get('temperature'), 'الحرارة')
        leaf_count = _integer(data.get('leaf_count'), 'عدد الأوراق')
        numeric = {
            key: _number(data.get(key), key, minimum=0)
            for key in ('soil_moisture', 'air_humidity', 'water_liters', 'height')
        }
        for key in ('soil_moisture', 'air_humidity'):
            if numeric[key] is not None and numeric[key] > 100:
                return jsonify({'error': f'قيمة {key} يجب ألا تتجاوز 100%.'}), 400
        cursor = con.execute(
            '''INSERT INTO plant_observations
               (user_id, plant_id, observed_at, health_status, temperature,
                soil_moisture, air_humidity, water_liters, height, leaf_count, symptoms, notes)
               VALUES (?, ?, COALESCE(?, CURRENT_TIMESTAMP), ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
            (g.user['id'], plant_id, str(data.get('observed_at') or '') or None,
             health_status, temperature,
             numeric['soil_moisture'], numeric['air_humidity'], numeric['water_liters'],
             numeric['height'], leaf_count,
             str(data.get('symptoms', '')).strip(), str(data.get('notes', '')).strip())
        )
        if data.get('health_status'):
            con.execute(
                'UPDATE user_plants SET health_status=? WHERE id=? AND user_id=?',
                (health_status, plant_id, g.user['id'])
            )
        _log(con, g.user['id'], 'observe', 'plant', plant_id)
        con.commit()
        return jsonify({'id': cursor.lastrowid, 'ok': True}), 201
    except ValueError as error:
        return jsonify({'error': str(error)}), 400
    finally:
        con.close()


def _plant_records(plant_id, table, date_column):
    con = connect()
    try:
        if not _owned_plant(con, plant_id, g.user['id']):
            return None
        rows = con.execute(
            f'SELECT * FROM {table} WHERE user_id=? AND plant_id=? ORDER BY {date_column} DESC',
            (g.user['id'], plant_id)
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        con.close()


@app.route('/api/farm/plants/<int:plant_id>/watering', methods=['GET', 'POST'])
@login_required
def api_watering_records(plant_id):
    if request.method == 'GET':
        items = _plant_records(plant_id, 'watering_records', 'watered_at')
        if items is None:
            return jsonify({'error': 'النبات الشخصي غير موجود.'}), 404
        return jsonify({'items': items})
    try:
        data = _json_data()
        liters = _number(data.get('water_liters'), 'كمية الماء', required=True, minimum=0)
        if liters == 0:
            return jsonify({'error': 'كمية الماء يجب أن تكون أكبر من صفر.'}), 400
        con = connect()
        try:
            if not _owned_plant(con, plant_id, g.user['id']):
                return jsonify({'error': 'النبات الشخصي غير موجود.'}), 404
            cursor = con.execute(
                '''INSERT INTO watering_records
                   (user_id, plant_id, water_liters, watered_at, method, duration_minutes,
                    soil_moisture_before, soil_moisture_after, notes)
                   VALUES (?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP), ?, ?, ?, ?, ?)''',
                (g.user['id'], plant_id, liters, str(data.get('watered_at') or '') or None,
                 str(data.get('method', '')).strip(),
                 _number(data.get('duration_minutes'), 'مدة السقي', minimum=0),
                 _number(data.get('soil_moisture_before'), 'رطوبة التربة قبل السقي', minimum=0, maximum=100),
                 _number(data.get('soil_moisture_after'), 'رطوبة التربة بعد السقي', minimum=0, maximum=100),
                 str(data.get('notes', '')).strip())
            )
            _log(con, g.user['id'], 'water', 'plant', plant_id)
            con.commit()
            return jsonify({'id': cursor.lastrowid, 'ok': True}), 201
        finally:
            con.close()
    except ValueError as error:
        return jsonify({'error': str(error)}), 400


@app.route('/api/farm/plants/<int:plant_id>/fertilization', methods=['GET', 'POST'])
@login_required
def api_fertilization_records(plant_id):
    if request.method == 'GET':
        items = _plant_records(plant_id, 'fertilization_records', 'applied_at')
        if items is None:
            return jsonify({'error': 'النبات الشخصي غير موجود.'}), 404
        return jsonify({'items': items})
    try:
        data = _json_data()
        fertilizer = str(data.get('fertilizer_type', '')).strip()
        quantity = _number(data.get('quantity'), 'الكمية', required=True, minimum=0)
        if not fertilizer or quantity == 0:
            return jsonify({'error': 'نوع السماد والكمية الموجبة مطلوبان.'}), 400
        con = connect()
        try:
            if not _owned_plant(con, plant_id, g.user['id']):
                return jsonify({'error': 'النبات الشخصي غير موجود.'}), 404
            cursor = con.execute(
                '''INSERT INTO fertilization_records
                   (user_id, plant_id, fertilizer_type, npk, micronutrients, quantity,
                    applied_at, method, result_notes, notes)
                   VALUES (?, ?, ?, ?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP), ?, ?, ?)''',
                (g.user['id'], plant_id, fertilizer, str(data.get('npk', '')).strip(),
                 str(data.get('micronutrients', '')).strip(), quantity,
                 str(data.get('applied_at') or '') or None, str(data.get('method', '')).strip(),
                 str(data.get('result_notes', '')).strip(), str(data.get('notes', '')).strip())
            )
            _log(con, g.user['id'], 'fertilize', 'plant', plant_id)
            con.commit()
            return jsonify({'id': cursor.lastrowid, 'ok': True}), 201
        finally:
            con.close()
    except ValueError as error:
        return jsonify({'error': str(error)}), 400


def _valid_image(data, extension):
    allowed = {'.jpg': 'JPEG', '.jpeg': 'JPEG', '.png': 'PNG', '.webp': 'WEBP'}
    try:
        with Image.open(BytesIO(data)) as decoded:
            if decoded.format != allowed.get(extension) or decoded.width * decoded.height > 25_000_000:
                return False
            decoded.verify()
            return True
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        return False


def _remove_image_files(filenames):
    upload_dir = Path(app.config['UPLOAD_FOLDER']).resolve()
    for filename in filenames:
        if not filename:
            continue
        path = (upload_dir / filename).resolve()
        if path.parent != upload_dir:
            raise OSError('Image path is outside the configured upload directory.')
        try:
            path.unlink()
        except FileNotFoundError:
            pass


@app.get('/api/nutrient-images/<symbol>')
def api_nutrient_image(symbol):
    con = connect()
    try:
        row = con.execute(
            'SELECT image_path FROM nutrients WHERE symbol=?', (symbol,)
        ).fetchone()
        if not row or not row['image_path']:
            abort(404)
        return send_file(Path(app.config['UPLOAD_FOLDER']) / row['image_path'])
    finally:
        con.close()


@app.post('/api/nutrients/<symbol>/image')
@admin_required
def api_upload_nutrient_image(symbol):
    image = request.files.get('image')
    if not image or not image.filename:
        return jsonify({'error': 'اختر صورة للرفع.'}), 400
    extension = Path(image.filename).suffix.lower()
    contents = image.read()
    if len(contents) > 5 * 1024 * 1024:
        return jsonify({'error': 'حجم الصورة يتجاوز 5 ميغابايت.'}), 413
    if not _valid_image(contents, extension):
        return jsonify({'error': 'الصيغ المدعومة: JPEG وPNG وWebP، ويجب أن تكون الصورة صالحة.'}), 400
    con = connect()
    try:
        nutrient = con.execute(
            'SELECT image_path FROM nutrients WHERE symbol=?', (symbol,)
        ).fetchone()
        if not nutrient:
            return jsonify({'error': 'العنصر الغذائي غير موجود.'}), 404
        filename = f'{uuid.uuid4().hex}{extension}'
        upload_dir = Path(app.config['UPLOAD_FOLDER'])
        upload_dir.mkdir(parents=True, exist_ok=True)
        path = upload_dir / filename
        path.write_bytes(contents)
        try:
            con.execute('UPDATE nutrients SET image_path=? WHERE symbol=?', (filename, symbol))
            _log(con, g.user['id'], 'upload_image', 'nutrient', symbol)
            con.commit()
        except Exception:
            path.unlink(missing_ok=True)
            raise
        try:
            _remove_image_files([nutrient['image_path']])
        except OSError:
            return jsonify({'error': 'تم تحديث الصورة لكن تعذر حذف النسخة السابقة؛ راجع سجل الخادم.'}), 500
        return jsonify({'ok': True, 'url': url_for('api_nutrient_image', symbol=symbol)})
    finally:
        con.close()


@app.route('/api/farm/plants/<int:plant_id>/images', methods=['GET', 'POST'])
@login_required
def api_plant_images(plant_id):
    con = connect()
    try:
        if not _owned_plant(con, plant_id, g.user['id']):
            return jsonify({'error': 'النبات الشخصي غير موجود.'}), 404
        if request.method == 'GET':
            rows = con.execute(
                '''SELECT id, caption, uploaded_at FROM plant_images
                   WHERE user_id=? AND plant_id=? ORDER BY uploaded_at DESC''',
                (g.user['id'], plant_id)
            ).fetchall()
            return jsonify({'items': [
                {**dict(row), 'url': url_for('api_image', image_id=row['id'])} for row in rows
            ]})
        image = request.files.get('image')
        if not image or not image.filename:
            return jsonify({'error': 'اختر صورة للرفع.'}), 400
        extension = Path(image.filename).suffix.lower()
        contents = image.read()
        if len(contents) > 5 * 1024 * 1024:
            return jsonify({'error': 'حجم الصورة يتجاوز 5 ميغابايت.'}), 413
        if not _valid_image(contents, extension):
            return jsonify({'error': 'الصيغ المدعومة: JPEG وPNG وWebP.'}), 400
        filename = f'{uuid.uuid4().hex}{extension}'
        upload_dir = Path(app.config['UPLOAD_FOLDER'])
        upload_dir.mkdir(parents=True, exist_ok=True)
        path = upload_dir / filename
        path.write_bytes(contents)
        try:
            cursor = con.execute(
                '''INSERT INTO plant_images (user_id, plant_id, image_path, caption)
                   VALUES (?, ?, ?, ?)''',
                (g.user['id'], plant_id, filename, str(request.form.get('caption', '')).strip())
            )
            _log(con, g.user['id'], 'upload_image', 'plant', plant_id)
            con.commit()
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return jsonify({
            'ok': True, 'id': cursor.lastrowid,
            'url': url_for('api_image', image_id=cursor.lastrowid)
        }), 201
    finally:
        con.close()


@app.route('/api/fields/<int:field_id>/images', methods=['GET', 'POST'])
@login_required
def api_field_images(field_id):
    con = connect()
    try:
        if not _owned_field(con, field_id, g.user['id']):
            return jsonify({'error': 'الحقل غير موجود.'}), 404
        if request.method == 'GET':
            rows = con.execute(
                '''SELECT id, caption, uploaded_at FROM plant_images
                   WHERE user_id=? AND field_id=? ORDER BY uploaded_at DESC''',
                (g.user['id'], field_id)
            ).fetchall()
            return jsonify({'items': [
                {**dict(row), 'url': url_for('api_image', image_id=row['id'])} for row in rows
            ]})
        image = request.files.get('image')
        if not image or not image.filename:
            return jsonify({'error': 'اختر صورة للرفع.'}), 400
        extension = Path(image.filename).suffix.lower()
        contents = image.read()
        if len(contents) > 5 * 1024 * 1024:
            return jsonify({'error': 'حجم الصورة يتجاوز 5 ميغابايت.'}), 413
        if not _valid_image(contents, extension):
            return jsonify({'error': 'الصيغ المدعومة: JPEG وPNG وWebP.'}), 400
        filename = f'{uuid.uuid4().hex}{extension}'
        upload_dir = Path(app.config['UPLOAD_FOLDER'])
        upload_dir.mkdir(parents=True, exist_ok=True)
        path = upload_dir / filename
        path.write_bytes(contents)
        try:
            cursor = con.execute(
                '''INSERT INTO plant_images (user_id, field_id, image_path, caption)
                   VALUES (?, ?, ?, ?)''',
                (g.user['id'], field_id, filename, str(request.form.get('caption', '')).strip())
            )
            _log(con, g.user['id'], 'upload_image', 'field', field_id)
            con.commit()
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return jsonify({
            'ok': True, 'id': cursor.lastrowid,
            'url': url_for('api_image', image_id=cursor.lastrowid)
        }), 201
    finally:
        con.close()


@app.route('/api/images/<int:image_id>', methods=['GET', 'DELETE'])
@login_required
def api_image(image_id):
    con = connect()
    try:
        row = con.execute(
            'SELECT image_path FROM plant_images WHERE id=? AND user_id=?',
            (image_id, g.user['id'])
        ).fetchone()
        if not row:
            if request.method == 'GET':
                abort(404)
            return jsonify({'error': 'الصورة غير موجودة.'}), 404
        if request.method == 'DELETE':
            con.execute(
                'DELETE FROM plant_images WHERE id=? AND user_id=?',
                (image_id, g.user['id'])
            )
            con.commit()
            try:
                _remove_image_files([row['image_path']])
            except OSError:
                return jsonify({'error': 'حُذفت بيانات الصورة لكن تعذر حذف الملف؛ راجع سجل الخادم.'}), 500
            return jsonify({'ok': True})
        return send_file(Path(app.config['UPLOAD_FOLDER']) / row['image_path'])
    finally:
        con.close()


@app.route('/api/notifications', methods=['GET', 'POST'])
@login_required
def api_notifications():
    user_id = g.user['id']
    con = connect()
    try:
        if request.method == 'GET':
            rows = con.execute(
                '''SELECT n.*, up.name AS plant_name FROM notifications n
                   LEFT JOIN user_plants up ON up.id = n.plant_id
                   WHERE n.user_id = ? ORDER BY COALESCE(n.due_at, n.created_at)''',
                (user_id,)
            ).fetchall()
            return jsonify({'items': [dict(row) for row in rows]})
        data = _json_data()
        title = str(data.get('title', '')).strip()
        if not title:
            return jsonify({'error': 'عنوان التنبيه مطلوب.'}), 400
        plant_id = data.get('plant_id') or None
        if plant_id:
            try:
                plant_id = int(plant_id)
            except (TypeError, ValueError):
                return jsonify({'error': 'النبات المحدد غير صالح.'}), 400
            if not _owned_plant(con, plant_id, user_id):
                return jsonify({'error': 'النبات الشخصي غير موجود.'}), 404
        kind = data.get('kind', 'reminder')
        if kind not in ('watering', 'fertilization', 'monitoring', 'issue', 'reminder'):
            return jsonify({'error': 'نوع التنبيه غير صالح.'}), 400
        cursor = con.execute(
            '''INSERT INTO notifications (user_id, plant_id, title, message, due_at, kind)
               VALUES (?, ?, ?, ?, ?, ?)''',
            (user_id, plant_id, title, str(data.get('message', '')).strip(),
             str(data.get('due_at') or '') or None, kind)
        )
        _log(con, user_id, 'create_reminder', 'notification', cursor.lastrowid)
        con.commit()
        return jsonify({'id': cursor.lastrowid, 'ok': True}), 201
    finally:
        con.close()


@app.patch('/api/notifications/<int:notification_id>')
@login_required
def api_notification_read(notification_id):
    con = connect()
    try:
        cursor = con.execute(
            'UPDATE notifications SET is_read=1 WHERE id=? AND user_id=?',
            (notification_id, g.user['id'])
        )
        if not cursor.rowcount:
            return jsonify({'error': 'التنبيه غير موجود.'}), 404
        con.commit()
        return jsonify({'ok': True})
    finally:
        con.close()


@app.get('/health')
def health():
    con = connect()
    try:
        con.execute('SELECT 1').fetchone()
        return jsonify({'status': 'ok', 'database': 'sqlite'})
    finally:
        con.close()


@app.cli.command('create-admin')
@click.option('--username', default='admin', show_default=True, prompt=True)
@click.option('--email', default='admin@gmail.com', show_default=True, prompt=True)
@click.option('--name', default='مدير النظام', show_default=True, prompt=True)
def create_admin(username, email, name):
    """Create an administrator using an interactively entered password."""
    password = click.prompt('كلمة مرور الإدارة', hide_input=True, confirmation_prompt=True)
    if len(password) < 10:
        raise click.ClickException('استخدم كلمة مرور من 10 أحرف على الأقل.')
    con = connect()
    try:
        with con:
            cursor = con.execute(
                '''INSERT INTO users (full_name, username, email, password_hash)
                   VALUES (?, ?, ?, ?)''',
                (name.strip(), username.strip(), email.strip().lower(),
                 generate_password_hash(password))
            )
            admin_role = con.execute(
                "SELECT id FROM roles WHERE name='ADMIN'"
            ).fetchone()['id']
            con.execute(
                'INSERT INTO user_roles (user_id, role_id) VALUES (?, ?)',
                (cursor.lastrowid, admin_role)
            )
            _log(con, cursor.lastrowid, 'create_admin', 'user', cursor.lastrowid)
    except sqlite3.IntegrityError as error:
        raise click.ClickException('اسم المستخدم أو البريد الإلكتروني مستخدم مسبقاً.') from error
    finally:
        con.close()
    click.echo(f'تم إنشاء حساب الإدارة: {username.strip()}')


@app.errorhandler(413)
def request_too_large(error):
    del error
    return jsonify({'error': 'حجم الطلب أكبر من الحد المسموح (5 ميغابايت).'}), 413


if __name__ == '__main__':
    if os.environ.get('APP_ENV') == 'production' and not os.environ.get('SECRET_KEY'):
        raise RuntimeError('يجب ضبط SECRET_KEY في بيئة الإنتاج.')
    port = int(os.environ.get('PORT', '5000'))
    app.run(host='127.0.0.1', port=port, debug=False, threaded=True)
