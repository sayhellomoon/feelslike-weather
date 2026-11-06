@echo off
rem ============================================================
rem  QiWen - one-click release build wrapper
rem  Project root script: build-release.cmd
rem ------------------------------------------------------------
rem  Pipeline:
rem    1. preflight checks (toolchain / keystore / python)
rem    2. sync web assets into APK assets        (python build.py)
rem    3. Gradle assembleRelease + v1/v2/v3 sign (apk\sign-release.cmd)
rem    4. read versionCode / versionName         (apk\app\build.gradle)
rem    5. deploy signed APK to dist dir + SHA256 + verify + report
rem ------------------------------------------------------------
rem  Usage:
rem    build-release.cmd [options]
rem  Options:
rem    /KS:<path>     keystore file path
rem    /PASS:<pwd>    keystore & key password
rem    /ALIAS:<name>  key alias in keystore
rem    /TC:<dir>      android toolchain root (contains jdk / gradle / sdk)
rem    /OUTDIR:<dir>  deploy directory (default: <project>\dist)
rem    /NOSYNC        skip "python build.py" web asset sync
rem    /NOCLEAN       keep older deployed QiWen-v*.apk files
rem    /HELP or /?    show this help
rem  Every option also accepts an environment variable:
rem    KS, KS_PASS, KS_ALIAS, TC, JAVA_HOME, DIST_DIR
rem  Report is appended to: build-release.log
rem  NOTE: keep this file ASCII-only - cmd misparses UTF-8 bytes
rem        on GBK code pages (the Chinese product name is emitted
rem        by the embedded PowerShell block via [char] codes).
rem ============================================================
setlocal EnableExtensions EnableDelayedExpansion

rem ---- locate project root (this file lives in project root) ----
rem IMPORTANT: capture full script path BEFORE the arg-parsing SHIFT loop,
rem because SHIFT also moves %0 and would corrupt %~f0 later
set "SELF=%~f0"
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "STAGE=startup"
set "LOG=%ROOT%\build-release.log"
set "DOSYNC=1"
set "KEEPOLD=0"

rem ---- default parameters (env vars from caller take precedence) ----
if not defined TC        set "TC=C:\Users\johne\.cache\android-tc"
if not defined JAVA_HOME set "JAVA_HOME=%TC%\jdk-17.0.20.1+1"
if not defined BT        set "BT=%TC%\sdk\build-tools\34.0.0"
if not defined KS        set "KS=C:\Users\johne\.android\feelslike-release.keystore"
if not defined KS_PASS   set "KS_PASS=KYWzE3eZj7"
if not defined KS_ALIAS  set "KS_ALIAS=feelslike"
if not defined DIST_DIR  set "DIST_DIR=%ROOT%\dist"

rem ===================== parse command line =====================
:parse
if "%~1"=="" goto :parsed
set "ARG=%~1"
rem normalize leading slash to dash so both /X and -X work
if "%ARG:~0,1%"=="/" set "ARG=-%ARG:~1%"
if /i "%ARG%"=="-HELP"  goto :help
if /i "%ARG%"=="-H"     goto :help
if /i "%ARG%"=="-NOSYNC"   (set "DOSYNC=0"  & shift & goto :parse)
if /i "%ARG%"=="-NOCLEAN"  (set "KEEPOLD=1" & shift & goto :parse)
if /i "%ARG:~0,4%"=="-KS:"      set "KS=%ARG:~4%"
if /i "%ARG:~0,6%"=="-PASS:"    set "KS_PASS=%ARG:~6%"
if /i "%ARG:~0,7%"=="-ALIAS:"   set "KS_ALIAS=%ARG:~7%"
if /i "%ARG:~0,4%"=="-TC:"      set "TC=%ARG:~4%"
if /i "%ARG:~0,8%"=="-OUTDIR:"  set "DIST_DIR=%ARG:~8%"
shift
goto :parse
:parsed

set "SIGNER=%ROOT%\apk\sign-release.cmd"
set "SRC_APK=%ROOT%\apk\app\build\outputs\apk\release\app-signed-v123.apk"

echo ============================================================
echo   QiWen release build
echo   %DATE% %TIME%
echo ============================================================
echo   toolchain : %TC%
echo   keystore  : %KS%
echo   alias     : %KS_ALIAS%
echo   out dir   : %DIST_DIR%
echo   sync web  : %DOSYNC%   (1=yes)
echo   keep old  : %KEEPOLD%  (1=yes)
echo ============================================================

