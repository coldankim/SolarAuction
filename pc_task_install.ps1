# 태양광 경매 공매 알림: Windows 작업 스케줄러 등록 (PC에서 2시간마다 수집·알림)
# 매일 08:17부터 22:17까지 2시간마다 pc_run.py 실행. PC가 꺼져 있던 시간은 켜진 뒤 한 번 실행.
#   등록:  powershell -ExecutionPolicy Bypass -File pc_task_install.ps1
#   해제:  Unregister-ScheduledTask -TaskName SolarAuction -Confirm:$false
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = Join-Path $env:LOCALAPPDATA "Python\bin\pythonw.exe"
if (-not (Test-Path $py)) { $py = (Get-Command pythonw.exe -ErrorAction Stop).Source }

$action = New-ScheduledTaskAction -Execute $py -Argument "pc_run.py" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -Daily -At "08:17"
$rep = New-ScheduledTaskTrigger -Once -At "08:17" -RepetitionInterval (New-TimeSpan -Hours 2) -RepetitionDuration (New-TimeSpan -Hours 14 -Minutes 1)
$trigger.Repetition = $rep.Repetition
$trigger.Repetition.StopAtDurationEnd = $false  # 22:17 실행이 반복 종료 시각에 끊기지 않게
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "SolarAuction" -Description "태양광 경매 공매 알림 (pc_run.py)" `
    -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null

# 5분마다 GitHub 새 코드 확인 (auto_update.py: 바뀌었을 때만 받고, 서버 파일이 바뀌었으면 배포. 수집 중에는 건너뜀)
$uAction = New-ScheduledTaskAction -Execute $py -Argument "auto_update.py" -WorkingDirectory $dir
$uTrigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 5)
$uSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 20) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "SolarAuction_Update" -Description "태양광 경매 공매 알림 새 코드 받기·배포 (auto_update.py)" `
    -Action $uAction -Trigger $uTrigger -Settings $uSettings -Force | Out-Null

# 매주 월요일 12:40 폴더 전체 백업 (backup.ps1 → 내 드라이브\Backup\Solar_Notice_backup)
$bAction = New-ScheduledTaskAction -Execute "powershell.exe" -WorkingDirectory $dir `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$(Join-Path $dir 'backup.ps1')`""
$bTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At "12:40"
$bSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 3) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "SolarAuction_Backup" -Description "태양광 경매 공매 알림 폴더 백업 (backup.ps1)" `
    -Action $bAction -Trigger $bTrigger -Settings $bSettings -Force | Out-Null
Get-ScheduledTask -TaskName "SolarAuction*" | Get-ScheduledTaskInfo | Select-Object TaskName, NextRunTime
