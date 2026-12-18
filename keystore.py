"""API 키를 안전하게 읽는 곳. 키는 소스 코드에 쓰지 않는다.

읽는 순서
1. 환경변수 (예: OPENROUTER_API_KEY, ANTHROPIC_API_KEY) — 서버, 리눅스, 맥에서는 이것만 쓴다.
2. Windows에서만: setup_key.py로 저장해 둔 파일. Windows 로그인 계정으로만 풀 수 있게(DPAPI) 암호화되어 있고,
   프로젝트 폴더 밖(%LOCALAPPDATA%\\moduro)에 있어서 실수로 저장소에 올라갈 일이 없다.
3. Windows에서만: 프로젝트 폴더의 .env 파일 (ANTHROPIC_API_KEY=키). .gitignore에 들어 있다.
   'api'처럼 짧은 자리표시 값은 키로 쳐 주지 않는다.

이 모듈은 키 값을 화면·로그에 출력하지 않는다. 오류 메시지에도 값은 넣지 않는다.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

_NAME_RE = re.compile(r'^[A-Z][A-Z0-9_]{2,63}$')
IS_WINDOWS = os.name == 'nt'


def _check_name(name: str) -> str:
    if not _NAME_RE.match(name or ''):
        raise ValueError('키 이름은 OPENROUTER_API_KEY처럼 대문자·숫자·밑줄로 써 주세요.')
    return name


def key_dir() -> Path:
    base = os.environ.get('MODURO_KEY_DIR')
    if base:
        return Path(base)
    return Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local') / 'moduro'


def key_path(name: str) -> Path:
    return key_dir() / f'{_check_name(name).lower()}.bin'


# ---------------------------------------------------------------- Windows DPAPI (ctypes, 표준 라이브러리)
def _blob(data: bytes):
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    return DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf, DATA_BLOB


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    inp, keep, Blob = _blob(data)
    out = Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    args = (ctypes.byref(inp), 'moduro', None, None, None, 0, ctypes.byref(out)) if protect \
        else (ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out))
    if not fn(*args):
        raise OSError('Windows 암호화 기능을 쓸 수 없어요.')
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)
        del keep


# ---------------------------------------------------------------- 공개 함수
MIN_KEY_LEN = 16     # 'api' 같은 자리표시 글자나 너무 짧은 값은 키로 쳐 주지 않는다


def _usable(v: str | None) -> str | None:
    v = (v or '').strip().strip('"').strip("'")
    return v if len(v) >= MIN_KEY_LEN and not any(ch.isspace() for ch in v) else None


def _env(name: str) -> str | None:
    return _usable(os.environ.get(name))


def dotenv_path() -> Path:
    return Path(os.environ.get('MODURO_ENV_FILE') or Path(__file__).resolve().parent / '.env')


def _dotenv(name: str) -> str | None:
    """Windows에서 내 PC로 돌릴 때만: 프로젝트 폴더의 .env 파일(NAME=값). .env는 .gitignore에 들어 있어 저장소에 올라가지 않는다."""
    if not IS_WINDOWS:
        return None
    try:
        for line in dotenv_path().read_text(encoding='utf-8-sig').splitlines():
            line = line.strip()
            if line.startswith('#') or '=' not in line:
                continue
            k, _, v = line.partition('=')
            if k.strip() == name:
                return _usable(v.split(' #')[0])
    except OSError:
        return None
    return None


def _stored(name: str) -> str | None:
    if not IS_WINDOWS:
        return None
    try:
        return _usable(_dpapi(key_path(name).read_bytes(), protect=False).decode('utf-8'))
    except (OSError, ValueError):
        return None


def get_key(name: str) -> str | None:
    """키 값을 돌려준다. 없으면 None. (값은 호출한 쪽에서만 쓰고 출력하지 말 것)
    순서: 환경변수 → (Windows만) setup_key.py로 저장한 암호화 파일 → (Windows만) .env"""
    _check_name(name)
    return _env(name) or _stored(name) or _dotenv(name)


def get_setting(name: str, default: str) -> str:
    """비밀이 아닌 설정값(예: 모델 이름). 환경변수 → (Windows만) .env 순서로 읽고, 없으면 기본값."""
    v = (os.environ.get(name) or '').strip()
    if v:
        return v
    if IS_WINDOWS:
        try:
            for line in dotenv_path().read_text(encoding='utf-8-sig').splitlines():
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    k, _, val = line.partition('=')
                    if k.strip() == name and val.split(' #')[0].strip().strip('"\''):
                        return val.split(' #')[0].strip().strip('"\'')
        except OSError:
            pass
    return default


def has_key(name: str) -> bool:
    return get_key(name) is not None


def source(name: str) -> str | None:
    """키를 어디서 읽었는지만 알려 준다: 'env' / 'windows' / 'dotenv' / None"""
    _check_name(name)
    if _env(name):
        return 'env'
    if _stored(name):
        return 'windows'
    if _dotenv(name):
        return 'dotenv'
    return None


def save_key(name: str, value: str) -> Path:
    """Windows에서만 저장한다. 다른 환경은 환경변수를 쓰도록 안내하는 오류를 낸다."""
    _check_name(name)
    if not IS_WINDOWS:
        raise NotImplementedError('Windows가 아닌 환경에서는 키를 파일에 저장하지 않아요. 환경변수로 설정해 주세요.')
    value = (value or '').strip()
    if len(value) < 8 or any(ch.isspace() for ch in value):
        raise ValueError('키가 너무 짧거나 공백이 들어 있어요. 다시 확인해 주세요.')
    p = key_path(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(_dpapi(value.encode('utf-8'), protect=True))
    return p


def delete_key(name: str) -> bool:
    if not IS_WINDOWS:
        return False
    p = key_path(name)
    if p.is_file():
        p.unlink()
        return True
    return False
