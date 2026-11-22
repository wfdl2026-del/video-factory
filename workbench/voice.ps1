$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$job = Get-Content -Raw -Encoding UTF8 -LiteralPath $env:VIDEO_FACTORY_VOICE_JOB | ConvertFrom-Json
Add-Type -AssemblyName System.Speech
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $voices = @($voice.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -eq 'zh-CN' })
    $selected = $voices | Where-Object { $_.VoiceInfo.Name -eq 'Microsoft Kangkang' } | Select-Object -First 1
    if (-not $selected) { $selected = $voices | Select-Object -First 1 }
    if (-not $selected) { throw '未找到可用的 Windows 简体中文语音。' }
    $voice.SelectVoice($selected.VoiceInfo.Name)
    $format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(48000,[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono)
    foreach ($item in $job.items) {
        $voice.SetOutputToWaveFile($item.path, $format)
        $voice.Speak($item.text)
        $voice.SetOutputToNull()
    }
    [Console]::WriteLine($selected.VoiceInfo.Name)
} finally {
    $voice.Dispose()
}
