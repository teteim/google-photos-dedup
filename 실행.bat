@echo off
chcp 65001 > nul
cd /d "%~dp0"

if "%~1"=="" (
  echo.
  echo  테이크아웃 압축을 푼 폴더를 이 파일 위로 끌어다 놓으세요.
  echo.
  pause
  exit /b
)

echo 필요한 부품 설치 중... (처음 한 번만 오래 걸려요)
python -m pip install -q pillow imagehash pillow-heif
echo.
python find_duplicates.py "%~1"
echo.
pause
