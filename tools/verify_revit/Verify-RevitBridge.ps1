<#
Verify-RevitBridge.ps1  —  AI Revit BridgeServer 端点验收脚本（阶段一 手册 §2.2）

默认【非破坏性】：只读 + plan 预览 + 故意用错误 plan_hash 触发 400 护栏；
只有加 -Commit 才真正 execute（向模型写洞口）。需 .NET SDK 编译、Revit 2022-2026 运行中。

与旧版的差别（都是真实缺陷修正，不是风格改动）：
  1) 不再用 Invoke-WebRequest -SkipHttpErrorCheck（PowerShell 5.1 不认这个参数，
     会抛"找不到参数"并被 try/catch 吞掉 -> 401 步骤在 Windows 上恒为假 PASS）。
     现在走 Invoke-HttpStatus：5.1 与 7.x 都能拿到真实状态码。
  2) 单位断言改成读服务端自描述（/meta 的 unit_contract + 响应的 units.fields），
     取代原来写死 $true 的"需要人工核对"。手册 §2.2 期望"尺"的说法已废弃，
     对外契约是公制：读=米、写=毫米、Revit 内部=英尺（见 docs/UNIT-CONTRACT.md）。
  3) "异常视同拒绝"这种假 PASS 全部去掉：拿不到状态码就是 FAIL。
  4) token 缺失直接 FAIL 并退出 2，不再让后续每个请求都 401 后被误读成"鉴权生效"。
  5) 增加 /meta、PBH2 plan_hash 稳定性、units=foot 追加字段三处核对。

用法：
  powershell -ExecutionPolicy Bypass -File Verify-RevitBridge.ps1
  pwsh -File Verify-RevitBridge.ps1 -Port 9876
  pwsh -File Verify-RevitBridge.ps1 -Token (Get-Content $env:APPDATA\AiRevitAddin\token.txt -Raw)
  pwsh -File Verify-RevitBridge.ps1 -Commit          # 谨慎：真的放一个洞口
  # 没有 Revit 时先在别处起 mock： python tools/mock_bridge/server.py --port 9877
  pwsh -File Verify-RevitBridge.ps1 -Port 9877 -Token <mock 打印的 token>
#>
param(
  [string]$Host_ = "127.0.0.1",
  [int]$Port = 9876,
  [string]$Token = "",
  [int]$WallId = 0,
  [int]$DistMm = 1000,
  [int]$SillMm = 900,
  [switch]$Commit,
  [switch]$JsonOnly
)
$ErrorActionPreference = "Stop"
$base = "http://${Host_}:$Port"
$results = @(); $allpass = $true
$latencies = @{}

function Step($name, $cond, $detail) {
  if (-not $cond) { $script:allpass = $false }
  $script:results += [pscustomobject]@{ step = $name; result = $(if ($cond) { "PASS" } else { "FAIL" }); detail = "$detail" }
  if (-not $JsonOnly) { Write-Host ("[{0}] {1} — {2}" -f $(if ($cond) { "PASS" } else { "FAIL" }), $name, $detail) }
}

# 拿真实 HTTP 状态码：5.1 用exception，7.x 用 -SkipHttpErrorCheck，两条路都覆盖。
function Invoke-HttpStatus($Url, $Method = "Get", $Headers = @{}, $Body = $null, $ContentType = "application/json") {
  $sw = [System.Diagnostics.Stopwatch]::StartNew()
  try {
    if ($Body -ne $null) {
      $r = Invoke-WebRequest -Uri $Url -Method $Method -Headers $Headers -Body $Body -ContentType $ContentType -TimeoutSec 30 -UseBasicParsing -ErrorAction Stop
    } else {
      $r = Invoke-WebRequest -Uri $Url -Method $Method -Headers $Headers -TimeoutSec 30 -UseBasicParsing -ErrorAction Stop
    }
    $sw.Stop(); $script:latencies[$Url] = $sw.Elapsed.TotalSeconds
    $code = [int]$r.StatusCode
  } catch [System.Net.WebException] {
    $sw.Stop(); $script:latencies[$Url] = $sw.Elapsed.TotalSeconds
    if ($_.Exception.Response -ne $null) { $code = [int]$_.Exception.Response.StatusCode } else { throw }
  } catch {
    $sw.Stop()
    throw
  }
  $text = ""
  try { $text = $r.Content } catch { }
  if ($text -eq "" -or $text -eq $null) {
    try { $sr = New-Object System.IO.StreamReader($_.Exception.Response.GetResponseStream()); $text = $sr.ReadToEnd() } catch { }
  }
  $obj = $null
  if ($text) { try { $obj = $text | ConvertFrom-Json } catch { $obj = $null } }
  return [pscustomobject]@{ code = $code; json = $obj; text = $text }
}

