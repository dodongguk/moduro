# 모두로를 인터넷에 공개 (계정·토큰 필요 없는 무료 임시 터널)
# 사용:  powershell -ExecutionPolicy Bypass -File .\run_public.ps1                  (기본: Cloudflare, 안 되면 자동으로 serveo)
#        powershell -ExecutionPolicy Bypass -File .\run_public.ps1 -Via cloudflare  (Cloudflare만)
#        powershell -ExecutionPolicy Bypass -File .\run_public.ps1 -Via serveo      (serveo만: 빠르지만 첫 접속에 경고 화면이 떠요)
#        powershell -ExecutionPolicy Bypass -File .\run_public.ps1 -Via lhr         (예비: localhost.run, 느림)
# 끝낼 때: Ctrl + C  (서버와 터널이 함께 꺼짐). 다시 켜면 주소가 바뀔 수 있음.
# 주의: 이 파일은 UTF-8(BOM)로 저장해야 한글이 깨지지 않음

param(
    [ValidateSet('auto', 'cloudflare', 'serveo', 'lhr')][string]$Via = 'auto',
    [ValidateSet('both', 'server', 'tunnel')][string]$Only = 'both',   # 창을 나눠 쓸 때: server / tunnel
    [int]$Port = 8080,
    [int]$Retries = 3          # 기본 프로토콜(QUIC)로 시도할 횟수. 다 실패하면 --protocol http2로 2번 더
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

# ---------------------------------------------------------------- 서버 (공개 모드)
$env:MODURO_HOST = '127.0.0.1'      # PC 안에서만 받음. 바깥 접속은 터널(HTTPS)로만
$env:MODURO_PORT = "$Port"
$env:MODURO_PUBLIC = '1'            # Secure 쿠키 등 공개용 설정
$env:MODURO_TRUST_PROXY = '1'       # 터널이 넘겨주는 실제 접속자 IP 사용 (시도 횟수 제한용)

if ($Only -eq 'server') {
    # 이 창에서 서버만 켬. server.py를 고쳤으면 Ctrl+C 후 다시 실행. (DB는 data\moduro.db 파일이라 그대로 유지)
    Write-Host ''
    Write-Host '============================================================' -ForegroundColor Cyan
    Write-Host '  모두로 서버를 켭니다  (끝내려면 Ctrl + C)' -ForegroundColor Green
    Write-Host "  내 PC 주소:  http://localhost:$Port" -ForegroundColor Yellow
    # 터널 창(-Only tunnel)이 저장해 둔 공개 주소가 있고 그 터널이 아직 켜져 있으면 같이 보여 줌
    $pubFile = Join-Path (Join-Path $env:TEMP 'moduro-tunnel') 'current_url.txt'
    $pubInfo = if (Test-Path $pubFile) { Get-Content $pubFile -ErrorAction SilentlyContinue } else { $null }
    if ($pubInfo -and $pubInfo.Count -ge 2 -and (Get-Process -Id ([int]$pubInfo[1]) -ErrorAction SilentlyContinue)) {
        Write-Host "  공개 주소:   $($pubInfo[0])" -ForegroundColor Yellow
    } else {
        Write-Host '  공개 주소:   (터널이 안 켜져 있어요. 다른 창에서 -Only tunnel 로 켜면 주소가 생겨요)' -ForegroundColor DarkYellow
    }
    Write-Host '============================================================' -ForegroundColor Cyan
    Write-Host ''
    python server.py
    return
}

if ($Only -eq 'tunnel') {
    # 서버는 다른 창에서 이미 켜져 있어야 함. 터널만 열어서 주소를 유지 (서버를 껐다 켜도 주소는 그대로)
    $server = [pscustomobject]@{ HasExited = $true; Id = 0 }
    try { Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$Port/api/config" -TimeoutSec 2 | Out-Null }
    catch { Write-Host "포트 $Port 에서 서버가 안 보여요. 다른 창에서 먼저 -Only server 로 켜 주세요." -ForegroundColor Red; exit 1 }
    $ready = $true
} else {
$server = Start-Process python -ArgumentList 'server.py' -NoNewWindow -PassThru
$ready = $false
for ($i = 0; $i -lt 20 -and -not $ready; $i++) {
    Start-Sleep -Milliseconds 300
    if ($server.HasExited) { break }
    try { Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$Port/api/config" -TimeoutSec 2 | Out-Null; $ready = $true } catch {}
}
if (-not $ready) {
    Write-Host "서버가 켜지지 않았어요. 포트 $Port 를 이미 쓰는 프로그램이 있는지 확인하세요." -ForegroundColor Red
    if (-not $server.HasExited) { Stop-Process -Id $server.Id -Force }
    exit 1
}
Write-Host "서버 실행 중: http://localhost:$Port" -ForegroundColor Green
}

function Show-Url([string]$url) {
    # 서버 창을 껐다 켤 때 같은 주소를 다시 보여 주려고 저장 (주소 + 터널 프로세스 번호)
    try {
        $dir = Join-Path $env:TEMP 'moduro-tunnel'
        New-Item -ItemType Directory -Force $dir | Out-Null
        Set-Content -Path (Join-Path $dir 'current_url.txt') -Value @($url, $tunnel.Id) -Encoding UTF8
    } catch { }
    Write-Host ''
    Write-Host '============================================================' -ForegroundColor Cyan
    Write-Host "  공개 주소:  $url" -ForegroundColor Yellow
    Write-Host '  이 주소를 다른 사람에게 보내면 돼요.' -ForegroundColor Cyan
    Write-Host '  이 창을 닫거나 Ctrl + C를 누르면 접속이 끊겨요.' -ForegroundColor Cyan
    Write-Host '============================================================' -ForegroundColor Cyan
    Write-Host ''
}

# 공개 주소가 실제로 응답하는지 확인 (방금 만든 주소는 PC의 DNS가 늦게 알 수 있어 Cloudflare DNS로 직접 조회)
function Test-PublicUrl([string]$url) {
    $code = & curl.exe -s -o NUL -w '%{http_code}' -m 10 --doh-url https://cloudflare-dns.com/dns-query "$url/api/config" 2>$null
    if ($code -ne '200') { $code = & curl.exe -s -o NUL -w '%{http_code}' -m 10 "$url/api/config" 2>$null }
    return $code -eq '200'
}

$logDir = Join-Path $env:TEMP 'moduro-tunnel'
New-Item -ItemType Directory -Force $logDir | Out-Null

$tunnel = $null
try {
    if ($Via -eq 'serveo') {
        # ---------------------------------------------------------------- 기본: serveo (ssh, 빠름)
        $url = $null
        for ($try = 1; $try -le $Retries -and -not $url; $try++) {
            Write-Host "터널(serveo) 여는 중 ($try/$Retries)..." -ForegroundColor Cyan
            $log = Join-Path $logDir ("serveo-{0}.log" -f (Get-Date -Format 'HHmmss'))
            $tunnel = Start-Process ssh -ArgumentList @('-o', 'StrictHostKeyChecking=accept-new', '-o', 'ServerAliveInterval=30',
                '-o', 'ExitOnForwardFailure=yes', '-R', "80:127.0.0.1:$Port", 'serveo.net') `
                -NoNewWindow -PassThru -RedirectStandardOutput $log -RedirectStandardError "$log.err"
            for ($t = 0; $t -lt 40 -and -not $url -and -not $tunnel.HasExited; $t++) {
                Start-Sleep -Milliseconds 500
                $text = Get-Content $log -Raw -ErrorAction SilentlyContinue
                if ($text) { $url = ([regex]::Match($text, 'https://[a-z0-9-]+\.(serveousercontent\.com|serveo\.net)')).Value }
                if ($url -like '*console.serveo.net*') { $url = $null }
            }
            $ok = $false
            if ($url) {
                for ($t = 0; $t -lt 6 -and -not $ok -and -not $tunnel.HasExited; $t++) { Start-Sleep -Seconds 2; $ok = Test-PublicUrl $url }
            }
            if (-not $ok) {
                Write-Host "  실패 — 다시 시도합니다. (로그: $log)" -ForegroundColor DarkYellow
                if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force }
                $tunnel = $null; $url = $null
            }
        }
        if (-not $url) {
            Write-Host 'serveo 주소를 만들지 못했어요. 다른 방식으로 열려면:' -ForegroundColor Red
            Write-Host '  powershell -ExecutionPolicy Bypass -File .\run_public.ps1 -Via cloudflare' -ForegroundColor Red
            Write-Host '  powershell -ExecutionPolicy Bypass -File .\run_public.ps1 -Via lhr' -ForegroundColor Red
            exit 1
        }
        Show-Url $url
        Wait-Process -Id $tunnel.Id     # Ctrl + C를 누를 때까지 유지
        return
    }

    if ($Via -eq 'lhr') {
        # ---------------------------------------------------------------- 예비: localhost.run
        Write-Host '터널(localhost.run)을 여는 중... "https://xxxx.lhr.life" 주소가 나오면 공유하세요.' -ForegroundColor Cyan
        ssh -o StrictHostKeyChecking=accept-new -o ServerAliveInterval=30 -o ExitOnForwardFailure=yes `
            -R "80:127.0.0.1:$Port" nokey@localhost.run
        return
    }

    # ---------------------------------------------------------------- 기본: Cloudflare quick tunnel
    $cf = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
    if (-not $cf) {
        foreach ($p in @("${env:ProgramFiles(x86)}\cloudflared\cloudflared.exe", "$env:ProgramFiles\cloudflared\cloudflared.exe")) {
            if (Test-Path $p) { $cf = $p; break }
        }
    }
    if (-not $cf) { throw 'cloudflared가 없어요. 설치:  winget install --id Cloudflare.cloudflared -e' }

    # QUIC(기본)로 $Retries번, 그래도 안 되면 http2로 2번
    $plans = @()
    $quic = if ($Via -eq 'auto') { [Math]::Min($Retries, 2) } else { $Retries }
    for ($i = 1; $i -le $quic; $i++) { $plans += , @('', "기본 프로토콜 $i/$quic") }
    for ($i = 1; $i -le 2; $i++) { $plans += , @('http2', "http2 $i/2") }

    $url = $null
    foreach ($plan in $plans) {
        $proto, $label = $plan
        Write-Host "Cloudflare 터널 여는 중 ($label)..." -ForegroundColor Cyan
        $log = Join-Path $logDir ("cloudflared-{0}.log" -f (Get-Date -Format 'HHmmss'))
        $cfArgs = @('tunnel', '--no-autoupdate', '--url', "http://localhost:$Port")
        if ($proto) { $cfArgs += @('--protocol', $proto) }
        $tunnel = Start-Process $cf -ArgumentList $cfArgs -NoNewWindow -PassThru -RedirectStandardError $log -RedirectStandardOutput "$log.out"

        # 1) 출력에서 주소 찾기 (최대 30초)
        $url = $null
        for ($t = 0; $t -lt 60 -and -not $url -and -not $tunnel.HasExited; $t++) {
            Start-Sleep -Milliseconds 500
            $text = Get-Content $log -Raw -ErrorAction SilentlyContinue
            if ($text) { $url = ([regex]::Match($text, 'https://[a-z0-9-]+\.trycloudflare\.com')).Value }
        }
        # 2) 주소가 실제로 열리는지 확인 (최대 약 60초)
        $ok = $false
        if ($url) {
            Write-Host "  주소 받음: $url  — 접속 확인 중..."
            for ($t = 0; $t -lt 12 -and -not $ok -and -not $tunnel.HasExited; $t++) {
                Start-Sleep -Seconds 5
                $ok = Test-PublicUrl $url
            }
        }
        if ($ok) { break }
        Write-Host "  실패 — 다시 시도합니다. (로그: $log)" -ForegroundColor DarkYellow
        if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force }
        $tunnel = $null
        $url = $null
    }

    if (-not $url -and $Via -eq 'auto') {
        # Cloudflare가 안 되면 serveo로 자동 전환 (첫 접속에 경고 화면이 한 번 떠요)
        Write-Host 'Cloudflare가 안 돼서 serveo로 바꿔 시도합니다.' -ForegroundColor DarkYellow
        for ($try = 1; $try -le 3 -and -not $url; $try++) {
            $log = Join-Path $logDir ("serveo-{0}.log" -f (Get-Date -Format 'HHmmss'))
            $tunnel = Start-Process ssh -ArgumentList @('-o', 'StrictHostKeyChecking=accept-new', '-o', 'ServerAliveInterval=30',
                '-o', 'ExitOnForwardFailure=yes', '-R', "80:127.0.0.1:$Port", 'serveo.net') `
                -NoNewWindow -PassThru -RedirectStandardOutput $log -RedirectStandardError "$log.err"
            for ($t = 0; $t -lt 40 -and -not $url -and -not $tunnel.HasExited; $t++) {
                Start-Sleep -Milliseconds 500
                $text = Get-Content $log -Raw -ErrorAction SilentlyContinue
                if ($text) { $url = ([regex]::Match($text, 'https://[a-z0-9-]+\.(serveousercontent\.com|serveo\.net)')).Value }
                if ($url -like '*console.serveo.net*') { $url = $null }
            }
            $ok = $false
            if ($url) { for ($t = 0; $t -lt 6 -and -not $ok -and -not $tunnel.HasExited; $t++) { Start-Sleep -Seconds 2; $ok = Test-PublicUrl $url } }
            if (-not $ok) {
                if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force }
                $tunnel = $null; $url = $null
            }
        }
    }
    if (-not $url) {
        Write-Host ''
        Write-Host '공개 주소를 만들지 못했어요. 예비 방식으로 열려면:' -ForegroundColor Red
        Write-Host '  powershell -ExecutionPolicy Bypass -File .\run_public.ps1 -Via lhr' -ForegroundColor Red
        exit 1
    }

    Show-Url $url
    Wait-Process -Id $tunnel.Id     # Ctrl + C를 누를 때까지 유지
}
finally {
    if ($tunnel -and -not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force }
    if ($server.Id -and -not $server.HasExited) { Stop-Process -Id $server.Id -Force }
    Write-Host '종료했어요.'
}