rem ===================== [1/5] preflight =====================
set "STAGE=preflight"
echo [1/5] Preflight checks ...
if not exist "%SIGNER%"                   echo   [X] signer missing: %SIGNER% & goto :fail
if not exist "%KS%"                       echo   [X] keystore missing: %KS% & goto :fail
if not exist "%JAVA_HOME%\bin\java.exe"   echo   [X] JDK missing: %JAVA_HOME% & goto :fail
if not exist "%TC%\gradle-8.7\bin\gradle.bat" echo   [X] Gradle missing under %TC% & goto :fail
if not exist "%BT%\apksigner.bat"         echo   [X] build-tools missing: %BT% & goto :fail
if /i "%DOSYNC%"=="1" (
    where python >nul 2>&1
    if errorlevel 1 echo   [X] python not found in PATH (use /NOSYNC to skip web sync^) & goto :fail
)
if not exist "%ROOT%\apk\app\build.gradle" echo   [X] build.gradle missing & goto :fail
echo       ok

rem ===================== [2/5] sync web assets =====================
if /i "%DOSYNC%"=="1" (
    set "STAGE=web-sync"
    echo [2/5] Syncing web assets (python build.py^) ...
    pushd "%ROOT%"
    python build.py
    set "SYNC_RC=!ERRORLEVEL!"
    popd
    if not "!SYNC_RC!"=="0" echo   [X] build.py failed & goto :fail
) else (
    echo [2/5] Syncing web assets ... skipped (/NOSYNC^)
)

rem ===================== [3/5] gradle build + triple sign =====================
set "STAGE=build-and-sign"
echo [3/5] Gradle build + v1/v2/v3 signing (see output above^) ...
rem env vars TC/JAVA_HOME/BT/KS/KS_PASS/KS_ALIAS are inherited by the child script
call "%SIGNER%"
if errorlevel 1 echo   [X] sign-release.cmd failed & goto :fail
if not exist "%SRC_APK%" echo   [X] signed APK not found: %SRC_APK% & goto :fail
echo       ok

rem ===================== [4/5] read version =====================
set "STAGE=read-version"
echo [4/5] Reading version from build.gradle ...
set "VER="
set "CODE="
for /f "tokens=2 delims='" %%v in ('findstr /c:"versionName" "%ROOT%\apk\app\build.gradle"') do if not defined VER set "VER=%%v"
for /f "tokens=2" %%c in ('findstr /c:"versionCode" "%ROOT%\apk\app\build.gradle"') do if not defined CODE set "CODE=%%c"
if not defined VER  echo   [X] versionName not found & goto :fail
if not defined CODE echo   [X] versionCode not found & goto :fail
echo       v%VER% (versionCode %CODE%^)

rem ===================== [5/5] deploy + verify + report =====================
set "STAGE=deploy-report"
echo [5/5] Deploying to dist, hashing, verifying ...
rem hand parameters to the embedded PowerShell block via env vars
set "BUILD_ROOT=%ROOT%"
set "BUILD_SRC=%SRC_APK%"
set "BUILD_DIST=%DIST_DIR%"
set "BUILD_BT=%BT%"
set "BUILD_VER=%VER%"
set "BUILD_CODE=%CODE%"
set "BUILD_KEEP=%KEEPOLD%"
set "BUILD_LOG=%LOG%"
set "BUILD_SELF=%SELF%"
rem ---- extract the embedded PowerShell body to a temp .ps1 and run it with -File ----
rem (-File avoids -Command parsing/quoting quirks and child-scope native output loss)
set "BUILD_PS=%TEMP%\qiwen-deploy-%RANDOM%.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $l=[IO.File]::ReadAllLines($env:BUILD_SELF); $a=[Array]::IndexOf($l,'rem PS_BEGIN')+1; $b=[Array]::IndexOf($l,'rem PS_END'); if($a -lt 1 -or $b -lt 0){ throw 'PS markers not found' }; [IO.File]::WriteAllText($env:BUILD_PS, ($l[$a..($b-1)] -join [char]10), (New-Object System.Text.UTF8Encoding($false)))"
if errorlevel 1 (del "%BUILD_PS%" >nul 2>&1 & echo   [X] failed to extract deploy script & goto :fail)
powershell -NoProfile -ExecutionPolicy Bypass -File "%BUILD_PS%"
set "PS_RC=%ERRORLEVEL%"
del "%BUILD_PS%" >nul 2>&1
if not "%PS_RC%"=="0" echo   [X] deploy/report step failed ^(see message above^) & goto :fail

echo.
echo ============================================================
echo   BUILD SUCCESS
echo   report: %LOG%
echo ============================================================
exit /b 0

rem ===================== help / failure =====================
:help
echo Usage: build-release.cmd [/KS:path] [/PASS:pwd] [/ALIAS:name]
echo                          [/TC:dir] [/OUTDIR:dir] [/NOSYNC] [/NOCLEAN] [/HELP]
exit /b 0

