"""동행 버킷리스트 테스트: 등록, 신청·승인, 정원·권한 규칙, 완료 확인, 도감·스탬프.

실행: python -m unittest discover -s tests -v   (moduro 폴더에서)
실제 서버를 임시 DB로 띄우고 HTTP로 요청을 보낸다. 시작 시각이 지난 상황은 임시 DB를 직접 고쳐서 만든다.
"""
import contextlib
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

os.environ['MODURO_QUIET'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402
from test_moduro import Client  # noqa: E402


class BucketTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.tmp.name) / 'bucket.db'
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

    _seq = 0

    def setUp(self):
        server.LIMITER.clear()

    def user(self):
        """가입·로그인까지 마친 사용자의 (클라이언트, 사용자 번호)"""
        BucketTest._seq += 1
        n = BucketTest._seq
        c = Client(self.base)
        st, res, _ = c.call('POST', '/api/signup/start', {'guardian_phone': '010-1234-5678', 'guardian_consent': True,
                                                          'name': '김동국', 'email': f'bk{n}@dgu.ac.kr'})
        self.assertEqual(st, 200, res)
        st, res, _ = c.call('POST', '/api/signup/complete', {'signup_token': res['signup_token'], 'username': f'bk_{n:03d}',
                                                             'password': 'abcd1234', 'password_confirm': 'abcd1234'})
        self.assertEqual(st, 201, res)
        st, res, _ = c.call('POST', '/api/login', {'username': f'bk_{n:03d}', 'password': 'abcd1234'})
        self.assertEqual(st, 200, res)
        st, me, _ = c.call('GET', '/api/me')
        self.assertEqual(st, 200, me)
        return c, me['user']['id']

    @contextlib.contextmanager
    def db(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def payload(self, **kw):
        d = {'title': '남산에서 함께 야경 보기', 'category': '여행·나들이', 'description': '천천히 둘러볼 친구를 찾아요.',
             'start_at': int(time.time()) + 3 * 86400, 'place': '동국대학교 정문', 'capacity': 4, 'tags': ['천천히 이동하기']}
        d.update(kw)
        return d

    def create(self, c, **kw):
        st, res, _ = c.call('POST', '/api/bucket/items', self.payload(**kw))
        self.assertEqual(st, 201, res)
        return res['item']

    def start_now(self, item_id):
        """활동 시작 시각이 지난 상황을 만든다 (임시 DB에서만)"""
        with self.db() as conn:
            conn.execute('UPDATE bucket_items SET start_at = ? WHERE id = ?', (int(time.time()) - 60, item_id))

    def join(self, owner, guest, guest_id, item_id):
        st, res, _ = guest.call('POST', f'/api/bucket/items/{item_id}/apply', {})
        self.assertEqual(st, 200, res)
        st, res, _ = owner.call('POST', f'/api/bucket/items/{item_id}/members/{guest_id}/accept', {})
        self.assertEqual(st, 200, res)
        return res['item']

    # ------------------------------------------------------------ 흐름
    def test_full_flow_and_stamp(self):
        a, _ = self.user()
        b, b_id = self.user()
        item = self.create(a)
        iid = item['id']
        self.assertEqual((item['accepted_n'], item['my_state'], item['status']), (1, 'owner', 'open'))

        st, res, _ = b.call('GET', '/api/bucket/items')
        self.assertTrue(any(i['id'] == iid for i in res['items']))
        st, res, _ = b.call('POST', f'/api/bucket/items/{iid}/apply', {})
        self.assertEqual((st, res['item']['my_state']), (200, 'pending'))
        # 승인 대기는 인원에 들어가지 않는다
        self.assertEqual(res['item']['accepted_n'], 1)
        st, res, _ = a.call('GET', f'/api/bucket/items/{iid}')
        self.assertEqual([x['user_id'] for x in res['item']['applicants']], [b_id])
        self.assertEqual(res['item']['pending_n'], 1)

        item = self.join_accept(a, b_id, iid)
        self.assertEqual(item['accepted_n'], 2)
        st, res, _ = b.call('GET', f'/api/bucket/items/{iid}')
        self.assertEqual((res['item']['my_state'], res['item']['accepted_n']), ('accepted', 2))
        self.assertNotIn('applicants', res['item'])          # 신청자 목록은 작성자에게만

        # 시작 전에는 완료 요청 불가
        st, res, _ = a.call('POST', f'/api/bucket/items/{iid}/complete', {})
        self.assertEqual(st, 409)
        self.start_now(iid)
        st, res, _ = a.call('POST', f'/api/bucket/items/{iid}/complete', {})
        self.assertEqual((st, res['item']['status']), (200, 'done'))
        self.assertEqual(res['new_stamp']['name'], '새로운 발걸음')
        # 작성자는 완료 요청을 두 번 할 수 없다
        st, res, _ = a.call('POST', f'/api/bucket/items/{iid}/complete', {})
        self.assertEqual(st, 409)

        # 참여자는 자기가 눌러야 도감에 기록된다
        st, book_b, _ = b.call('GET', '/api/bucket/book')
        self.assertEqual(book_b['stats']['achieved'], 0)
        st, res, _ = b.call('POST', f'/api/bucket/items/{iid}/confirm', {})
        self.assertEqual((st, res['new_stamp']['category']), (200, '여행·나들이'))
        st, res, _ = b.call('POST', f'/api/bucket/items/{iid}/confirm', {})
        self.assertEqual(st, 409)                              # 중복 기록 금지

        st, book_a, _ = a.call('GET', '/api/bucket/book')
        st, book_b, _ = b.call('GET', '/api/bucket/book')
        for book in (book_a, book_b):
            self.assertEqual(book['stats'], {'achieved': 1, 'friends': 1, 'stamps': 1, 'stamp_total': 7})
            trip = next(s for s in book['stamps'] if s['category'] == '여행·나들이')
            self.assertTrue(trip['earned'] and trip['first_at'])
            self.assertEqual(book['records'][0]['confirmed_n'], 2)
            self.assertEqual(sum(1 for s in book['stamps'] if s['earned']), 1)

        # 같은 카테고리의 두 번째 활동은 새 스탬프가 아니다
        item2 = self.create(a)
        self.join_accept(a, b_id, item2['id'], apply_with=b)
        self.start_now(item2['id'])
        st, res, _ = a.call('POST', f'/api/bucket/items/{item2["id"]}/complete', {})
        self.assertEqual((st, res['new_stamp']), (200, None))
        st, book_a, _ = a.call('GET', '/api/bucket/book')
        self.assertEqual((book_a['stats']['achieved'], book_a['stats']['friends'], book_a['stats']['stamps']), (2, 1, 1))

    def join_accept(self, owner, guest_id, iid, apply_with=None):
        if apply_with is not None:
            st, res, _ = apply_with.call('POST', f'/api/bucket/items/{iid}/apply', {})
            self.assertEqual(st, 200, res)
        st, res, _ = owner.call('POST', f'/api/bucket/items/{iid}/members/{guest_id}/accept', {})
        self.assertEqual(st, 200, res)
        return res['item']

    # ------------------------------------------------------------ 규칙
    def test_apply_rules(self):
        a, a_id = self.user()
        b, b_id = self.user()
        iid = self.create(a)['id']
        st, res, _ = a.call('POST', f'/api/bucket/items/{iid}/apply', {})
        self.assertEqual(st, 400)                              # 자기 글 신청 금지
        self.assertEqual(b.call('POST', f'/api/bucket/items/{iid}/apply', {})[0], 200)
        self.assertEqual(b.call('POST', f'/api/bucket/items/{iid}/apply', {})[0], 409)   # 중복 신청 금지
        # 신청 취소 후에는 다시 신청할 수 있다
        self.assertEqual(b.call('POST', f'/api/bucket/items/{iid}/withdraw', {})[0], 200)
        self.assertEqual(b.call('POST', f'/api/bucket/items/{iid}/apply', {})[0], 200)
        # 거절되면 다시 신청할 수 없다
        self.assertEqual(a.call('POST', f'/api/bucket/items/{iid}/members/{b_id}/reject', {})[0], 200)
        st, res, _ = b.call('POST', f'/api/bucket/items/{iid}/apply', {})
        self.assertEqual(st, 409)
        st, res, _ = b.call('GET', f'/api/bucket/items/{iid}')
        self.assertEqual(res['item']['my_state'], 'rejected')
        # 로그인하지 않으면 401
        self.assertEqual(Client(self.base).call('GET', '/api/bucket/items')[0], 401)
        self.assertEqual(b.call('POST', '/api/bucket/items/999999/apply', {})[0], 404)
        self.assertEqual(b.call('POST', '/api/bucket/items/' + '9' * 30 + '/apply', {})[0], 404)

    def test_capacity_and_reopen(self):
        a, _ = self.user()
        guests = [self.user() for _ in range(3)]
        iid = self.create(a, capacity=3)['id']
        for g, _ in guests:
            self.assertEqual(g.call('POST', f'/api/bucket/items/{iid}/apply', {})[0], 200)
        self.assertEqual(a.call('POST', f'/api/bucket/items/{iid}/members/{guests[0][1]}/accept', {})[0], 200)
        st, res, _ = a.call('POST', f'/api/bucket/items/{iid}/members/{guests[1][1]}/accept', {})
        self.assertEqual((st, res['item']['status'], res['item']['accepted_n']), (200, 'full', 3))
        st, res, _ = a.call('POST', f'/api/bucket/items/{iid}/members/{guests[2][1]}/accept', {})
        self.assertEqual(st, 409)                              # 정원 초과 금지
        # 정원이 차면 새 신청도 막힌다
        late, _ = self.user()
        self.assertEqual(late.call('POST', f'/api/bucket/items/{iid}/apply', {})[0], 409)
        # 확정 참여자가 취소하면 다시 모집 중
        st, res, _ = guests[0][0].call('POST', f'/api/bucket/items/{iid}/withdraw', {})
        self.assertEqual((st, res['item']['status'], res['item']['accepted_n']), (200, 'open', 2))
        self.assertEqual(a.call('POST', f'/api/bucket/items/{iid}/members/{guests[2][1]}/accept', {})[0], 200)

    def test_concurrent_accepts_never_exceed_capacity(self):
        a, _ = self.user()
        guests = [self.user() for _ in range(6)]
        iid = self.create(a, capacity=3)['id']
        for g, _ in guests:
            self.assertEqual(g.call('POST', f'/api/bucket/items/{iid}/apply', {})[0], 200)
        with ThreadPoolExecutor(max_workers=6) as ex:
            codes = list(ex.map(lambda g: a.call('POST', f'/api/bucket/items/{iid}/members/{g[1]}/accept', {})[0], guests))
        self.assertEqual(sorted(codes).count(200), 2, codes)
        with self.db() as conn:
            n = conn.execute("SELECT COUNT(*) FROM bucket_members WHERE item_id = ? AND status = 'accepted'", (iid,)).fetchone()[0]
            st = conn.execute('SELECT status FROM bucket_items WHERE id = ?', (iid,)).fetchone()[0]
        self.assertEqual((n, st), (3, 'full'))

    def test_only_author_can_manage(self):
        a, _ = self.user()
        b, b_id = self.user()
        c, c_id = self.user()
        iid = self.create(a)['id']
        b.call('POST', f'/api/bucket/items/{iid}/apply', {})
        # 신청자 본인이나 남이 수락/거절/취소/완료 요청을 할 수 없다
        for who in (b, c):
            self.assertEqual(who.call('POST', f'/api/bucket/items/{iid}/members/{b_id}/accept', {})[0], 403)
            self.assertEqual(who.call('POST', f'/api/bucket/items/{iid}/members/{b_id}/reject', {})[0], 403)
            self.assertEqual(who.call('POST', f'/api/bucket/items/{iid}/cancel', {})[0], 403)
            self.assertEqual(who.call('POST', f'/api/bucket/items/{iid}/complete', {})[0], 403)
        # 승인되지 않은 사람은 완료 확인을 할 수 없다
        self.join_accept(a, b_id, iid)
        self.start_now(iid)
        self.assertEqual(a.call('POST', f'/api/bucket/items/{iid}/complete', {})[0], 200)
        self.assertEqual(c.call('POST', f'/api/bucket/items/{iid}/confirm', {})[0], 403)
        st, book, _ = c.call('GET', '/api/bucket/book')
        self.assertEqual(book['stats']['achieved'], 0)
        # 끝난 활동에는 신청할 수 없다
        self.assertEqual(c.call('POST', f'/api/bucket/items/{iid}/apply', {})[0], 409)

    def test_complete_needs_a_confirmed_friend(self):
        a, _ = self.user()
        b, b_id = self.user()
        iid = self.create(a)['id']
        self.start_now(iid)
        st, res, _ = a.call('POST', f'/api/bucket/items/{iid}/complete', {})
        self.assertEqual(st, 409)                              # 혼자서는 완료할 수 없다
        # 활동 시간이 지나면 신청과 수락이 막힌다
        self.assertEqual(b.call('POST', f'/api/bucket/items/{iid}/apply', {})[0], 409)

    def test_cancel_activity(self):
        a, _ = self.user()
        b, b_id = self.user()
        iid = self.create(a)['id']
        b.call('POST', f'/api/bucket/items/{iid}/apply', {})
        st, res, _ = a.call('POST', f'/api/bucket/items/{iid}/cancel', {})
        self.assertEqual((st, res['item']['status']), (200, 'cancelled'))
        self.assertEqual(a.call('POST', f'/api/bucket/items/{iid}/members/{b_id}/accept', {})[0], 409)
        self.assertEqual(b.call('POST', f'/api/bucket/items/{iid}/apply', {})[0], 409)
        st, res, _ = b.call('GET', '/api/bucket/items')
        self.assertFalse(any(i['id'] == iid for i in res['items']))   # 취소된 활동은 모집 목록에서 빠진다

    def test_started_member_cannot_withdraw(self):
        a, _ = self.user()
        b, b_id = self.user()
        iid = self.create(a)['id']
        self.join_accept(a, b_id, iid, apply_with=b)
        self.start_now(iid)
        self.assertEqual(b.call('POST', f'/api/bucket/items/{iid}/withdraw', {})[0], 409)

    def test_mine_lists(self):
        a, _ = self.user()
        b, b_id = self.user()
        iid = self.create(a)['id']
        b.call('POST', f'/api/bucket/items/{iid}/apply', {})
        st, res, _ = a.call('GET', '/api/bucket/mine')
        self.assertEqual([i['id'] for i in res['created']], [iid])
        self.assertEqual(res['created'][0]['pending_n'], 1)
        self.assertEqual(res['applied'], [])
        st, res, _ = b.call('GET', '/api/bucket/mine')
        self.assertEqual(res['created'], [])
        self.assertEqual([(i['id'], i['my_state']) for i in res['applied']], [(iid, 'pending')])

    # ------------------------------------------------------------ 입력 검사
    def test_validation(self):
        a, _ = self.user()
        bad = [
            {'title': ''}, {'title': 'ㄱ' * 51}, {'category': '없는 분류'}, {'description': ''}, {'description': 'ㄱ' * 501},
            {'place': ' '}, {'capacity': 1}, {'capacity': 11}, {'capacity': '4'}, {'capacity': True},
            {'start_at': int(time.time()) - 100}, {'start_at': 'tomorrow'}, {'start_at': int(time.time()) + 10 ** 9},
            {'tags': 'x'}, {'tags': ['가' * 21]}, {'tags': [1]}, {'tags': ['a'] * 9},
        ]
        for extra in bad:
            st, res, _ = a.call('POST', '/api/bucket/items', self.payload(**extra))
            self.assertEqual(st, 400, (extra, res))
        st, res, _ = a.call('POST', '/api/bucket/items', self.payload(title='  공백   정리  ', tags=['중간 휴식', '중간 휴식', '직접 쓴 조건']))
        self.assertEqual(st, 201, res)
        self.assertEqual(res['item']['title'], '공백 정리')
        self.assertEqual(res['item']['tags'], ['중간 휴식', '직접 쓴 조건'])
        self.assertEqual(a.call('POST', '/api/bucket/items', b'not json')[0], 400)
        self.assertEqual(a.call('GET', '/api/bucket/items?category=' + quote('없음'))[0], 400)

    def test_category_filter_and_no_private_data(self):
        a, _ = self.user()
        b, _ = self.user()
        self.create(a, category='캠퍼스', title='축제 즐기기')
        st, res, _ = b.call('GET', '/api/bucket/items?category=' + quote('캠퍼스'))
        self.assertEqual(st, 200)
        self.assertTrue(res['items'] and all(i['category'] == '캠퍼스' for i in res['items']))
        text = str(res)
        for secret in ('guardian', 'phone', '010-', 'password', 'email'):
            self.assertNotIn(secret, text)


if __name__ == '__main__':
    unittest.main()
