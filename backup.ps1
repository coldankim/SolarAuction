# 태양광 경매 공매 알림: 폴더 전체 백업 (구글 드라이브 Backup 폴더에 날짜별 사본)
# 이 폴더(내 드라이브\Solar_Notice)의 옆 폴더 Backup\Solar_Notice_backup\Solar_Notice_YYYYMMDD 로 통째로 복사하고,
# 최근 $Keep 개만 남긴다. 같은 날 다시 돌리면 그날 사본을 덮어쓴다.
#   직접 실행:  powershell -ExecutionPolicy Bypass -File backup.ps1
#   자동 실행:  pc_task_install.ps1 이 작업 스케줄러에 SolarAuction_Backup(매주 월요일)으로 등록
param([int]$Keep = 4)
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Join-Path (Split-Path -Parent $dir) "Backup\Solar_Notice_backup"
$dst = Join-Path $root ("Solar_Notice_" + (Get-Date -Format yyyyMMdd))
New-Item -ItemType Directory -Force $dst | Out-Null
$log = Join-Path $dir "logs\backup.log"
New-Item -ItemType Directory -Force (Split-Path -Parent $log) | Out-Null
robocopy $dir $dst /MIR /COPY:DAT /R:2 /W:5 /XD __pycache__ /XF pc_run.lock *.terabox.uploading.cfg /NFL /NDL /NP /LOG+:$log | Out-Null
$code = $LASTEXITCODE  # 0~7 정상, 8 이상 실패
Add-Content $log ("{0} -> {1} exit {2}" -f (Get-Date -Format "yyyy-MM-dd HH:mm"), $dst, $code)
if ($code -ge 8) { exit 1 }
# 오래된 사본 정리 (성공했을 때만)
Get-ChildItem $root -Directory -Filter "Solar_Notice_????????" | Sort-Object Name -Descending |
    Select-Object -Skip $Keep | ForEach-Object { Remove-Item $_.FullName -Recurse -Force }