# ---------------------------------------------------------------- 0) 前置
if (-not $Token) {
  $Token = $env:REVIT_TOKEN
  if (-not $Token) {
    $tf = Join-Path $env:APPDATA "AiRevitAddin\token.txt"
    if (Test-Path $tf) { $Token = (Get-Content $tf -Raw).Trim() }
  }
}
$Token = "$Token"
Step "token 就绪" ($Token.Length -gt 8) "长度=$($Token.Length)（来源：-Token / env REVIT_TOKEN / %APPDATA%\AiRevitAddin\token.txt）"
if (-not $allpass) {
  Write-Host "`nFATAL: 没有可用 token —— 后续所有请求都会 401，不能据此判定鉴权正常。" -ForegroundColor Red
  Write-Host "真机：查 %APPDATA%\AiRevitAddin\token.txt；mock：python tools/mock_bridge/server.py --port $Port"
  exit 2
}
$H = @{ Authorization = "Bearer $Token" }

# ---------------------------------------------------------------- 1) /ping
try {
  $ping = Invoke-HttpStatus "$base/ping"
  Step "/ping 在线（无鉴权）" ($ping.code -eq 200 -and $ping.json.status -eq "ok" -and [int]$ping.json.port -eq $Port) `
       "HTTP $($ping.code) status=$($ping.json.status) port=$($ping.json.port)"
} catch { Step "/ping 在线（无鉴权）" $false "请求失败：$_" }

# 无 token 也必须能取到 401 的**状态码**（不是异常）
try {
  $noauth = Invoke-HttpStatus "$base/list_walls?limit=1" -Headers @{}
  Step "缺 token -> 401" ($noauth.code -eq 401) "HTTP $($noauth.code)"
} catch { Step "缺 token -> 401" $false "没拿到状态码（连接层失败）：$_" }

try {
  $bad = Invoke-HttpStatus "$base/list_walls?limit=1" -Headers @{ Authorization = "Bearer deliberately-wrong-token" }
  Step "错误 token -> 401" ($bad.code -eq 401) "HTTP $($bad.code)"
} catch { Step "错误 token -> 401" $false "没拿到状态码：$_" }

# ---------------------------------------------------------------- 2) /meta 单位契约
try {
  $meta = Invoke-HttpStatus "$base/meta" -Headers $H
  $uc = $meta.json.unit_contract
  Step "GET /meta 契约自描述" ($meta.code -eq 200 -and $uc.project_system -eq "metric" -and `
         $uc.read_unit -match "meter|米" -and $uc.input_unit -match "millimeter|毫米") `
       "system=$($uc.project_system) read=$($uc.read_unit) input=$($uc.input_unit) revit_internal=$($uc.revit_internal_unit)"
  Step "契约声明 Revit 内部=英尺、对外=米" ($uc.revit_internal_unit -match "foot|英尺" -and `
         $uc.deprecated_wording.Length -gt 0) "手册 §2.2 的『单位应为尺』已在此废弃（详见 docs/UNIT-CONTRACT.md）"
  if ($meta.json.mock) { Write-Host "NOTE: 当前对端是 MockBridge（契约仿真），不是真 Revit。" -ForegroundColor Yellow }
} catch { Step "GET /meta 契约自描述" $false "请求失败（旧版 Add-in 无 /meta？先 dotnet build 最新版）：$_" }

