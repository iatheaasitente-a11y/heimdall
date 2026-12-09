# arrancar_heimdall.ps1 - arranca Heimdall en Telegram (en Madre / win1).
# Los secretos NO van en este fichero. Defínelos una vez en tu usuario de Windows:
#   setx TELEGRAM_BOT_TOKEN "<token de @BotFather>"
#   setx TELEGRAM_CHAT_ID "<id numérico de tu chat>"
#   setx HEIMDALL_USUARIO_ID "<uuid que imprime: python -m app.chatbot --nombre Tu-nombre>"
# y abre una consola nueva. Opcional: HEIMDALL_LLM=ollama (usa qwen3:4b en esta máquina) y HEIMDALL_OLLAMA_URL si Ollama está en otra.
Write-Host "=== Arrancando Heimdall por Telegram ===" -ForegroundColor Cyan

Write-Host "[1/4] Activando entorno virtual..." -ForegroundColor Yellow
& .\.venv\Scripts\Activate.ps1

Write-Host "[2/4] Comprobando configuración..." -ForegroundColor Yellow
$faltan = @("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "HEIMDALL_USUARIO_ID") |
    Where-Object { -not [Environment]::GetEnvironmentVariable($_) }
if ($faltan) {
    Write-Host "Faltan variables de entorno: $($faltan -join ', ')" -ForegroundColor Red
    Write-Host "Mira las instrucciones al principio de este fichero." -ForegroundColor Red
    exit 1
}

if (-not $env:HEIMDALL_LLM) { $env:HEIMDALL_LLM = "ollama" }
if (-not $env:HEIMDALL_LLM_TIMEOUT) { $env:HEIMDALL_LLM_TIMEOUT = "120" }
$modelo = if ($env:HEIMDALL_MODELO_TEXTO) { $env:HEIMDALL_MODELO_TEXTO } else { "qwen3:4b" }
# Dirección base de Ollama: HEIMDALL_OLLAMA_URL (admite la base o el endpoint /api/chat).
$ollamaUrl = if ($env:HEIMDALL_OLLAMA_URL) { $env:HEIMDALL_OLLAMA_URL } else { "http://127.0.0.1:11434" }
$ollamaUrl = ($ollamaUrl -replace "/api/chat/?$", "").TrimEnd("/")

Write-Host "[3/4] Verificando Ollama y precargando $modelo..." -ForegroundColor Yellow
try {
    $response = Invoke-RestMethod -Uri "$ollamaUrl/api/version" -Method Get -TimeoutSec 5
    Write-Host "Ollama OK - versión: $($response.version)" -ForegroundColor Green
    $cuerpo = @{ model = $modelo; prompt = "OK"; stream = $false; keep_alive = "30m" } | ConvertTo-Json
    $null = Invoke-RestMethod -Uri "$ollamaUrl/api/generate" -Method Post -ContentType "application/json" -Body $cuerpo -TimeoutSec 120
    Write-Host "Modelo $modelo listo." -ForegroundColor Green
} catch {
    Write-Host "AVISO: Ollama no responde; Heimdall funcionará solo con reglas." -ForegroundColor Yellow
}

Write-Host "[4/4] Arrancando bot de Telegram (Ctrl+C para parar)..." -ForegroundColor Yellow
python -m app.bot_telegram
