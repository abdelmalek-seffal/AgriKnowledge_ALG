import os
import re
import tempfile
import unittest
from io import BytesIO
from PIL import Image

TEST_TEMP_DIR = tempfile.TemporaryDirectory(prefix='agriknowledge-tests-')
TEST_DATA_DIR = TEST_TEMP_DIR.name
unittest.addModuleCleanup(TEST_TEMP_DIR.cleanup)
os.environ['AGRI_DATA_DIR'] = TEST_DATA_DIR

import database  # noqa: E402
from app import app  # noqa: E402
from werkzeug.security import check_password_hash, generate_password_hash  # noqa: E402


class AgriKnowledgeSystemTests(unittest.TestCase):
    @staticmethod
    def png_bytes():
        buffer = BytesIO()
        Image.new('RGB', (2, 2), 'green').save(buffer, format='PNG')
        return buffer.getvalue()

    def setUp(self):
        app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        self.admin_client = app.test_client()
        self.user_client = app.test_client()
        self.other_client = app.test_client()
        con = database.connect()
        try:
            with con:
                for table in (
                    'plant_images', 'notifications', 'activity_logs', 'fertilization_records',
                    'watering_records', 'plant_observations', 'user_plants', 'fields',
                    'user_roles', 'users'
                ):
                    con.execute(f'DELETE FROM {table}')
                cursor = con.execute(
                    '''INSERT INTO users (full_name, username, email, password_hash)
                       VALUES (?, ?, ?, ?)''',
                    ('مدير الاختبار', 'admin-test', 'admin-test@example.com',
                     generate_password_hash('a-secure-test-password'))
                )
                self.admin_id = cursor.lastrowid
                admin_role = con.execute(
                    "SELECT id FROM roles WHERE name='ADMIN'"
                ).fetchone()['id']
                con.execute(
                    'INSERT INTO user_roles (user_id, role_id) VALUES (?, ?)',
                    (self.admin_id, admin_role)
                )
        finally:
            con.close()
        self.login(self.admin_client, 'admin-test', 'a-secure-test-password')

    def csrf(self, client):
        response = client.get('/')
        self.assertEqual(response.status_code, 200)
        token = re.search(rb'<meta name="csrf-token" content="([^"]+)"', response.data)
        self.assertIsNotNone(token)
        return token.group(1).decode()

    def login(self, client, identity, password):
        response = client.get('/login')
        token = re.search(rb'name="csrf_token" value="([^"]+)"', response.data).group(1).decode()
        return client.post('/login', data={
            'identity': identity, 'password': password, 'csrf_token': token
        }, follow_redirects=False)

    def register(self, client, username, email):
        response = client.get('/register')
        token = re.search(rb'name="csrf_token" value="([^"]+)"', response.data).group(1).decode()
        return client.post('/register', data={
            'full_name': f'مستخدم {username}', 'username': username, 'email': email,
            'password': 'a-user-password', 'confirm_password': 'a-user-password',
            'csrf_token': token
        })

    def test_registration_login_wrong_password_and_logout(self):
        response = self.register(self.user_client, 'grower-one', 'grower-one@example.com')
        self.assertEqual(response.status_code, 302)
        con = database.connect()
        try:
            user = con.execute(
                'SELECT password_hash FROM users WHERE username=?', ('grower-one',)
            ).fetchone()
            self.assertTrue(check_password_hash(user['password_hash'], 'a-user-password'))
            self.assertNotEqual(user['password_hash'], 'a-user-password')
        finally:
            con.close()
        token = self.csrf(self.user_client)
        password_change = self.user_client.put('/api/account', json={
            'full_name': 'اسم محدث', 'username': 'grower-one',
            'email': 'grower-one@example.com', 'current_password': 'wrong-password',
            'new_password': 'updated-user-password', 'confirm_password': 'updated-user-password'
        }, headers={'X-CSRF-Token': token})
        self.assertEqual(password_change.status_code, 400)
        password_change = self.user_client.put('/api/account', json={
            'full_name': 'اسم محدث', 'username': 'grower-one',
            'email': 'grower-one@example.com', 'current_password': 'a-user-password',
            'new_password': 'updated-user-password', 'confirm_password': 'updated-user-password'
        }, headers={'X-CSRF-Token': token})
        self.assertEqual(password_change.status_code, 200)
        wrong_client = app.test_client()
        bad_login = self.login(wrong_client, 'grower-one', 'wrong-password')
        self.assertEqual(bad_login.status_code, 200)
        self.assertIn('بيانات الدخول غير صحيحة'.encode(), bad_login.data)
        logout_token = self.csrf(self.user_client)
        logout = self.user_client.post('/logout', data={'csrf_token': logout_token})
        self.assertEqual(logout.status_code, 302)
        self.assertIsNone(self.user_client.get('/api/auth/me').json['user'])
        self.assertEqual(self.login(self.user_client, 'grower-one', 'updated-user-password').status_code, 302)

    def test_admin_only_public_crop_management_and_user_dashboard(self):
        data = {
            'id': 'test-crop', 'ar': 'محصول اختباري', 'scientific': 'Testus cropus',
            'group': 'اختبار', 'soil': 'تربة جيدة'
        }
        forbidden = self.user_client.post('/api/crops', json=data, headers={
            'X-CSRF-Token': self.csrf(self.user_client)
        })
        self.assertEqual(forbidden.status_code, 401)
        self.register(self.user_client, 'grower-two', 'grower-two@example.com')
        forbidden = self.user_client.post('/api/crops', json=data, headers={
            'X-CSRF-Token': self.csrf(self.user_client)
        })
        self.assertEqual(forbidden.status_code, 403)
        self.assertEqual(self.user_client.get('/admin').status_code, 403)
        self.assertEqual(self.admin_client.get('/admin').status_code, 200)
        home = self.user_client.get('/')
        self.assertNotIn('data-view="add"', home.data.decode())
        invalid_crop = dict(data, id='../not-a-valid-id')
        self.assertEqual(self.admin_client.post('/api/crops', json=invalid_crop, headers={
            'X-CSRF-Token': self.csrf(self.admin_client)
        }).status_code, 400)
        self.assertEqual(self.admin_client.post('/api/crops', json=data, headers={
            'X-CSRF-Token': self.csrf(self.admin_client)
        }).status_code, 201)
        self.assertEqual(self.admin_client.get('/api/crops/test-crop').json['ar'], 'محصول اختباري')
        image_upload = self.admin_client.post(
            '/api/crops/test-crop/image',
            data={'image': (BytesIO(self.png_bytes()), 'crop.png')},
            headers={'X-CSRF-Token': self.csrf(self.admin_client)}
        )
        self.assertEqual(image_upload.status_code, 200, image_upload.get_data(as_text=True))
        crop_image = self.user_client.get(image_upload.json['url'])
        self.assertEqual(crop_image.status_code, 200)
        crop_image.close()
        self.assertEqual(self.admin_client.put('/api/crops/test-crop', json={
            'ar': 'محصول معدل', 'scientific': 'Testus cropus', 'group': 'اختبار'
        }, headers={'X-CSRF-Token': self.csrf(self.admin_client)}).status_code, 200)
        delete_crop = self.admin_client.delete('/api/crops/test-crop', headers={
            'X-CSRF-Token': self.csrf(self.admin_client)
        })
        self.assertEqual(delete_crop.status_code, 200)
        self.assertEqual(self.user_client.get(image_upload.json['url']).status_code, 404)
        source = {
            'id': 'test-source', 'title': 'مرجع اختبار', 'organization': 'جامعة',
            'url': 'https://example.com/agri', 'note': 'مرجع مؤقت'
        }
        self.assertEqual(self.user_client.post('/api/sources', json=source, headers={
            'X-CSRF-Token': self.csrf(self.user_client)
        }).status_code, 403)
        self.assertEqual(self.admin_client.post('/api/sources', json=source, headers={
            'X-CSRF-Token': self.csrf(self.admin_client)
        }).status_code, 201)
        source['title'] = 'مرجع معدل'
        self.assertEqual(self.admin_client.put('/api/sources/test-source', json=source, headers={
            'X-CSRF-Token': self.csrf(self.admin_client)
        }).status_code, 200)
        self.assertEqual(self.admin_client.delete('/api/sources/test-source', headers={
            'X-CSRF-Token': self.csrf(self.admin_client)
        }).status_code, 200)
        nutrient = {
            'symbol': 'Xx', 'name': 'عنصر تجريبي', 'class': 'عنصر رئيسي',
            'mobility': 'متحرك', 'visual': 'أعراض محتملة',
            'verify': 'تحليل مخبري', 'caution': 'قد تتشابه الأعراض'
        }
        self.assertEqual(self.user_client.post('/api/nutrients', json=nutrient, headers={
            'X-CSRF-Token': self.csrf(self.user_client)
        }).status_code, 403)
        self.assertEqual(self.admin_client.post('/api/nutrients', json=nutrient, headers={
            'X-CSRF-Token': self.csrf(self.admin_client)
        }).status_code, 201)
        nutrient_image = self.admin_client.post(
            '/api/nutrients/Xx/image',
            data={'image': (BytesIO(self.png_bytes()), 'symptom.png')},
            headers={'X-CSRF-Token': self.csrf(self.admin_client)}
        )
        self.assertEqual(nutrient_image.status_code, 200, nutrient_image.get_data(as_text=True))
        symptom_image = self.user_client.get(nutrient_image.json['url'])
        self.assertEqual(symptom_image.status_code, 200)
        symptom_image.close()
        nutrient['name'] = 'عنصر معدل'
        self.assertEqual(self.admin_client.put('/api/nutrients/Xx', json=nutrient, headers={
            'X-CSRF-Token': self.csrf(self.admin_client)
        }).status_code, 200)
        delete_nutrient = self.admin_client.delete('/api/nutrients/Xx', headers={
            'X-CSRF-Token': self.csrf(self.admin_client)
        })
        self.assertEqual(delete_nutrient.status_code, 200)
        self.assertEqual(self.user_client.get(nutrient_image.json['url']).status_code, 404)

    def test_personal_data_records_images_and_cross_user_isolation(self):
        self.register(self.user_client, 'owner-one', 'owner-one@example.com')
        self.register(self.other_client, 'owner-two', 'owner-two@example.com')
        crop = self.admin_client.get('/api/crops').json['items'][0]
        owner_token = self.csrf(self.user_client)
        field_response = self.user_client.post('/api/fields', json={
            'name': 'الحقل الشمالي', 'area': 250, 'area_unit': 'm2',
            'soil_type': 'طميية', 'ph': 6.8, 'ec': 0.4
        }, headers={'X-CSRF-Token': owner_token})
        self.assertEqual(field_response.status_code, 201)
        field_id = field_response.json['id']
        plant_response = self.user_client.post('/api/farm/plants', json={
            'crop_id': crop['id'], 'field_id': field_id, 'variety': 'صنف محلي',
            'plant_count': '20'
        }, headers={'X-CSRF-Token': owner_token})
        self.assertEqual(plant_response.status_code, 201)
        plant_id = plant_response.json['id']

        self.assertEqual(self.other_client.get('/api/farm/plants').status_code, 200)
        self.assertEqual(self.other_client.get('/api/farm/plants').json['items'], [])
        self.assertEqual(self.other_client.get(f'/api/farm/plants/{plant_id}').status_code, 404)
        self.assertEqual(self.other_client.get(f'/api/fields/{field_id}/images').status_code, 404)
        self.assertEqual(self.user_client.get(f'/api/farm/plants/{plant_id + 999}').status_code, 404)
        self.assertEqual(self.other_client.delete(f'/api/farm/plants/{plant_id}', headers={
            'X-CSRF-Token': self.csrf(self.other_client)
        }).status_code, 404)

        observe = self.user_client.post(f'/api/farm/plants/{plant_id}/observations', json={
            'health_status': 'سليم', 'temperature': 24, 'soil_moisture': 41,
            'air_humidity': 55, 'height': 18, 'leaf_count': 7
        }, headers={'X-CSRF-Token': owner_token})
        self.assertEqual(observe.status_code, 201)
        watering = self.user_client.post(f'/api/farm/plants/{plant_id}/watering', json={
            'water_liters': 3, 'method': 'تنقيط', 'duration_minutes': 10
        }, headers={'X-CSRF-Token': owner_token})
        self.assertEqual(watering.status_code, 201)
        fertilizer = self.user_client.post(f'/api/farm/plants/{plant_id}/fertilization', json={
            'fertilizer_type': 'سماد اختباري', 'npk': '10-10-10',
            'quantity': 0.2, 'method': 'إضافة أرضية'
        }, headers={'X-CSRF-Token': owner_token})
        self.assertEqual(fertilizer.status_code, 201)
        image_response = self.user_client.post(
            f'/api/farm/plants/{plant_id}/images',
            data={'image': (BytesIO(self.png_bytes()), 'plant.png'),
                  'caption': 'صورة اليوم'},
            headers={'X-CSRF-Token': owner_token}
        )
        self.assertEqual(image_response.status_code, 201, image_response.get_data(as_text=True))
        image_fetch = self.user_client.get(image_response.json['url'])
        self.assertEqual(image_fetch.status_code, 200)
        image_fetch.close()
        self.assertEqual(self.other_client.get(image_response.json['url']).status_code, 404)
        self.assertEqual(self.other_client.delete(image_response.json['url'], headers={
            'X-CSRF-Token': self.csrf(self.other_client)
        }).status_code, 404)
        self.assertEqual(self.user_client.delete(image_response.json['url'], headers={
            'X-CSRF-Token': owner_token
        }).status_code, 200)
        self.assertEqual(self.user_client.get(image_response.json['url']).status_code, 404)
        field_image = self.user_client.post(
            f'/api/fields/{field_id}/images',
            data={'image': (BytesIO(self.png_bytes()), 'field.png')},
            headers={'X-CSRF-Token': owner_token}
        )
        self.assertEqual(field_image.status_code, 201, field_image.get_data(as_text=True))

        reminder = self.user_client.post('/api/notifications', json={
            'title': 'موعد سقي', 'kind': 'watering', 'plant_id': plant_id,
            'due_at': '2030-01-01T10:00'
        }, headers={'X-CSRF-Token': owner_token})
        self.assertEqual(reminder.status_code, 201)
        summary = self.user_client.get('/api/farm/summary').json
        self.assertEqual((summary['fields'], summary['plants'], summary['watering'],
                          summary['fertilization']), (1, 1, 1, 1))

    def test_csrf_required_and_cli_admin_password_is_hashed(self):
        self.register(self.user_client, 'grower-three', 'grower-three@example.com')
        response = self.user_client.post('/api/fields', json={'name': 'No CSRF'})
        self.assertEqual(response.status_code, 400)
        runner = app.test_cli_runner()
        result = runner.invoke(app.cli, [
            'create-admin', '--username', 'new-admin', '--email', 'new-admin@example.com',
            '--name', 'مدير جديد'
        ], input='very-strong-admin-password\nvery-strong-admin-password\n')
        self.assertEqual(result.exit_code, 0, result.output)
        con = database.connect()
        try:
            user = con.execute(
                'SELECT password_hash FROM users WHERE username=?', ('new-admin',)
            ).fetchone()
            self.assertTrue(check_password_hash(user['password_hash'], 'very-strong-admin-password'))
        finally:
            con.close()


if __name__ == '__main__':
    unittest.main()
