param(
    [Parameter(Mandatory)][int]$ProcessId,
    [ValidateRange(1,65535)][int]$Port = 18767
)
# Interactive Windows regression against a fresh ./scripts/runo.ps1 -Local
# profile. Address only the selected WebView; do not synthesize global input.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$base = "http://127.0.0.1:$Port"
$health = Invoke-RestMethod "$base/api/health" -TimeoutSec 4
if ($health.engine -ne 'Runfold' -or !$health.runo_local -or $health.port -ne $Port) {
    throw 'Only run this check against an isolated Runo -Local instance.'
}
$proc = Get-Process -Id $ProcessId
if ($proc.ProcessName -ne 'runfold-runo' -or $proc.MainWindowTitle -ne 'Runo') { throw 'Expected a Runo window.' }
$root = [System.Windows.Automation.AutomationElement]::FromHandle($proc.MainWindowHandle)
$scope = [System.Windows.Automation.TreeScope]::Descendants
function Find-RunoControl([string]$Name) {
    $byName = [System.Windows.Automation.PropertyCondition]::new(
        [System.Windows.Automation.AutomationElement]::NameProperty, $Name)
    return $root.FindFirst($scope, $byName)
}
function Wait-RunoControl([string]$Name) {
    $clock = [Diagnostics.Stopwatch]::StartNew()
    do {
        $node = Find-RunoControl $Name
        if ($node -and $node.Current.IsEnabled) { return $node }
        Start-Sleep -Milliseconds 120
    } while ($clock.Elapsed.TotalSeconds -lt 8)
    throw "Runo did not expose the expected control ($Name)"
}
function Invoke-RunoButton([string]$Name) {
    $button = Wait-RunoControl $Name
    $button.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
}
$document = $root.FindFirst($scope, [System.Windows.Automation.PropertyCondition]::new(
    [System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document))
if ($document.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value -ne "$base/?runo=1") {
    throw 'The selected window is not using the isolated profile.'
}
if (Find-RunoControl '展开输入框') { Invoke-RunoButton '展开输入框' }
$field = (Wait-RunoControl '指令').GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
if ($field.Current.Value -or $field.Current.IsReadOnly -or (Find-RunoControl '停止任务')) {
    throw 'Please use a blank, idle Runo window.'
}
$name = '休息一下'
$flows = @(Invoke-RestMethod "$base/api/workflows/summaries" | ForEach-Object { $_ } | Where-Object name -eq $name)
if ($flows.Count) { throw 'This profile already has a workflow with the sample name. Use a fresh -Local profile.' }
$body = @{
    name = $name
    description = '本地体验，两个等待步骤，不操作电脑。'
    steps = @(
        @{ type='wait'; name='慢慢吸气'; params=@{ ms=2200; smart_wait=$false } },
        @{ type='wait'; name='缓缓呼气'; params=@{ ms=2600; smart_wait=$false } }
    )
    settings = @{ show_hud=$true; screenshot_on_error=$false }
} | ConvertTo-Json -Depth 6
$sample = Invoke-RestMethod "$base/api/workflows" -Method Post -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
$samplePath = "$base/api/workflows/$($sample.id)"
Write-Host "Created local wait sample $($sample.id)"
$field.SetValue("运行$name")
Invoke-RunoButton '发送指令'
$confirm = Wait-RunoControl '确认运行'
$null = Wait-RunoControl $name
$preview = Invoke-RestMethod "$samplePath/preview"
if ($preview.edit_revision -ne $sample.edit_revision -or $preview.name -ne $name) { throw 'Sample changed before confirmation.' }
$confirm.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
$null = Wait-RunoControl '展开任务详情'
$null = Wait-RunoControl '暂停任务'
$null = Wait-RunoControl '查看运行结果'
$records = Invoke-RestMethod "$base/api/runs?workflow_id=$($sample.id)&limit=2"
if ($records.Count -ne 1 -or $records[0].status -ne 'completed') { throw 'Expected one completed run.' }
$null = Wait-RunoControl '展开当前对话'
Write-Host "Runo desktop passed. Run $($records[0].id) completed once and collapsed to the input bar."
