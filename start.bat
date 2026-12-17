@echo off
setlocal DisableDelayedExpansion

if not defined TEXT2AUDIO_PYTHON set "TEXT2AUDIO_PYTHON=%USERPROFILE%\nlp_env\Scripts\python.exe"
if not defined TEXT2AUDIO_DATA_DIR set "TEXT2AUDIO_DATA_DIR=D:\text2audio-data"

if not exist "%TEXT2AUDIO_PYTHON%" (
    echo Python executable not found: "%TEXT2AUDIO_PYTHON%"
    pause
    exit /b 1
)

set "runtime=%TEXT2AUDIO_DATA_DIR%\indextts-runtime"
set "dependencies=%TEXT2AUDIO_DATA_DIR%\indextts-deps\Lib\site-packages"
set "source=%TEXT2AUDIO_DATA_DIR%\index-tts"
if exist "%source%\" set "PYTHONPATH=%source%;%PYTHONPATH%"
if exist "%runtime%\" set "PYTHONPATH=%runtime%;%PYTHONPATH%"
if exist "%dependencies%\" set "PYTHONPATH=%dependencies%;%PYTHONPATH%"
if exist "%runtime%\torch\lib\" set "PATH=%runtime%\torch\lib;%PATH%"
if not defined HF_HOME set "HF_HOME=%TEXT2AUDIO_DATA_DIR%\hf-cache"
if not defined NLTK_DATA set "NLTK_DATA=%TEXT2AUDIO_DATA_DIR%\nltk-data"

pushd "%~dp0" || exit /b 1
echo Open the server address shown below. Add /docs for Swagger.
echo Press Ctrl+C to stop the service.
echo.
"%TEXT2AUDIO_PYTHON%" -m app.main
set "result=%errorlevel%"
popd
if not "%result%"=="0" pause
exit /b %result%
