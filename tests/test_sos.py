"""비상연락처와 SOS 긴급 지원 테스트 (시연 모드: 문자·119는 모의, 관리자 접수만 DB에 저장)."""
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

os.environ['MODURO_QUIET'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402
from test_moduro import Client  # noqa: E402

GOOD = {'name': '김보호', 'phone': '010-2222-3333', 'relation': '부모', 'consent': True}


class SosTest(unittest.TestCase):
    _seq = 0

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.tmp.name) / 'sos.db'
        server.init_db(cls.db_path)
        cls.srv = server.make_server('127.0.0.1', 0)
        cls.base = f'http://127.0.0.1:{cls.srv.server_address[1]}'
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        server.close_all_connections()
        cls.tmp.cleanup()

    def setUp(self):
        server.LIMITER.clear()

    def db_exec(self, sql, args=()):
        conn = sqlite3.connect(self.db_path)
        try:
            cur = conn.execute(sql, args)
            conn.commit()
            return cur.fetchall()
        finally:
            conn.close()

    def user(self, role='requester', admin=False):
        SosTest._seq += 1
        n = SosTest._seq
        c = Client(self.base)
        _, r, _ = c.call('POST', '/api/signup/start', {'guardian_phone': '010-1234-5678', 'guardian_consent': True,
                                                       'name': f'긴급실명{n}', 'email': f's{n}@dgu.ac.kr'})
        c.call('POST', '/api/signup/complete', {'signup_token': r['signup_token'], 'username': f'sos_{n:03d}',
                                                'password': 'abcd1234', 'password_confirm': 'abcd1234'})
        _, me, _ = c.call('POST', '/api/login', {'username': f'sos_{n:03d}', 'password': 'abcd1234'})
        c.call('POST', '/api/me/role', {'role': role})
        c.call('PUT', '/api/me/profile', {'nickname': f'긴급닉{n}', 'department': '불교학부', 'student_id': f'20231{n:05d}',
                                          'birth_year': 2003, 'mbti': 'ISFJ', 'avatar': 2})
        c.id = me['user']['id']
        c.real_name = f'긴급실명{n}'
        if admin:
            self.db_exec('UPDATE users SET is_admin = 1 WHERE id = ?', (c.id,))
        return c

    # ------------------------------------------------------------ 비상연락처
    def test_contact_save_validate_edit(self):
        c = self.user()
        st, r, _ = c.call('GET', '/api/me/emergency-contact')
        self.assertEqual((st, r['contact']), (200, None))
        self.assertEqual(r['prefill_phone'], '010-1234-5678')        # 가입 때 적은 보호자 번호를 미리 채움
        for bad, field in (({**GOOD, 'name': ''}, 'name'), ({**GOOD, 'phone': '02-123-4567'}, 'phone'),
                           ({**GOOD, 'phone': '010-12-3456'}, 'phone'), ({**GOOD, 'relation': '이웃'}, 'relation'),
                           ({**GOOD, 'consent': False}, 'consent'), ({**GOOD, 'consent': 'true'}, 'consent')):
            st, res, _ = c.call('PUT', '/api/me/emergency-contact', bad)
            self.assertEqual((st, res.get('field')), (400, field), bad)
        st, res, _ = c.call('PUT', '/api/me/emergency-contact', {**GOOD, 'phone': '01022223333'})
        self.assertEqual((st, res['contact']['phone']), (200, '010-2222-3333'))
        st, res, _ = c.call('PUT', '/api/me/emergency-contact', {**GOOD, 'name': '이수정', 'relation': '친구'})
        self.assertEqual((st, res['contact']['name'], res['contact']['relation']), (200, '이수정', '친구'))
        self.assertEqual(self.db_exec('SELECT COUNT(*) FROM emergency_contacts WHERE user_id = ?', (c.id,))[0][0], 1)
        _, me, _ = c.call('GET', '/api/me')
        self.assertEqual(me['user']['emergency_contact']['name'], '이수정')

    def test_contact_and_sos_requester_only(self):
        comp = self.user(role='companion')
        self.assertEqual(comp.call('PUT', '/api/me/emergency-contact', GOOD)[0], 403)
        self.assertEqual(comp.call('GET', '/api/me/emergency-contact')[0], 403)
        self.assertEqual(comp.call('POST', '/api/sos', {})[0], 403)
        _, poll, _ = comp.call('GET', '/api/poll')
        self.assertIsNone(poll['sos'])
        self.assertEqual(Client(self.base).call('POST', '/api/sos', {})[0], 401)

    def test_guardian_info_absent_from_other_responses(self):
        a, b, admin = self.user(), self.user(), self.user(admin=True)
        a.call('PUT', '/api/me/emergency-contact', {**GOOD, 'name': '비밀보호자', 'phone': '010-7777-8888'})
        a.call('POST', '/api/sos', {'lat': 37.5585, 'lng': 126.9995})
        for who, path in ((b, f'/api/users/{a.id}'), (b, '/api/poll'), (admin, '/api/admin/sos'), (admin, '/api/poll'),
                          (admin, f'/api/users/{a.id}')):
            _, res, raw = who.call('GET', path)
            self.assertNotIn('비밀보호자', str(res), path)
            self.assertNotIn('010-7777-8888', str(res), path)
        # 관리자 목록에는 '등록됨' 표시만
        _, res, _ = admin.call('GET', '/api/admin/sos')
        mine = [r for r in res['sos'] if r['student_name'] == a.real_name][0]
        self.assertTrue(mine['contact_registered'])

    # ------------------------------------------------------------ SOS
    def test_sos_without_location_and_duplicate_and_new_after_resolved(self):
        a, admin = self.user(), self.user(admin=True)
        st, r, _ = a.call('POST', '/api/sos', {})                      # 위치 없이도 접수
        self.assertEqual((st, r['existing'], r['sos']['has_location']), (201, False, False))
        first = r['sos']['id']
        st, r, _ = a.call('POST', '/api/sos', {'lat': 37.5, 'lng': 127.0})   # 진행 중이면 새로 만들지 않고 기존 것
        self.assertEqual((st, r['existing'], r['sos']['id']), (200, True, first))
        self.assertEqual(self.db_exec('SELECT COUNT(*) FROM sos_requests WHERE user_id = ?', (a.id,))[0][0], 1)
        # DB 규칙으로도 중복 방지
        with self.assertRaises(sqlite3.IntegrityError):
            self.db_exec("INSERT INTO sos_requests (user_id, created_at) VALUES (?, 1)", (a.id,))
        # 잘못된 좌표는 거부
        self.assertEqual(a.call('POST', '/api/sos', {'lat': 999, 'lng': 0})[0], 400)
        # 처리 완료 뒤에는 새 요청 가능
        for to in ('responding', 'resolved'):
            self.assertEqual(admin.call('POST', f'/api/admin/sos/{first}/status', {'status': to})[0], 200)
        st, r, _ = a.call('POST', '/api/sos', {'lat': 37.5585, 'lng': 126.9995})
        self.assertEqual((st, r['existing']), (201, False))
        self.assertNotEqual(r['sos']['id'], first)

    def test_cancel_leaves_nothing_on_server(self):
        # 취소는 서버로 아무것도 보내지 않는다 (화면 쪽 규칙). 서버에는 요청이 만들어질 경로가 없음을 확인.
        a = self.user()
        a.call('GET', '/api/poll')
        self.assertEqual(self.db_exec('SELECT COUNT(*) FROM sos_requests WHERE user_id = ?', (a.id,))[0][0], 0)
        src = (Path(__file__).resolve().parents[1] / 'static' / 'sos.js').read_text(encoding='utf-8')
        cancel = src.split('function cancelCount()')[1].split('const sleep')[0]
        self.assertNotIn('call(', cancel)
        self.assertNotIn('fetch(', cancel)

    def test_admin_only_list_and_status(self):
        a, other, admin = self.user(), self.user(), self.user(admin=True)
        _, r, _ = a.call('POST', '/api/sos', {'lat': 37.5585, 'lng': 126.9995})
        sid = r['sos']['id']
        self.assertEqual(other.call('GET', '/api/admin/sos')[0], 403)
        self.assertEqual(a.call('POST', f'/api/admin/sos/{sid}/status', {'status': 'responding'})[0], 403)
        self.assertEqual(Client(self.base).call('GET', '/api/admin/sos')[0], 401)
        _, poll, _ = other.call('GET', '/api/poll')
        self.assertIsNone(poll['admin_sos'])
        _, res, _ = admin.call('GET', '/api/admin/sos')
        mine = [x for x in res['sos'] if x['id'] == sid][0]
        self.assertEqual((mine['student_name'], mine['status'], mine['lat']), (a.real_name, 'unconfirmed', 37.5585))
        # 건너뛰기·거꾸로·없는 번호
        self.assertEqual(admin.call('POST', f'/api/admin/sos/{sid}/status', {'status': 'resolved'})[0], 409)
        self.assertEqual(admin.call('POST', f'/api/admin/sos/{sid}/status', {'status': 'bogus'})[0], 400)
        self.assertEqual(admin.call('POST', '/api/admin/sos/99999/status', {'status': 'responding'})[0], 404)

    def test_student_sees_status_after_admin_change_and_unresolved_sorted_first(self):
        a, b, admin = self.user(), self.user(), self.user(admin=True)
        a.call('POST', '/api/sos', {})
        b.call('POST', '/api/sos', {})
        sid = a.call('GET', '/api/poll')[1]['sos']['id']
        self.assertEqual(a.call('GET', '/api/poll')[1]['sos']['status'], 'unconfirmed')
        admin.call('POST', f'/api/admin/sos/{sid}/status', {'status': 'responding'})
        self.assertEqual(a.call('GET', '/api/poll')[1]['sos']['status'], 'responding')
        self.assertEqual(b.call('GET', '/api/poll')[1]['sos']['status'], 'unconfirmed')     # 남의 변경은 안 보임
        admin.call('POST', f'/api/admin/sos/{sid}/status', {'status': 'resolved'})
        poll = a.call('GET', '/api/poll')[1]['sos']
        self.assertEqual(poll['status'], 'resolved')
        self.assertNotIn('lat', poll)                                                       # 본인 응답에도 좌표는 안 나감
        order = [x['status'] for x in admin.call('GET', '/api/admin/sos')[1]['sos']]
        self.assertEqual(order, sorted(order, key=['unconfirmed', 'responding', 'resolved'].index))


if __name__ == '__main__':
    unittest.main()
