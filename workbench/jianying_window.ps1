param([Parameter(Mandatory = $true)][long]$WindowHandle)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient
$window = [Windows.Automation.AutomationElement]::FromHandle([IntPtr]$WindowHandle)
$window.Current.AutomationId