:fail
echo.
echo ============================================================
echo   BUILD FAILED at stage: %STAGE%
echo   See output above. Report log: %LOG%
echo ============================================================
exit /b 1

rem ===================== embedded PowerShell body =====================
rem (never executed by cmd; extracted at runtime, ASCII-only by design)
rem PS_BEGIN
$ErrorActionPreference = 'Stop'
$src  = $env:BUILD_SRC
$dist = $env:BUILD_DIST
$bt   = $env:BUILD_BT
$ver  = $env:BUILD_VER
$code = $env:BUILD_CODE
$keep = $env:BUILD_KEEP
$log  = $env:BUILD_LOG

if (-not (Test-Path -LiteralPath $src)) { throw "signed APK missing: $src" }
$srcInfo = Get-Item -LiteralPath $src
# freshness guard: artifact must have been produced in the last 15 minutes
if ($srcInfo.LastWriteTime -lt (Get-Date).AddMinutes(-15)) {
    throw "signed APK is stale (older than 15 min), build step did not produce a new file"
}

if (-not (Test-Path -LiteralPath $dist)) { New-Item -ItemType Directory -Path $dist | Out-Null }

# Chinese product name char U+6E29 (wen) via char code - keeps the .cmd ASCII-only
$wan = [char]0x6E29
$apkName = 'Qi' + $wan + '-v' + $ver + '.apk'
$dst = Join-Path $dist $apkName

# rotate older releases unless /NOCLEAN
if ($keep -ne '1') {
    Get-ChildItem -LiteralPath $dist -Filter ('Qi' + $wan + '-v*.apk') -File -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -ne $dst } |
        ForEach-Object { Remove-Item -LiteralPath $_.FullName -Force }
}

Copy-Item -LiteralPath $src -Destination $dst -Force
$dstInfo = Get-Item -LiteralPath $dst

# integrity: hash + signature schemes + zip alignment
$sha = (Get-FileHash -LiteralPath $dst -Algorithm SHA256).Hash
$sizeKB = [math]::Round($dstInfo.Length / 1024, 1)

$apksigner = Join-Path $bt 'apksigner.bat'
$zipalign  = Join-Path $bt 'zipalign.exe'
# capture apksigner output through a temp file (robust against native-stream quirks)
$tmpOut = [IO.Path]::GetTempFileName()
$cmdLine = '"{0}" verify --verbose --min-sdk-version 18 "{1}" > "{2}" 2>&1' -f $apksigner, $dst, $tmpOut
& cmd /c $cmdLine | Out-Null
$verify = [IO.File]::ReadAllText($tmpOut)
Remove-Item -LiteralPath $tmpOut -Force -ErrorAction SilentlyContinue
function Get-Scheme([string]$text, [string]$pat) {
    if ($text -match $pat) { return ($Matches[1].Trim()) } else { return 'MISSING' }
}
$v1 = Get-Scheme $verify 'v1 scheme \(JAR signing\): (true|false)'
$v2 = Get-Scheme $verify 'v2 scheme.*?: (true|false)'
$v3 = Get-Scheme $verify 'v3 scheme.*?: (true|false)'
if ($v1 -ne 'true' -or $v2 -ne 'true' -or $v3 -ne 'true') {
    throw ('signature verification failed: v1={0} v2={1} v3={2}' -f $v1, $v2, $v3)
}
& $zipalign -c 4 $dst
if ($LASTEXITCODE -ne 0) { throw 'zipalign verification failed' }

# append a UTF-8 report entry (history kept across builds)
$now = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
$report = @(
    '================================================================',
    'QiWen release build report',
    ('Time       : {0}' -f $now),
    ('Version    : v{0} (versionCode {1})' -f $ver, $code),
    ('APK        : {0}' -f $dst),
    ('Size (KB)  : {0}' -f $sizeKB),
    ('SHA-256    : {0}' -f $sha),
    ('Signature  : v1(JAR)={0}  v2={1}  v3={2}' -f $v1, $v2, $v3),
    'Zip aligned: yes (zipalign -c 4)',
    ('Keystore   : {0}' -f $env:KS),
    ('Alias      : {0}' -f $env:KS_ALIAS),
    '================================================================'
)
Add-Content -LiteralPath $log -Value $report -Encoding UTF8

# console summary
Write-Output ('      deployed : {0}' -f $dst)
Write-Output ('      size     : {0} KB' -f $sizeKB)
Write-Output ('      SHA-256  : {0}' -f $sha)
Write-Output ('      sign     : v1={0} v2={1} v3={2} (aligned)' -f $v1, $v2, $v3)
Write-Output ('      report   : {0}' -f $log)
rem PS_END