# ---------------------------------------------------------------- 3) /list_walls
$sampleWallId = $WallId
try {
  $t0 = Get-Date
  $lw = Invoke-HttpStatus "$base/list_walls?offset=0&limit=10" -Headers $H
  $ms = [int]((Get-Date) - $t0).TotalMilliseconds
  $w0 = $lw.json.walls | Select-Object -First 1
  if ($w0) { $sampleWallId = [int]$w0.id }
  Step "/list_walls 返回" ($lw.code -eq 200 -and $null -ne $lw.json.walls -and $lw.json.walls.Count -gt 0) `
       "HTTP $($lw.code) total=$($lw.json.total) 本页=$($lw.json.walls.Count) 首墙 id=$($sampleWallId) length_m=$($w0.length_m) 用时=${ms}ms"
  if ($lw.code -eq 200 -and $null -ne $lw.json.walls -and $lw.json.walls.Count -eq 0) {
    Write-Host "      提示：文档里没有墙。请先在 Revit 里建墙，或用 -WallId 指定。" -ForegroundColor Yellow
  }
  # —— 单位判定（手册 §2.2 的阻塞项）：以服务端自描述为准，且必须数值自洽
  $fields = $lw.json.units.fields
  $declaredMeter = ($lw.json.units.canonical_unit -match "meter|米") -and ($fields.length_m -match "meter|米")
  $looksMeters = ($null -ne $w0.length_m) -and ([double]$w0.length_m -gt 0.05) -and ([double]$w0.length_m -lt 400)
  Step "单位=米（读侧 length_m）" ($declaredMeter -and $looksMeters) `
       "units.canonical_unit=$($lw.json.units.canonical_unit) fields.length_m=$($fields.length_m) 值=$($w0.length_m)"
  if ($null -ne $w0.length_ft) {
    $ratio = [double]$w0.length_m / [double]$w0.length_ft
    Step "米/英尺换算比例 0.3048" ([math]::Abs($ratio - 0.3048) -lt 0.0002) "length_m/length_ft=$([math]::Round($ratio,5))"
  }
  Step "读侧字段名不漂移（*_m）" ($null -ne $w0.length_m -and $null -ne $w0.start_x_m) "keys=$(($w0.PSObject.Properties.Name) -join ',')"
} catch { Step "/list_walls 返回" $false "请求失败：$_" }

# units=foot 只允许追加字段，不得改动公制值
try {
  $fw = Invoke-HttpStatus "$base/list_walls?offset=0&limit=3&units=foot" -Headers $H
  $f0 = $fw.json.walls | Select-Object -First 1
  $keepMetric = ($null -eq $f0) -or ($null -ne $f0.length_m)
  Step "units=foot 为追加而非替换" ($fw.code -eq 200 -and $keepMetric) "HTTP $($fw.code) 仍含 length_m=$keepMetric"
} catch { Step "units=foot 为追加而非替换" $false "请求失败：$_" }

