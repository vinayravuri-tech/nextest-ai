@echo off
REM Full-context finetuning: build dataset then finetune (uses local model if already downloaded)
setlocal
cd /d "%~dp0\.."

echo Building full-context dataset...
python finetuning/build_dataset.py --full-context
if errorlevel 1 exit /b 1

set LOCAL_MODEL=finetuning\models\Qwen2.5-Coder-1.5B-Instruct
if exist "%LOCAL_MODEL%\config.json" (
    echo Using local model: %LOCAL_MODEL%
    python finetuning/finetune.py --max-seq-len 8192 --local-model "%LOCAL_MODEL%"
) else (
    echo.
    echo Model not found at %LOCAL_MODEL%
    echo Downloading base model from Hugging Face...
    python finetuning/download_model.py --model 1.5B
    if errorlevel 1 (
        echo.
        echo DOWNLOAD FAILED - often due to corporate firewall/proxy.
        echo 1. Download the model from a network that can reach Hugging Face, or
        echo 2. Run: python finetuning/download_model.py --model 1.5B
        echo    then: python finetuning/finetune.py --max-seq-len 8192 --local-model "%LOCAL_MODEL%"
        exit /b 1
    )
    echo Running finetune with local model...
    python finetuning/finetune.py --max-seq-len 8192 --local-model "%LOCAL_MODEL%"
)

endlocal
