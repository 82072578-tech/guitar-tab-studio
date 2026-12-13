@echo off
chcp 65001 >nul
rem ===========================================================================
rem GuitarTab Studio 依赖安装（可选步骤；契约见 SPEC.md §3.2）
rem   1) 创建 guitar-tab\.venv（--system-site-packages：直接复用内置 numpy）
rem   2) 安装 requirements.txt 中锁定的依赖（可用 GT_PIP_INDEX 指定镜像）
rem   3) 打印版本清单；可选依赖安装失败只警告、不阻塞主流程
rem 返回码：0 = 解释器就绪（可选依赖可能缺失）；非 0 = 虚拟环境创建失败
rem ===========================================================================
setlocal
for %%I in ("%~dp0.") do set "GT_ROOT=%%~fI"
set "GT_VENV=%GT_ROOT%\.venv"
set "GT_PY=%GT_VENV%\Scripts\python.exe"
set "GT_BUNDLED=C:\Users\82072\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"

echo ============================================================
echo  GuitarTab Studio 依赖安装
echo ============================================================

if not exist "%GT_PY%" (
  echo [1/3] 创建项目虚拟环境：%GT_VENV%
  if exist "%GT_BUNDLED%" (
    "%GT_BUNDLED%" -m venv --system-site-packages "%GT_VENV%"
  ) else (
    python -m venv --system-site-packages "%GT_VENV%"
  )
  if errorlevel 1 (
    echo [错误] 虚拟环境创建失败，请确认 Python 3.12 可用。
    exit /b 1
  )
) else (
  echo [1/3] 虚拟环境已存在：%GT_VENV%
)

echo [2/3] 安装锁定依赖（首次需联网，可能需要几分钟）...
set "GT_PIP_ARGS=--disable-pip-version-check --no-input --progress-bar off --timeout 60 --retries 3"
if defined GT_PIP_INDEX set "GT_PIP_ARGS=%GT_PIP_ARGS% -i %GT_PIP_INDEX%"
"%GT_PY%" -m pip install %GT_PIP_ARGS% -r "%GT_ROOT%\requirements.txt"
if errorlevel 1 (
  echo [警告] 部分可选依赖安装失败（常见原因：网络受限或镜像缺少对应版本）。
  echo        主流程会自动回退到“仅 numpy”的内置实现，功能与验收阈值不变。
)

echo [3/3] 依赖版本清单：
"%GT_PY%" -c "import sys; print('python', sys.version.split()[0]); exec('for m in (\'numpy\',\'scipy\',\'soundfile\',\'librosa\'):\n try:\n  mod=__import__(m)\n  print(m, getattr(mod,\'__version__\',\'?\'))\n except Exception as e:\n  print(m, \'NOT INSTALLED:\', type(e).__name__)')"

where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo [提示] 未在 PATH 上找到 ffmpeg；后端会自动使用内置路径
  echo        C:\Users\82072\AppData\Local\Python\bin\ffmpeg.exe（见 docs\ENV.md）。
) else (
  echo ffmpeg: 已在 PATH 中
)

echo.
echo 完成。下一步：guitar-tab\start.cmd
exit /b 0
