Add-Type -AssemblyName System.Speech
$taskVoiceSynth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$taskVoiceSynth.SetOutputToWaveFile((Join-Path $PSScriptRoot 'state\voice-test.wav'))
$taskVoiceSynth.Speak('Remind me tomorrow to check my college application.')
$taskVoiceSynth.Dispose()
