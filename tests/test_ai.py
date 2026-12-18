"""모두로 4단계 테스트: AI 안내(자료 검색·출처·모르면 모른다고 답하기), 키 관리, 3D 자리.

실행: python -m unittest discover -s tests -v   (moduro 폴더에서)
외부 AI는 실제로 부르지 않고, 내 PC에서 도는 가짜 AI 서버로 '요청이 제대로 나가는지'만 확인한다.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import StringIO
from pathlib import Path
from unittest import mock

os.environ['MODURO_QUIET'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import chatbot_core  # noqa: E402
import keystore  # noqa: E402
import server  # noqa: E402
from test_moduro import Client  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FAKE_KEY = 'fake-key-0123456789-ABCDEFGHIJ'
NO_KEYS = {'OPENROUTER_API_KEY': '', 'ANTHROPIC_API_KEY': ''}


class FakeAI:
    """OpenRouter/Anthropic 흉내를 내는 로컬 서버. 받은 요청을 기록한다."""

    def __init__(self, reply='파란 자료에 따르면 신청서를 센터에 내면 돼요 [1].', status=200):
        self.reply, self.status, self.requests = reply, status, []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                outer.requests.append({'path': self.path, 'headers': {k.lower(): v for k, v in self.headers.items()}, 'body': body})
                if outer.status != 200:
                    self.send_response(outer.status)
                    self.end_headers()
                    self.wfile.write(b'{"error":"boom"}')
                    return
                if self.path.endswith('/messages'):
                    data = {'content': [{'type': 'text', 'text': outer.reply}]}
                else:
                    data = {'choices': [{'message': {'content': outer.reply}}]}
                raw = json.dumps(data).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.httpd = HTTPServer(('127.0.0.1', 0), H)
        self.url = f'http://127.0.0.1:{self.httpd.server_address[1]}'
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class ChatbotSearchTest(unittest.TestCase):
    """키가 없는 상태(자료 검색 모드)에서의 동작"""

    def setUp(self):
        self.env = mock.patch.dict(os.environ, {**NO_KEYS, 'MODURO_ENV_FILE': str(Path(tempfile.gettempdir()) / 'no_such.env'),
                                                 'MODURO_KEY_DIR': str(Path(tempfile.gettempdir()) / 'no_such_keys')})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_corpus_loaded(self):
        st = chatbot_core.status()
        self.assertEqual(st['school_docs'], 92)
        self.assertEqual(st['law_files'], 4)
        self.assertGreater(st['chunks'], 300)
        self.assertFalse(st['ai'])

    def test_school_question_finds_matching_notice_with_source(self):
        r = chatbot_core.answer('수업도우미 신청 방법 알려줘')
        self.assertEqual((r['mode'], r['found']), ('search', True))
        titles = ' '.join(s['title'] for s in r['sources'])
        self.assertIn('도우미', titles)
        for s in r['sources']:
            self.assertTrue(s['title'] and s['snippet'])
            self.assertTrue(s['url'].startswith('https://'), s['url'])
        self.assertTrue(any('scsd.dongguk.edu' in s['url'] for s in r['sources']))

    def test_law_question_cites_article(self):
        r = chatbot_core.answer('특수교육대상자는 어떻게 선정돼요?')
        self.assertTrue(r['found'])
        self.assertIn('특수교육대상자의 선정', r['sources'][0]['title'])
        self.assertIn('law.go.kr', r['sources'][0]['url'])
        r = chatbot_core.answer('장애인차별금지법의 목적이 뭐예요')
        self.assertIn('차별금지법', r['sources'][0]['title'])

    def test_phone_question_uses_center_page(self):
        r = chatbot_core.answer('센터 전화번호 알려줘')
        self.assertTrue(r['found'])
        self.assertTrue(any('02-2260-8806' in s['snippet'] for s in r['sources']))

    def test_answer_text_is_grounded_not_invented(self):
        r = chatbot_core.answer('시험 시간 연장이 가능한가요')
        self.assertEqual(r['mode'], 'search')
        self.assertNotRegex(r['answer'], r'\d+분')          # 검색 모드의 답변문은 자료를 가리킬 뿐, 새 사실을 만들지 않음
        self.assertTrue(r['sources'])

    def test_facility_location_questions_say_not_in_materials(self):
        for q in ('엘리베이터 어디 있어요?', '중앙도서관 경사로 위치 알려줘', '장애인 화장실 몇 층에 있나요', '본관 승강기 위치가 궁금해요',
                  '편의시설 위치가 궁금해요', '휠체어 리프트 설치 위치'):
            r = chatbot_core.answer(q)
            self.assertFalse(r['found'], q)
            self.assertEqual(r['mode'], 'none', q)
            self.assertTrue(r['answer'].startswith('자료에 없어요, 센터에 문의해 주세요.'), (q, r['answer']))
            self.assertEqual(r['sources'], [], q)

    def test_unrelated_questions_not_made_up(self):
        for q in ('오늘 날씨 어때', '피자 맛집 추천해줘', '비트코인 가격 알려줘', 'asdf qwer zxcv'):
            r = chatbot_core.answer(q)
            self.assertFalse(r['found'], q)
            self.assertIn('자료에 없어요, 센터에 문의해 주세요.', r['answer'], q)
            self.assertEqual(r['sources'], [], q)

    def test_empty_and_long_question(self):
        self.assertFalse(chatbot_core.answer('')['found'])
        self.assertFalse(chatbot_core.answer('   ')['found'])
        r = chatbot_core.answer('수업도우미 ' * 500)          # 아주 긴 질문도 오류 없이 처리
        self.assertIn(r['mode'], ('search', 'none'))

    def test_center_location_question_is_answerable(self):
        """'센터가 어디 있는지'는 자료에 있으므로 거절하지 않는다 (시설 위치 거절 규칙이 과하게 넓지 않은지)"""
        r = chatbot_core.answer('센터 위치 어디예요')
        self.assertTrue(r['found'])
        self.assertTrue(any('찾아오시는 길' in s['title'] for s in r['sources']))


class ChatbotLLMTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeAI()
        self.addCleanup(self.fake.close)

    def env(self, **kw):
        base = {**NO_KEYS, 'MODURO_ENV_FILE': str(Path(tempfile.gettempdir()) / 'no_such.env'),
                'MODURO_KEY_DIR': str(Path(tempfile.gettempdir()) / 'no_such_keys'), **kw}
        p = mock.patch.dict(os.environ, base)
        p.start()
        self.addCleanup(p.stop)

    def test_openrouter_path_sends_sources_and_key_only_in_header(self):
        self.env(OPENROUTER_API_KEY=FAKE_KEY, OPENROUTER_BASE_URL=self.fake.url, MODURO_LLM_MODEL='test/model')
        err = StringIO()
        with mock.patch('sys.stderr', err):
            r = chatbot_core.answer('수업도우미 신청 방법 알려줘')
        self.assertEqual((r['mode'], r['found']), ('ai', True))
        self.assertIn('신청서를 센터에 내면', r['answer'])
        self.assertTrue(r['sources'])
        req = self.fake.requests[0]
        self.assertTrue(req['path'].endswith('/chat/completions'))
        self.assertEqual(req['headers']['authorization'], f'Bearer {FAKE_KEY}')
        self.assertEqual(req['body']['model'], 'test/model')
        sysmsg, usermsg = req['body']['messages'][0]['content'], req['body']['messages'][1]['content']
        self.assertIn('자료에 없어요, 센터에 문의해 주세요.', sysmsg)          # 지어내지 말라는 규칙이 들어감
        self.assertIn('[자료]', usermsg)
        self.assertIn('수업도우미', usermsg)
        self.assertIn('[질문]', usermsg)
        # 키 값은 요청 본문·응답·로그 어디에도 없음
        self.assertNotIn(FAKE_KEY, json.dumps(req['body'], ensure_ascii=False))
        self.assertNotIn(FAKE_KEY, json.dumps(r, ensure_ascii=False))
        self.assertNotIn(FAKE_KEY, err.getvalue())

    def test_anthropic_path(self):
        self.env(ANTHROPIC_API_KEY=FAKE_KEY, ANTHROPIC_BASE_URL=self.fake.url)
        r = chatbot_core.answer('시험 볼 때 지원이 있나요')
        self.assertEqual(r['mode'], 'ai')
        req = self.fake.requests[0]
        self.assertTrue(req['path'].endswith('/v1/messages'))
        self.assertEqual(req['headers']['x-api-key'], FAKE_KEY)
        self.assertIn('자료에 없어요', req['body']['system'])
        self.assertIn('[자료]', req['body']['messages'][0]['content'])
        self.assertEqual(chatbot_core.llm_settings()['provider'], 'anthropic')

    def test_ai_not_called_when_nothing_relevant(self):
        """편의시설 위치 질문은 자료에 위치 근거가 없으면 AI에게 보내지 않고 고정 답변 (그 밖의 질문은 AI로 감)"""
        self.env(OPENROUTER_API_KEY=FAKE_KEY, OPENROUTER_BASE_URL=self.fake.url)
        for q in ('엘리베이터 어디 있어요', '점자블록 어디 있어요'):
            r = chatbot_core.answer(q)
            self.assertFalse(r['found'], q)
        self.assertEqual(self.fake.requests, [])

    def test_ai_says_not_found_is_respected(self):
        self.fake.reply = '자료에 없어요, 센터에 문의해 주세요.'
        self.env(OPENROUTER_API_KEY=FAKE_KEY, OPENROUTER_BASE_URL=self.fake.url)
        r = chatbot_core.answer('수업도우미 신청 방법')
        self.assertEqual((r['mode'], r['found'], r['sources']), ('none', False, []))

    def test_fallback_to_search_when_ai_fails(self):
        self.fake.status = 500
        self.env(OPENROUTER_API_KEY=FAKE_KEY, OPENROUTER_BASE_URL=self.fake.url)
        err = StringIO()
        with mock.patch('sys.stderr', err):
            r = chatbot_core.answer('수업도우미 신청 방법 알려줘')
        self.assertEqual((r['mode'], r['found']), ('search', True))
        self.assertTrue(r['sources'])
        self.assertIn('AI 연결', r.get('note', ''))
        self.assertNotIn(FAKE_KEY, err.getvalue())
        self.assertNotIn('boom', err.getvalue(), '응답 내용도 로그에 남기지 않음')

    def test_error_codes_give_actionable_notes(self):
        """행사 안내의 오류표(401/402/403/404/429/529)별로 이용자가 할 일을 알려 주고, 키·응답 내용은 로그에 없음"""
        expect = {401: '키', 402: '한도', 403: '권한', 404: '모델 이름', 429: '잠시 뒤', 529: '잠시 뒤'}
        for code, word in expect.items():
            with self.subTest(code=code):
                self.fake.status = code
                self.env(OPENROUTER_API_KEY=FAKE_KEY, OPENROUTER_BASE_URL=self.fake.url)
                err = StringIO()
                with mock.patch('sys.stderr', err):
                    r = chatbot_core.answer('수업도우미 신청 방법 알려줘')
                self.assertEqual(r['mode'], 'search')
                self.assertIn(word, r['note'])
                self.assertIn('자료 검색', r['note'])
                self.assertIn(str(code), err.getvalue())
                self.assertNotIn(FAKE_KEY, err.getvalue())

    def test_loose_question_reaches_ai_but_unrelated_does_not(self):
        """말투가 자료와 달라도(키워드 기준 미달) AI가 있으면 후보 자료를 넘겨 판단시킨다. 완전 무관한 질문은 안 보냄."""
        self.env(OPENROUTER_API_KEY=FAKE_KEY, OPENROUTER_BASE_URL=self.fake.url)
        r = chatbot_core.answer('도우미 하고 싶은데 어떻게 해야 돼?')
        self.assertEqual((r['mode'], r['found']), ('ai', True))
        self.assertTrue(r['sources'])
        n = len(self.fake.requests)
        chatbot_core.answer('오늘 점심 뭐 먹지')          # 잡담도 AI로 감 (센터 자료 전체가 [자료]로 함께 전달됨)
        self.assertEqual(len(self.fake.requests), n + 1)
        self.assertIn('[자료]', json.dumps(self.fake.requests[-1], ensure_ascii=False))

    def test_loose_candidate_not_shown_when_ai_fails(self):
        """느슨하게 찾은(자신 없는) 자료는 AI가 못 쓰면 '관련 자료'로 보여 주지 않고 센터로 안내"""
        self.fake.status = 500
        self.env(OPENROUTER_API_KEY=FAKE_KEY, OPENROUTER_BASE_URL=self.fake.url)
        r = chatbot_core.answer('도우미 하고 싶은데 어떻게 해야 돼?')
        self.assertEqual((r['mode'], r['found'], r['sources']), ('none', False, []))
        self.assertIn('자료에 없어요', r['answer'])

    def test_fallback_when_ai_unreachable(self):
        self.env(OPENROUTER_API_KEY=FAKE_KEY, OPENROUTER_BASE_URL='http://127.0.0.1:1')
        r = chatbot_core.answer('수업도우미 신청 방법 알려줘')
        self.assertEqual(r['mode'], 'search')

    def test_placeholder_key_is_not_a_key(self):
        self.env(OPENROUTER_API_KEY='api', ANTHROPIC_API_KEY='api')
        self.assertIsNone(chatbot_core.llm_settings())
        self.assertEqual(chatbot_core.answer('수업도우미 신청 방법')['mode'], 'search')


class KeystoreTest(unittest.TestCase):
    def test_env_first_and_placeholder_rejected(self):
        with mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': FAKE_KEY}):
            self.assertEqual(keystore.get_key('ANTHROPIC_API_KEY'), FAKE_KEY)
            self.assertEqual(keystore.source('ANTHROPIC_API_KEY'), 'env')
        with mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'api', 'MODURO_ENV_FILE': str(ROOT / 'nonexistent.env'),
                                          'MODURO_KEY_DIR': str(ROOT / 'nonexistent_dir')}):
            self.assertIsNone(keystore.get_key('ANTHROPIC_API_KEY'))
        with self.assertRaises(ValueError):
            keystore.get_key('lower_case_name')

    def test_non_windows_uses_env_only(self):
        with tempfile.TemporaryDirectory() as d:
            envfile = Path(d) / '.env'
            envfile.write_text(f'ANTHROPIC_API_KEY={FAKE_KEY}\n', encoding='utf-8')
            with mock.patch.object(keystore, 'IS_WINDOWS', False), \
                    mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': '', 'MODURO_ENV_FILE': str(envfile), 'MODURO_KEY_DIR': d}):
                self.assertIsNone(keystore.get_key('ANTHROPIC_API_KEY'), '윈도우가 아니면 .env·저장 파일은 읽지 않음')
                with self.assertRaises(NotImplementedError):
                    keystore.save_key('ANTHROPIC_API_KEY', FAKE_KEY)
                self.assertFalse(keystore.delete_key('ANTHROPIC_API_KEY'))
            with mock.patch.object(keystore, 'IS_WINDOWS', False), mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': FAKE_KEY}):
                self.assertEqual(keystore.get_key('ANTHROPIC_API_KEY'), FAKE_KEY)

    @unittest.skipUnless(os.name == 'nt', 'Windows 전용(DPAPI)')
    def test_windows_dotenv_and_encrypted_store(self):
        with tempfile.TemporaryDirectory() as d:
            envfile = Path(d) / '.env'
            envfile.write_text(f'# 주석\nOTHER=1\nANTHROPIC_API_KEY="{FAKE_KEY}"  \n', encoding='utf-8')
            with mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': '', 'MODURO_ENV_FILE': str(envfile), 'MODURO_KEY_DIR': d}):
                self.assertEqual(keystore.get_key('ANTHROPIC_API_KEY'), FAKE_KEY)
                self.assertEqual(keystore.source('ANTHROPIC_API_KEY'), 'dotenv')
                # 암호화 저장
                path = keystore.save_key('OPENROUTER_API_KEY', FAKE_KEY + 'X')
                raw = path.read_bytes()
                self.assertNotIn(FAKE_KEY.encode(), raw, '파일에 키 원문이 없음')
                self.assertEqual(keystore.get_key('OPENROUTER_API_KEY'), FAKE_KEY + 'X')
                self.assertEqual(keystore.source('OPENROUTER_API_KEY'), 'windows')
                self.assertTrue(keystore.delete_key('OPENROUTER_API_KEY'))
                self.assertIsNone(keystore.get_key('OPENROUTER_API_KEY'))
                with self.assertRaises(ValueError):
                    keystore.save_key('OPENROUTER_API_KEY', 'short')

    def test_setup_key_never_prints_the_key(self):
        env = dict(os.environ, ANTHROPIC_API_KEY=FAKE_KEY, MODURO_KEY_DIR=str(ROOT / 'nonexistent_dir'))
        out = subprocess.run([sys.executable, str(ROOT / 'setup_key.py'), 'ANTHROPIC_API_KEY', '--status'], cwd=ROOT, env=env,
                             capture_output=True, timeout=60)
        text = (out.stdout + out.stderr).decode('utf-8', 'replace')
        self.assertEqual(out.returncode, 0, text)
        self.assertNotIn(FAKE_KEY, text)
        self.assertNotIn(FAKE_KEY[:10], text)

    def test_no_secrets_in_source_files(self):
        pattern = re.compile(r'sk-(?:ant|or)-[A-Za-z0-9_-]{10,}|sk-[A-Za-z0-9]{32,}|Bearer\s+[A-Za-z0-9_-]{30,}')
        bad = []
        for p in list(ROOT.glob('*.py')) + list(ROOT.glob('static/*.js')) + list(ROOT.glob('static/*.html')) + list(ROOT.glob('*.md')) \
                + list(ROOT.glob('*.ps1')) + [ROOT / '.env.example']:
            if p.is_file() and pattern.search(p.read_text(encoding='utf-8', errors='ignore')):
                bad.append(p.name)
        self.assertEqual(bad, [])
        gi = (ROOT / '.gitignore').read_text(encoding='utf-8')
        self.assertIn('.env', gi)


class AiApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        server.init_db(Path(cls.tmp.name) / 'ai.db')
        cls.srv = server.make_server('127.0.0.1', 0)
        cls.base = f'http://127.0.0.1:{cls.srv.server_address[1]}'
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.env = mock.patch.dict(os.environ, {**NO_KEYS, 'MODURO_ENV_FILE': str(Path(cls.tmp.name) / 'none.env'),
                                                'MODURO_KEY_DIR': str(Path(cls.tmp.name) / 'nokeys')})
        cls.env.start()

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        cls.srv.shutdown()
        cls.srv.server_close()
        server.close_all_connections()
        cls.tmp.cleanup()

    def setUp(self):
        server.LIMITER.clear()

    def login(self):
        n = os.urandom(3).hex()
        c = Client(self.base)
        _, r, _ = c.call('POST', '/api/signup/start', {'guardian_phone': '010-1234-5678', 'guardian_consent': True, 'name': '실명', 'email': f'ai{n}@dgu.ac.kr'})
        c.call('POST', '/api/signup/complete', {'signup_token': r['signup_token'], 'username': f'ai_{n}',
                                                'password': 'abcd1234', 'password_confirm': 'abcd1234'})
        c.call('POST', '/api/login', {'username': f'ai_{n}', 'password': 'abcd1234'})
        return c

    def test_login_required(self):
        anon = Client(self.base)
        self.assertEqual(anon.call('POST', '/api/ai/ask', {'question': '안녕'})[0], 401)
        self.assertEqual(anon.call('GET', '/api/ai/status')[0], 401)

    def test_ask_returns_answer_and_sources(self):
        c = self.login()
        st, r, _ = c.call('POST', '/api/ai/ask', {'question': '수업도우미는 어떻게 신청하나요?'})
        self.assertEqual(st, 200, r)
        self.assertEqual((r['mode'], r['found']), ('search', True))
        self.assertTrue(r['sources'][0]['url'])
        st, s, _ = c.call('GET', '/api/ai/status')
        self.assertEqual((st, s['available'], s['ai']), (200, True, False))
        self.assertNotIn('key', json.dumps(s).lower().replace('keystore', ''))

    def test_ask_not_found(self):
        c = self.login()
        r = c.call('POST', '/api/ai/ask', {'question': '학생회관 엘리베이터는 어디에 있어요?'})[1]
        self.assertFalse(r['found'])
        self.assertIn('자료에 없어요, 센터에 문의해 주세요.', r['answer'])

    def test_ask_validation(self):
        c = self.login()
        for body in ({}, {'question': ''}, {'question': '   '}, {'question': 5}, {'question': 'ㅁ' * 301}):
            self.assertEqual(c.call('POST', '/api/ai/ask', body)[0], 400, body)
        self.assertEqual(c.call('POST', '/api/ai/ask', b'question=hi', content_type='application/x-www-form-urlencoded')[0], 415)

    def test_ask_rate_limited_per_user(self):
        a, b = self.login(), self.login()
        with mock.patch.object(server, 'AI_PER_WINDOW', 3):
            codes = [a.call('POST', '/api/ai/ask', {'question': '센터 전화번호'})[0] for _ in range(5)]
            self.assertEqual(codes, [200, 200, 200, 429, 429])
            self.assertEqual(b.call('POST', '/api/ai/ask', {'question': '센터 전화번호'})[0], 200, '다른 사용자는 영향 없음')

    def test_scenes3d_placeholder_never_errors(self):
        c = Client(self.base)
        real = server.SCENES3D_PATH
        self.assertTrue(real.is_file(), 'data/scenes3d.json 자리가 있음')
        listed = c.call('GET', '/api/scenes3d')[1]['scenes']       # 팀이 넣은 실제 장면(title 키)도 목록에 나옴
        self.assertEqual(len(listed), len(json.loads(real.read_text(encoding='utf-8'))['scenes']))
        with tempfile.TemporaryDirectory() as d:
            for name, content, expect in (
                    ('missing.json', None, []),
                    ('broken.json', '{ not json', []),
                    ('weird.json', '[1,2,3]', []),
                    ('ok.json', json.dumps({'scenes': [{'id': 'a', 'title': '본관', 'file': 'wonheung-1f-stair.html'}, {'id': 'x'}, 5]}), ['a'])):
                p = Path(d) / name
                if content is not None:
                    p.write_text(content, encoding='utf-8')
                with mock.patch.object(server, 'SCENES3D_PATH', p):
                    st, res, _ = c.call('GET', '/api/scenes3d')
                    self.assertEqual(st, 200, name)
                    self.assertEqual([s['id'] for s in res['scenes']], expect, name)
        self.assertTrue((ROOT / 'static' / '3d').is_dir())
        self.assertEqual(c.call('GET', '/static/3d/%EC%97%86%EB%8A%94%ED%8C%8C%EC%9D%BC.glb')[0], 404)

    def test_server_runs_without_chatbot_module(self):
        """chatbot_core를 못 불러와도 다른 기능은 그대로 돌고, AI 안내만 안내문으로 실패한다"""
        c = self.login()
        with mock.patch.object(server, 'chatbot', side_effect=ImportError('x')):
            self.assertEqual(c.call('GET', '/api/ai/status')[1], {'available': False, 'ai': False})
            self.assertEqual(c.call('POST', '/api/ai/ask', {'question': '안녕하세요'})[0], 503)
        self.assertEqual(c.call('GET', '/api/me')[0], 200)


if __name__ == '__main__':
    unittest.main()
