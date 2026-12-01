@echo off
chcp 65001 > nul
cd /d "%~dp0"

if "%~1"=="" (
  echo.
  echo  지울목록 txt 파일을 이 파일 위로 끌어다 놓으세요.
  echo.
  pause
  exit /b
)

echo 필요한 부품 설치 중... (처음 한 번만 오래 걸려요)
python -m pip install -q playwright
echo.
echo 이번에 몇 장 지울까요?  그냥 엔터 = 10장(시험),  0 = 전부
set "N=10"
set /p "N=장수: "
echo.
python delete_photos.py "%~1" --limit %N%
echo.
pause