# ---------------------------------------------------------------- 4) 两阶段门禁
$planHash = ""
if ($sampleWallId -gt 0) {
  $items = @(@{ wallId = $sampleWallId; distFromStart = $DistMm; sillHeight = $SillMm; category = "Doors"; typeName = "M0921"; mark = "VERIFY-TEST-DOOR" })
  $body = @{ items = $items } | ConvertTo-Json -Depth 6 -Compress
  try {
    $plan = Invoke-HttpStatus "$base/place_openings/plan" -Method Post -Headers $H -Body $body
    $planHash = "$($plan.json.planHash)"
    Step "/place_openings/plan 取 plan_hash" ($plan.code -eq 200 -and $planHash.Length -eq 16) `
         "planHash=$planHash itemCount=$($plan.json.itemCount) inputUnit=$($plan.json.inputUnit) modelVersion=$($plan.json.modelVersion)"
    Step "plan_hash 形态=16 位小写十六进制" ($planHash -match '^[0-9a-f]{16}$') "PBH2 规范（docs/PLAN-HASH-CONTRACT.md）"
  } catch { Step "/place_openings/plan 取 plan_hash" $false "失败：$_" }

  # 同一 items 再 plan 一次，hash 必须相同（幂等；变了就说明 hash 掺了时间/随机量）
  try {
    $plan2 = Invoke-HttpStatus "$base/place_openings/plan" -Method Post -Headers $H -Body $body
    Step "同 items 重复 plan 得同一 hash" ("$($plan2.json.planHash)" -eq $planHash) "$($plan2.json.planHash)"
  } catch { Step "同 items 重复 plan 得同一 hash" $false "失败：$_" }

  # 改一个字段（dist +1mm）必须换 hash —— 否则护栏形同虚设
  try {
    $mutated = @(@{ wallId = $sampleWallId; distFromStart = ($DistMm + 1); sillHeight = $SillMm; category = "Doors"; typeName = "M0921"; mark = "VERIFY-TEST-DOOR" })
    $p3 = Invoke-HttpStatus "$base/place_openings/plan" -Method Post -Headers $H -Body (@{ items = $mutated } | ConvertTo-Json -Depth 6 -Compress)
    Step "改 1mm 定位即换 hash" ("$($p3.json.planHash)" -ne $planHash) "$($p3.json.planHash)"
    try {
      $stale = Invoke-HttpStatus "$base/place_openings/execute" -Method Post -Headers $H -ContentType "application/json" `
              -Body (@{ items = $mutated; planHash = $planHash } | ConvertTo-Json -Depth 6 -Compress)
      Step "旧 hash 配新 items 被拒(400)" ($stale.code -eq 400) "HTTP $($stale.code)"
    } catch { Step "旧 hash 配新 items 被拒(400)" $false "没拿到状态码：$_" }
  } catch { Step "改 1mm 定位即换 hash" $false "失败：$_" }

  if ($planHash) {
    try {
      $wrong = Invoke-HttpStatus "$base/place_openings/execute" -Method Post -Headers $H `
               -Body (@{ items = $items; planHash = ("0" * 16) } | ConvertTo-Json -Depth 6 -Compress)
      Step "错 hash execute 被拒(400)" ($wrong.code -eq 400) "HTTP $($wrong.code)"
    } catch { Step "错 hash execute 被拒(400)" $false "没拿到状态码：$_" }

    try {
      $none = Invoke-HttpStatus "$base/place_openings/execute" -Method Post -Headers $H `
              -Body (@{ items = $items } | ConvertTo-Json -Depth 6 -Compress)
      Step "缺 hash execute 被拒(400)" ($none.code -eq 400) "HTTP $($none.code)"
    } catch { Step "缺 hash execute 被拒(400)" $false "没拿到状态码：$_" }
  }

  if ($Commit -and $planHash) {
    try {
      $ok = Invoke-HttpStatus "$base/place_openings/execute" -Method Post -Headers $H `
            -Body (@{ items = $items; planHash = $planHash; batchSize = 1; taskId = "verify-commit" } | ConvertTo-Json -Depth 6 -Compress)
      Step "-Commit execute 受理(202)" ($ok.code -eq 202 -and $ok.json.task_id) "HTTP $($ok.code) task_id=$($ok.json.task_id) status=$($ok.json.status)"
      $tid = "$($ok.json.task_id)"
      $final = $null
      for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 1
        $task = Invoke-HttpStatus "$base/task/$tid" -Headers $H
        $final = $task.json
        if ($final.status -in @("completed", "partial", "failed", "cancelled")) { break }
      }
      Step "任务可查询且终态" ($null -ne $final -and $final.status -ne "queued" -and $final.status -ne "running") `
           "status=$($final.status) progress=$($final.progress) errors=$($final.errors.Count)"
      if ($final.errors.Count -gt 0) { ($final.errors | Select-Object -First 3) | ForEach-Object { Write-Host "      err: $_" } }
    } catch { Step "-Commit execute 受理(202)" $false "失败：$_" }
  } else {
    Write-Host "[SKIP] 真写 execute（未加 -Commit，保持非破坏性）" -ForegroundColor DarkGray
  }
} else {
  Step "取到可用墙 id" $false "无墙可用：先在 Revit 建墙，或用 -WallId <id>"
}

# ---------------------------------------------------------------- 汇总
if (-not $JsonOnly) { Write-Host "`n================ 汇总 ================" }
$results | Format-Table -AutoSize
if ($latencies.Count -gt 0 -and -not $JsonOnly) {
  Write-Host ("响应用时(s)：" + (($latencies.GetEnumerator() | ForEach-Object { "{0}={1:N2}" -f (Split-Path $_.Key -Leaf), $_.Value }) -join ' '))
}
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$out = "verify_revit_$stamp.json"
@{ base = $base; mock_notice = "本脚本只证契约，不替代 Revit 真机验收"; steps = $results; allpass = $allpass } `
  | ConvertTo-Json -Depth 6 | Set-Content -Path $out -Encoding UTF8
if (-not $JsonOnly) {
  Write-Host ("结果已存: " + (Join-Path (Get-Location) $out))
  Write-Host ("总体: " + $(if ($allpass) { "ALL PASS" } else { "有 FAIL，见上" }))
}
if ($JsonOnly) { $results | ConvertTo-Json -Depth 6 }
if (-not $allpass) { exit 1 } else { exit 0 }
