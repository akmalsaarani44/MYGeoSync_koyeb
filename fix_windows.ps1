Write-Host "🔧 FIXING MYGeoSync on Windows" -ForegroundColor Green
Write-Host "=================================" -ForegroundColor Green

# Set environment variables
$env:TEST_MODE = "true"
$env:FLASK_ENV = "development"
$env:SECRET_KEY = "mygeosync-test-key-2024"
$env:DATABASE_URL = "sqlite:///mygeosync_test.db"

Write-Host ""
Write-Host "📋 Environment set:" -ForegroundColor Cyan
Write-Host "• TEST_MODE: $env:TEST_MODE"
Write-Host "• Database: $env:DATABASE_URL"
Write-Host ""

# Check Python
Write-Host "🐍 Python Information:" -ForegroundColor Cyan
python --version
$pythonPath = (Get-Command python).Source
Write-Host "Python path: $pythonPath"

# Check if we're in the right directory
Write-Host ""
Write-Host "📁 Current directory:" -ForegroundColor Cyan
Get-Location

# List files to make sure app_working.py exists
Write-Host ""
Write-Host "📄 Files in directory:" -ForegroundColor Cyan
Get-ChildItem -Filter *.py | Select-Object -First 10 Name

# Run the app directly
Write-Host ""
Write-Host "🚀 Starting MYGeoSync..." -ForegroundColor Green
Write-Host "📍 Open: http://localhost:5000" -ForegroundColor Yellow
Write-Host "🔑 Admin: test-admin@mygeosync.com / testadmin123" -ForegroundColor Yellow
Write-Host "📝 Trial: 3 days" -ForegroundColor Yellow
Write-Host ""
Write-Host "⚠️  Press Ctrl+C to stop" -ForegroundColor Red
Write-Host "=================================" -ForegroundColor Green

# Run the app
python app_working.py