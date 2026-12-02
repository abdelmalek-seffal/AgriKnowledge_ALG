# -*- coding: utf-8 -*-
import os
import hmac
from flask import Flask, jsonify, render_template, request
from database import initialize, list_crops, get_crop, get_nutrients, get_sources, groups, add_crop

app = Flask(__name__)
app.config['JSON_AS_ASCII'] = False
initialize()

@app.get('/')
def home():
    return render_template('index.html')

@app.get('/api/crops')
def api_crops():
    q = request.args.get('q','').strip()
    group = request.args.get('group','').strip()
    season = request.args.get('season','').strip()
    nutrient = request.args.get('nutrient','').strip()
    ph_raw = request.args.get('ph','').strip()
    try: ph = float(ph_raw) if ph_raw else None
    except ValueError: return jsonify({'error':'قيمة pH غير صالحة'}), 400
    crops = list_crops(q=q, group=group, season=season, nutrient=nutrient, ph=ph)
    return jsonify({'items': crops, 'count': len(crops)})

@app.get('/api/crops/<crop_id>')
def api_crop_detail(crop_id):
    item = get_crop(crop_id)
    if not item: return jsonify({'error':'النبات غير موجود'}), 404
    return jsonify(item)

@app.get('/api/nutrients')
def api_nutrients(): return jsonify({'items': get_nutrients()})

@app.get('/api/sources')
def api_sources(): return jsonify({'items': get_sources()})

@app.get('/api/groups')
def api_groups(): return jsonify({'items': groups()})

@app.post('/api/crops')
def api_add_crop():
    admin_key = os.environ.get('ADMIN_API_KEY')
    if os.environ.get('APP_ENV') == 'production' and not admin_key:
        return jsonify({'error': 'إضافة النباتات غير مهيأة على الخادم.'}), 503
    if admin_key and not hmac.compare_digest(request.headers.get('X-Admin-Key', ''), admin_key):
        return jsonify({'error': 'مفتاح الإدارة غير صالح.'}), 401
    data = request.get_json(silent=True) or {}
    try:
        add_crop(data)
        return jsonify({'ok':True,'message':'تمت إضافة النبات إلى قاعدة البيانات.'}), 201
    except ValueError as e:
        return jsonify({'error':str(e)}), 400
    except Exception as e:
        return jsonify({'error':'تعذر حفظ السجل. تحقق من عدم تكرار المعرّف.','detail':str(e)}), 409

@app.get('/health')
def health(): return jsonify({'status':'ok','database':'sqlite'})

if __name__ == '__main__':
    # محلياً فقط افتراضياً. لا تغيّر host إلى 0.0.0.0 قبل إعداد الحماية.
    port = int(os.environ.get('PORT', '5000'))
    app.run(host='127.0.0.1', port=port, debug=False, threaded=True)
