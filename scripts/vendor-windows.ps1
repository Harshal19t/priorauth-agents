# Puts the Pyodide-built packages the Worker needs into python_modules.
# Needed only on Windows, where `pywrangler` cannot build its Pyodide venv.
# Run from the project root:  powershell -File scripts\vendor-windows.ps1
$ErrorActionPreference = "Stop"
$cdn = "https://cdn.jsdelivr.net/pyodide/v314.0.7/full"
New-Item -ItemType Directory -Force wheels | Out-Null
curl.exe -L -f -o wheels\pydantic_core.zip "$cdn/pydantic_core-2.41.5-cp314-cp314-pyemscripten_2026_0_wasm32.whl"
curl.exe -L -f -o wheels\pydantic.zip "$cdn/pydantic-2.12.5-py3-none-any.whl"
Expand-Archive wheels\pydantic_core.zip -DestinationPath python_modules -Force
Expand-Archive wheels\pydantic.zip -DestinationPath python_modules -Force
uv pip install --target python_modules --no-deps annotated-types typing-extensions typing-inspection workers-runtime-sdk
Write-Host "Done. python_modules now has pydantic, pydantic_core, and the Workers SDK."