# Shows one reminder or alarm as a Windows notification (Jai Surya, app/tools/reminders.py),
# and sends it to the owner's phone through Telegram when that's set up (app/tools/telegram.py).
# Windows Task Scheduler runs this at the set time, so it works even when the assistant is off.
# The text comes from the reminders JSON file, never from the command line.
param(
    [Parameter(Mandatory = $true)][string]$Store,
    [Parameter(Mandatory = $true)][string]$Id,
    [switch]$DryRun  # print the notification XML instead of showing it (for testing)
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8

# Jarvis's files are sealed with Windows DPAPI for this account (app/tools/sealed.py); plain ones still read.
function Read-JarvisJson([string]$Path) {
    $raw = (Get-Content -LiteralPath $Path -Raw -Encoding UTF8).Trim()
    $prefix = 'JARVIS-DPAPI-1:'
    if ($raw.StartsWith($prefix)) {
        Add-Type -AssemblyName System.Security
        $sealedBytes = [Convert]::FromBase64String($raw.Substring($prefix.Length))
        $entropy = [Text.Encoding]::UTF8.GetBytes('ai-agent/jarvis')
        $plain = [System.Security.Cryptography.ProtectedData]::Unprotect($sealedBytes, $entropy, 'CurrentUser')
        $raw = [Text.Encoding]::UTF8.GetString($plain)
    }
    return $raw | ConvertFrom-Json
}

$data = Read-JarvisJson $Store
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

# Also to the owner's phone through their Telegram bot, if set up (python -m app.tools.telegram).
# Best effort: no internet or no setup just means the laptop notification only.
$tgFile = Join-Path (Split-Path -Parent $Store) 'telegram.json'
if (Test-Path -LiteralPath $tgFile) {
    try {
        $tg = Read-JarvisJson $tgFile
        if ($tg.token -and $tg.chat_id) {
            # Windows PowerShell 5.1 may still default to TLS 1.0, which Telegram refuses
            [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
            $label = if ($alarm) { 'Alarm' } else { 'Reminder' }
            $msg = @{ chat_id = [string]$tg.chat_id; text = "$label`: " + [string]$item.text } | ConvertTo-Json -Compress
            Invoke-RestMethod -Method Post -Uri "https://api.telegram.org/bot$($tg.token)/sendMessage" `
                -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($msg)) `
                -TimeoutSec 15 | Out-Null
        }
    } catch {}
}

# "Call me at 6 to ...": also ring the owner's phone and read the reminder out (Twilio). The words
# come from the JSON (item.call); the keys from the project's .env. Best effort, like Telegram.
if ($item.call) {
    try {
        $envFile = Join-Path (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)) '.env'
        $cfg = @{}
        if (Test-Path -LiteralPath $envFile) {
            foreach ($line in Get-Content -LiteralPath $envFile -Encoding UTF8) {
                if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$') {
                    $v = $Matches[2]
                    if ($v -match '^["'']') { $v = $v.Trim('"').Trim("'") } else { $v = ($v -replace '\s+#.*$', '').Trim() }
                    $cfg[$Matches[1]] = $v
                }
            }
        }
        $sid = $cfg['TWILIO_ACCOUNT_SID']; $tok = $cfg['TWILIO_AUTH_TOKEN']
        $from = $cfg['TWILIO_PHONE_NUMBER']; $to = $cfg['OWNER_PHONE_NUMBER']
        if ($sid -and $tok -and $from -and $to) {
            $voice = [Security.SecurityElement]::Escape([string]$item.call.voice)
            $lang = [Security.SecurityElement]::Escape([string]$item.call.language)
            $says = foreach ($l in $item.call.lines) {
                "<Say voice='$voice' language='$lang'>" + [Security.SecurityElement]::Escape([string]$l) + "</Say><Pause length='1'/>"
            }
            $twiml = '<Response>' + ($says -join '') + '</Response>'
            $form = 'To=' + [Uri]::EscapeDataString($to) + '&From=' + [Uri]::EscapeDataString($from) +
                    '&Twiml=' + [Uri]::EscapeDataString($twiml)
            $auth = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("$($sid):$($tok)"))
            [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
            Invoke-RestMethod -Method Post -Uri "https://api.twilio.com/2010-04-01/Accounts/$sid/Calls.json" `
                -Headers @{ Authorization = "Basic $auth" } -ContentType 'application/x-www-form-urlencoded' `
                -Body ([Text.Encoding]::UTF8.GetBytes($form)) -TimeoutSec 20 | Out-Null
        }
    } catch {}
}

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
