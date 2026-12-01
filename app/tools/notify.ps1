# Shows one reminder or alarm as a Windows notification (Jai Surya, app/tools/reminders.py).
# Windows Task Scheduler runs this at the set time, so it works even when the assistant is off.
# The text comes from the reminders JSON file, never from the command line.
param(
    [Parameter(Mandatory = $true)][string]$Store,
    [Parameter(Mandatory = $true)][string]$Id,
    [switch]$DryRun  # print the notification XML instead of showing it (for testing)
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8

$data = Get-Content -LiteralPath $Store -Raw -Encoding UTF8 | ConvertFrom-Json
$item = $data.items.$Id
if (-not $item) { exit 0 }  # cancelled meanwhile

$alarm = $item.kind -eq 'alarm'
$title = if ($alarm) { 'Alarm' } else { 'Reminder' }
$body = [Security.SecurityElement]::Escape([string]$item.text)
if ($alarm) {
    # Alarm: loud, looping sound until dismissed
    $scenario = 'alarm'; $audio = "<audio src='ms-winsoundevent:Notification.Looping.Alarm' loop='true'/>"
} else {
    $scenario = 'reminder'; $audio = "<audio src='ms-winsoundevent:Notification.Reminder'/>"
}
$xml = "<toast scenario='$scenario'><visual><binding template='ToastGeneric'><text>$title</text>" +
       "<text>$body</text></binding></visual>$audio<actions>" +
       "<action activationType='system' arguments='dismiss' content=''/></actions></toast>"

if ($DryRun) { $xml; exit 0 }

[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$doc = New-Object Windows.Data.Xml.Dom.XmlDocument
$doc.LoadXml($xml)
$appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show(
    [Windows.UI.Notifications.ToastNotification]::new($doc))

if (-not $alarm -and $item.text) {
    # Also say it out loud (Windows' built-in offline voice)
    try { (New-Object -ComObject SAPI.SpVoice).Speak("Reminder: " + [string]$item.text) | Out-Null } catch {}
}
