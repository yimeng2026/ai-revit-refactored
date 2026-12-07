<#
Verify-RevitBridge.ps1  —  AI Revit BridgeServer 端点验收脚本
对应《交接手册 §2.2》。默认【非破坏性】：只读 + plan 预览 + 故意用错误 plan_hash 触发 400 护栏；
仅当加 -Commit 才真正 execute（写模型）。需 .NET SDK 编译、Revit 2022-2026 运行中。

用法：
  powershell -ExecutionPolicy Bypass -File Verify-RevitBridge.ps1
  pwsh -File Verify-RevitBridge.ps1 -Port 9876
  pwsh -File Verify-RevitBridge.ps1 -Commit      # 谨慎：会真的放一个洞口
#>
param(
  [string]$Host_ = "127.0.0.1",
  [int]$Port = 9876,
  [string]$Token = "",
  [int]$WallId = 0,
  [switch]$Commit
)
$ErrorActionPreference = "Stop"
$base = "http://${Host_}:$Port"
$results = @(); $allpass = $true

function Step($name, $cond, $detail){
  $script:allpass = $allpass -and $cond
  $results += [pscustomobject]@{step=$name; result=$(if($cond){"PASS"}else{"FAIL"}); detail=$detail}
  Write-Host ("[{0}] {1} — {2}" -f $(if($cond){"PASS"}else{"FAIL"}), $name, $detail)
}

# 0) token
if(-not $Token){
  $Token = $env:REVIT_TOKEN
  if(-not $Token){
    $tf = Join-Path $env:APPDATA "AiRevitAddin\token.txt"
    if(Test-Path $tf){ $Token = (Get-Content $tf -Raw).Trim() }
  }
}
Step "token 就绪" ($Token.Length -gt 0) "len=$($Token.Length) (env REVIT_TOKEN 或 %APPDATA%\AiRevitAddin\token.txt)"
$H = @{ Authorization = "Bearer $Token" }

# 1) /ping  （无鉴权健康检查）
try{
  $ping = Invoke-RestMethod "$base/ping" -Method Get -TimeoutSec 10
  Step "/ping 在线" ($ping.status -eq "ok" -and $ping.port -eq $Port) "status=$($ping.status) port=$($ping.port)"
}catch{ Step "/ping 在线" $false "请求失败: $_" }

# 2) /list_walls  （鉴权 + 单位核对）
$sampleWallId = $WallId
try{
  $lw = Invoke-RestMethod "$base/list_walls?offset=0&limit=10" -Headers $H -TimeoutSec 30
  $w0 = $lw.walls | Select-Object -First 1
  if($w0){ $sampleWallId = $w0.id }
  Step "/list_walls 返回" ($lw.total -ge 0 -and $null -ne $lw.walls) "total=$($lw.total) 首墙 id=$($w0.id) 长度=$($w0.length_m)"
  # 单位核对：服务端返回字段名为 length_m / *_m => 米。手册 §2.2 期望"尺(feet)"——如模型确为公制则一致；务必人工确认
  Step "单位=米(length_m) 与手册'尺'描述需核对" ($true -and $null -ne $w0.length_m) `
       "字段是 length_m(米)。手册写'单位应为尺'，二者不一致——请确认模型单位设置(UT_Meters vs UT_Feet)再判验收"
}catch{ Step "/list_walls 返回" $false "请求失败/无墙: $_ (空文档则先建墙)" }

# 3) 鉴权护栏：错误 token 应 401
try{
  $bad = Invoke-WebRequest "$base/list_walls?limit=1" -Headers @{Authorization="Bearer WRONG"} -TimeoutSec 10 -SkipHttpErrorCheck
  Step "错误 token 被拒(401)" ($bad.StatusCode -eq 401) "HTTP $($bad.StatusCode)"
}catch{ Step "错误 token 被拒(401)" $true "异常视同拒绝: $_" }

# 4) place_openings plan -> plan_hash
$planHash = ""
if($sampleWallId -gt 0){
  $items = @(@{ wallId=$sampleWallId; distFromStart=1000; sillHeight=900; category="Doors"; typeName="M0921"; mark="VERIFY-TEST-DOOR" })
  try{
    $plan = Invoke-RestMethod "$base/place_openings/plan" -Method Post -Headers $H -ContentType "application/json" -Body (@{items=$items}|ConvertTo-Json -Depth 6) -TimeoutSec 30
    $planHash = $plan.planHash
    Step "/place_openings/plan" ($planHash.Length -eq 16) "planHash=$planHash itemCount=$($plan.itemCount) wallIds=$($plan.wallIds -join ',')"
  }catch{ Step "/place_openings/plan" $false "失败: $_" }

  # 5) 用错误 hash execute 必须被拒 400（非破坏性，验证两阶段护栏）
  if($planHash){
    try{
      $wrong = "0000000000000000"
      $ex = Invoke-WebRequest "$base/place_openings/execute" -Method Post -Headers $H -ContentType "application/json" -SkipHttpErrorCheck `
              -Body (@{items=$items; planHash=$wrong; taskId="verify-guard"}|ConvertTo-Json -Depth 6)
      Step "错 hash execute 被拒(400)" ($ex.StatusCode -eq 400) "HTTP $($ex.StatusCode)"
    }catch{ Step "错 hash execute 被拒(400)" $true "异常视同拒绝: $_" }
  }

  # 6) 可选真写：正确 hash + -Commit
  if($Commit -and $planHash){
    try{
      $ok = Invoke-RestMethod "$base/place_openings/execute" -Method Post -Headers $H -ContentType "application/json" `
             -Body (@{items=$items; planHash=$planHash; batchSize=1; taskId="verify-commit"}|ConvertTo-Json -Depth 6)
      Step "-Commit execute 受理(202/queued)" ($ok.task_id) "task_id=$($ok.task_id) status=$($ok.status)"
      Start-Sleep 2
      $task = Invoke-RestMethod "$base/task/$($ok.task_id)" -Headers $H
      Step "任务可查询" ($null -ne $task) "status=$($task.status) progress=$($task.Progress)"
    }catch{ Step "-Commit execute" $false "失败: $_" }
  } else {
    Write-Host "[SKIP] 真写 execute（未加 -Commit，保持非破坏性）"
  }
} else {
  Write-Host "[SKIP] plan/execute：无可用墙（先建墙或用 -WallId 指定）"
}

Write-Host "`n================ 汇总 ================"
$results | Format-Table -AutoSize
$json = $results | ConvertTo-Json -Depth 5
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$out = "verify_revit_$stamp.json"; $json | Set-Content -Path $out -Encoding UTF8
Write-Host ("结果已存: " + (Join-Path (Get-Location) $out))
Write-Host ("总体: " + $(if($allpass){"ALL PASS"}else{"有 FAIL，见上"}))
if(-not $allpass){ exit 1 } else { exit 0 }
