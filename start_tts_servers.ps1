$root = $PSScriptRoot
Set-Location $root
$env:PYTHONIOENCODING = 'utf-8'
# The Python driver owns the TTS server processes and detaches them correctly.
python -c "import run_more; ok = run_more.ensure_tts(); print('TTS_READY', ok); raise SystemExit(0 if ok else 1)"
exit $LASTEXITCODE
