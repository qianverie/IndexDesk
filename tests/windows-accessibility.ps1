$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$request = [Console]::In.ReadToEnd() | ConvertFrom-Json
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]::new([long]$request.hwnd))
$deadline=[DateTime]::UtcNow.AddSeconds(4)
do {
    $tree=$root.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)
    $items=@(foreach ($name in $request.names) {
        $match=$tree | Where-Object { $_.Current.Name -ceq $name } | Select-Object -First 1
        if(-not $match){continue}
        $current = $match.Current
        $pattern=$null
        $toggle=$null
        if($match.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern,[ref]$pattern)){$toggle=$pattern.Current.ToggleState.ToString()}
        [pscustomobject]@{name=$current.Name; type=$current.ControlType.ProgrammaticName; enabled=$current.IsEnabled; help=$current.HelpText; toggle=$toggle}
    })
    if($items.Count -eq $request.names.Count){break}
    Start-Sleep -Milliseconds 100
}while([DateTime]::UtcNow -lt $deadline)
ConvertTo-Json -Compress -InputObject $items
