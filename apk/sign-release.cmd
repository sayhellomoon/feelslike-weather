@echo off
rem Triple-sign script: build unsigned release APK, then sign with v1(JAR)+v2+v3
rem Usage: run from Explorer or "powershell> & path\to\sign-release.cmd"
rem Output: app\build\outputs\apk\release\app-signed-v123.apk
rem Params (all optional, overridable by env vars from caller):
rem   TC        android toolchain root          (default C:\Users\johne\.cache\android-tc)
rem   JAVA_HOME JDK home                        (default %TC%\jdk-17.0.20.1+1)
rem   BT        build-tools dir                 (default %TC%\sdk\build-tools\34.0.0)
rem   KS        keystore path                   (default C:\Users\johne\.android\feelslike-release.keystore)
rem   KS_PASS   keystore/key password           (default built-in dev password)
rem   KS_ALIAS  key alias                       (default feelslike)
rem NOTE: keep this file ASCII-only (cmd misparses UTF-8 Chinese on GBK codepage)
setlocal
if not defined TC set TC=C:\Users\johne\.cache\android-tc
if not defined JAVA_HOME set JAVA_HOME=%TC%\jdk-17.0.20.1+1
if not defined BT set BT=%TC%\sdk\build-tools\34.0.0
if not defined KS set KS=C:\Users\johne\.android\feelslike-release.keystore
if not defined KS_PASS set KS_PASS=KYWzE3eZj7
if not defined KS_ALIAS set KS_ALIAS=feelslike
set REL=%~dp0app\build\outputs\apk\release
set PROJ=%~dp0
if "%PROJ:~-1%"=="\" set PROJ=%PROJ:~0,-1%
set U=%REL%\app-release-unsigned.apk
set A=%REL%\v1-aligned.apk
set O=%REL%\app-signed-v123.apk

rem ---- preflight: required tools and keystore must exist ----
if not exist "%KS%" (echo [PREFLIGHT] keystore not found: %KS% & goto :fail)
if not exist "%JAVA_HOME%\bin\jarsigner.exe" (echo [PREFLIGHT] jarsigner not found: %JAVA_HOME% & goto :fail)
if not exist "%TC%\gradle-8.7\bin\gradle.bat" (echo [PREFLIGHT] gradle not found under %TC% & goto :fail)
if not exist "%BT%\zipalign.exe" (echo [PREFLIGHT] zipalign not found: %BT% & goto :fail)
if not exist "%BT%\apksigner.bat" (echo [PREFLIGHT] apksigner not found: %BT% & goto :fail)

echo [1/5] Gradle build (unsigned release) ...
call "%TC%\gradle-8.7\bin\gradle.bat" -p "%PROJ%" clean assembleRelease -Pnosign --no-daemon
if errorlevel 1 goto :fail
if not exist "%U%" (echo unsigned apk missing & goto :fail)

echo [2/5] Strip AGP metadata (v1 warning source) ...
powershell -NoProfile -Command "Add-Type -AssemblyName System.IO.Compression.FileSystem; $z=[System.IO.Compression.ZipFile]::Open('%U%','Update'); 'META-INF/com/android/build/gradle/app-metadata.properties','META-INF/version-control-info.textproto' | ForEach-Object { $e=$z.GetEntry($_); if($e){$e.Delete()} }; $z.Dispose()"
if errorlevel 1 goto :fail

echo [3/5] jarsigner v1 ...
"%JAVA_HOME%\bin\jarsigner.exe" -keystore "%KS%" -storepass %KS_PASS% -keypass %KS_PASS% -sigalg SHA256withRSA -digestalg SHA-256 "%U%" %KS_ALIAS% >nul 2>&1
if errorlevel 1 goto :fail

echo [4/5] zipalign ...
"%BT%\zipalign.exe" -f -p 4 "%U%" "%A%" >nul 2>&1
if errorlevel 1 goto :fail

echo [5/5] apksigner v2/v3 (keeps v1) ...
if exist "%O%" del "%O%" >nul 2>&1
rem "call" is mandatory: invoking another .bat without it never returns here
call "%BT%\apksigner.bat" sign --ks "%KS%" --ks-key-alias %KS_ALIAS% --ks-pass "pass:%KS_PASS%" --key-pass "pass:%KS_PASS%" --in "%A%" --out "%O%" >nul 2>&1
if errorlevel 1 goto :fail

echo --- verify (v1 shows only with --min-sdk-version 18) ---
call "%BT%\apksigner.bat" verify --verbose --min-sdk-version 18 "%O%" | findstr /c:"Verifies" /c:"scheme" /c:"DOES"
"%BT%\zipalign.exe" -c 4 "%O%" >nul 2>&1
if errorlevel 1 goto :fail
echo OUTPUT: %O%
exit /b 0

:fail
echo FAILED
exit /b 1
